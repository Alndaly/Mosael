from __future__ import annotations

import os
import shutil
import tempfile
import contextlib
import time
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.domain.agent.host import wait_for_idle_turns
from app.domain.agent.autopilot import wait_for_idle_autopilot
from app.domain.jobs import wait_for_idle_jobs
from app.core.config import settings
from app.core.db import Base, engine
from app.db.migrations import init_db
from app.core.worker_key import WORKER_KEY_HEADER, current_worker_key, issue_worker_key
from app.main import app

PASSWORD = "pass1234"


def _assert_disposable_data_dir() -> None:
    """Refuse to drop_all unless the DB lives in a throwaway temp dir.

    conftest.py points MOSAEL_DATA_DIR at a mkdtemp() before anything imports settings — but
    conftest only loads under pytest. Calling these helpers directly (e.g. `python -c "from
    tests.util import fresh_client"`) would otherwise resolve to the REAL ~/.mosael and
    drop every table in the user's live database. Fail loudly instead of silently wiping it.
    """
    data_dir = Path(settings.data_dir).resolve()
    tmp_root = Path(tempfile.gettempdir()).resolve()
    in_tmp = data_dir == tmp_root or tmp_root in data_dir.parents
    if not os.environ.get("MOSAEL_DATA_DIR") or not in_tmp:
        raise RuntimeError(
            f"refusing to drop_all: data_dir={data_dir} is not a temp dir. "
            "Run tests through pytest (conftest.py sets MOSAEL_DATA_DIR); never call "
            "fresh_client() from an ad-hoc `python -c` against the real database."
        )


def stub_client(*, get=None, post=None):
    """替身 RetryingClient:`with X(...) as client: client.get(url, **kw)` 交给 `get(url, **kw)`(post 同理)。

    给只想换掉「这一处往外发了什么、回了什么」的测试用,按模块换:`monkeypatch.setattr(模块, "RetryingClient", stub_client(...))`。
    """

    class _Stub:
        def __init__(self, *args, **kwargs) -> None:
            self.options = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *exc_info) -> bool:
            return False

        def get(self, url, **kwargs):
            return get(url, **kwargs)

        def post(self, url, **kwargs):
            return post(url, **kwargs)

    return _Stub


def fresh_client(username: str = "tester") -> TestClient:
    """Drop/recreate the isolated test DB and return a logged-in client.

    Also mints the publish-worker key. TestClient(app) does not run the lifespan (only the
    context-manager form does), so without this the worker channel has no key issued and every
    worker route answers 401 — correct behaviour for an unstarted backend, but not what a test
    exercising those routes means to assert.
    """
    _assert_disposable_data_dir()
    # 先等在飞的 agent turn 跑完,再动 schema。turn 是 daemon 线程,请求返回后还在写库——
    # 生产里无所谓(进程比 turn 活得久),但这里下一步就要 drop_all。不等的话上一个测试的 turn
    # 会写进正在重建的库,表现为:turn 内部 FOREIGN KEY 失败、迁移时 duplicate column
    # (inspect 读到的 schema 与实际不符)、或别的测试的消息串进本测试的断言里。
    # 这三种症状都是概率性的,取决于测试顺序与机器速度——正是最难查的那类失败。
    #
    # 自动放行的执行线程同理:它在请求返回之后才批准并执行,底下就要 drop_all 了。
    # in-process 的 job 线程是第三类:转写/配音/导出/生成都是请求先返回、活在后面干。
    #
    # **等不完就报错,不是默默往下走。** 三个 wait 都只等 5 秒、返回 False 表示没等完,而这里
    # 此前不看返回值:CI 里有 Docker,沙箱执行真的在跑、也真的慢,上一个测试的线程活过 5 秒,
    # 这边照样 drop_all —— 于是随机某个**别的**测试挂在 duplicate column / 外键上,查的人
    # 只能从那个无辜的测试往回猜。等得久一点(60 秒),真等不完就点名是哪一类线程还活着。
    for kind, settled in (
        ("agent turn", lambda: wait_for_idle_turns(timeout=60)),
        ("autopilot", lambda: wait_for_idle_autopilot(timeout=60)),
        ("in-process job", lambda: wait_for_idle_jobs(timeout=60)),
    ):
        if not settled():
            raise RuntimeError(
                f"fresh_client: an {kind} thread from an earlier test is still running after 60s; "
                "rebuilding the schema under it would corrupt this test's database"
            )
    Base.metadata.drop_all(bind=engine)
    _reset_plugins_dir()
    init_db()
    issue_worker_key()
    client = TestClient(app)
    login_as(client, username)
    return client


def _reset_plugins_dir() -> None:
    """库重建了,插件目录也回到刚装好的样子:只留随应用发的那几个(init_db 会按内容指纹对账,没变就不重拷)。

    此前只重建库,前面的测试装进来、写坏的插件文件夹一直留在目录里,而扫描插件目录读的是整个文件夹:
    test_object_storage_plugins_merged_migration 留下一份缺 version 的 text-toolkit 清单,同一个进程里后来跑的
    `/api/plugins/scan` 一律 422。单进程按文件顺序跑时那条扫描测试碰巧排在前面;打乱顺序或者并行跑,就轮到它红。
    """
    from app.domain.plugins import bundled

    shipped = {plugin.id for plugin in bundled.plugins()}
    #: 数据目录里的那个,不是 `settings.plugins_dir`:有的测试把它指到自己的 tmp_path、先摆好插件再调这里。
    root = settings.data_dir / "plugins"
    if not root.is_dir():
        return
    for entry in root.iterdir():
        if entry.name in shipped:
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink(missing_ok=True)


def first_free_port_of_this_worker() -> int:
    """本机服务测试从哪个端口往上找:本进程独占的那一段端口里,第一个这时没人在听的(见 tests/ports.py)。"""
    from tests import ports

    return ports.first_free_for_the_product()


def free_port() -> int:
    """测试自己起的替身要绑的端口,或者一个「没人在听的端口」:本进程独占的那一段里轮着给(见 tests/ports.py)。

    不用「绑 0 拿一个再放掉」:放掉之后到替身去绑之间,别的进程可能正好拿走它。"""
    from tests import ports

    return ports.free_port()


def worker_client() -> TestClient:
    """A client authenticated as the local publish worker rather than as a user."""
    client = TestClient(app)
    client.headers[WORKER_KEY_HEADER] = current_worker_key() or issue_worker_key()
    return client


def login_as(client: TestClient, username: str) -> dict:
    res = client.post("/api/auth/register", json={"username": username, "password": PASSWORD})
    if res.status_code == 409:
        res = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert res.status_code == 200, res.text
    payload = res.json()
    client.headers["Authorization"] = f"Bearer {payload['token']}"
    return payload["user"]


def second_client(username: str = "other") -> TestClient:
    """Another user against the same DB (no reset)."""
    client = TestClient(app)
    login_as(client, username)
    return client


def make_video_asset(client, workspace_id: str) -> dict:
    """入库一个最小可发布素材(直接写文件,不跑 ffmpeg)。"""
    media = settings.media_dir / "test-publish"
    media.mkdir(parents=True, exist_ok=True)
    source = media / "clip.mp4"
    source.write_bytes(b"fake-video-bytes")
    asset_id = insert_asset(workspace_id, kind="video", name="成片A", file_key="media/test-publish/clip.mp4")
    return client.get(f"/api/assets/{asset_id}").json()


def create_asset(client, body: dict) -> dict:
    """造一行素材(见 insert_asset),返回接口看到的样子 —— `body` 用素材出参的字段名。"""
    fields = {key: body[key] for key in ("kind", "name", "file_key", "project_id", "media_info", "original_filename") if key in body}
    asset_id = insert_asset(body["workspace_id"], **fields)
    return client.get(f"/api/assets/{asset_id}").json()


def insert_asset(
    workspace_id: str,
    *,
    kind: str,
    name: str,
    file_key: str = "",
    project_id: str | None = None,
    media_info: dict | None = None,
    original_filename: str = "",
    tags: list[str] | None = None,
    source: str = "imported",
    created_at: datetime | None = None,
    intermediate: str = "",
    voices: list[str] | None = None,
) -> str:
    """直接在库里放一行素材,返回 id。产品里素材只由导入 / 生成的领域函数建(文件落进数据目录、
    键由服务端生成);测试要的常常只是「有这么一行、指着这个文件」。"""
    from app.core.db import SessionLocal
    from app.db.models import Asset

    with SessionLocal() as db:
        asset = Asset(
            workspace_id=workspace_id, project_id=project_id, kind=kind, name=name,
            file_key=file_key, media_info=media_info or {}, original_filename=original_filename,
            tags=tags or [], source=source, intermediate=intermediate, voices=voices or [],
            **({"created_at": created_at, "updated_at": created_at} if created_at else {}),
        )
        db.add(asset)
        db.commit()
        return asset.id


def seed_assets(workspace_id: str, kinds: dict[str, str]) -> None:
    """素材库里放几行只有记录、没有文件的素材(`{id: 种类}`)—— 画板存格子时要查引用的素材在不在这个
    工作区、种类对不对得上格子(见 boards.canvas._validate_asset_references),测试要的只是那一行。"""
    from app.core.db import SessionLocal
    from app.db.models import Asset

    with SessionLocal() as db:
        for asset_id, kind in kinds.items():
            db.add(Asset(id=asset_id, workspace_id=workspace_id, kind=kind, name=asset_id, file_key=""))
        db.commit()


#: 测试进程起来时的真钟。有的测试把 `time.sleep` / `time.monotonic` 整个换掉(换成不睡、或往前拨的假钟),
#: `until` 用的是这两个,不受它们影响。
_real_sleep = time.sleep
_real_monotonic = time.monotonic


class module_time:  # noqa: N801 — 用起来像一个模块(`module_time(sleep=...)` 顶替某个模块里的 `time`)
    """给**一个模块**换上它自己的 `time`:只换给出的几个函数,其余照真的 time 模块。

    `monkeypatch.setattr(http_retry.time, "sleep", ...)` 看着像只换了 http_retry 的,换的其实是整个进程的
    `time.sleep` —— 同一进程里别的线程(看护、回收、这条测试起的后台线程)也跟着不睡了、拿到假钟了。要换就换模块上的
    名字:`monkeypatch.setattr(http_retry, "time", module_time(sleep=lambda *_: None))`。
    """

    def __init__(self, **overrides) -> None:
        self.__dict__.update(overrides)

    def __getattr__(self, name: str):
        return getattr(time, name)


@contextlib.contextmanager
def lock_wait(seconds: float):
    """这一段里写入等写锁的上限换成 `seconds`(`core.db.LOCK_WAIT_SECONDS`):要「等满了还没拿到锁」的测试
    不必陪着等满 30 秒。连接在建立时读这个数,所以进出各清一次连接池,这一段里新建的连接都用它。"""
    from app.core import db as core_db

    saved = core_db.LOCK_WAIT_SECONDS
    core_db.LOCK_WAIT_SECONDS = seconds
    engine.dispose()
    try:
        yield
    finally:
        core_db.LOCK_WAIT_SECONDS = saved
        engine.dispose()


def until(predicate, timeout: float = 30.0, interval: float = 0.02) -> bool:
    """等一个条件成立:成立就返回 True,到上限还不成立返回 False —— 调用处写 `assert until(...), "等的是什么"`。

    上限给足:条件一成立就返回,给多大都不花钱;只在真红的时候多等一会儿。不要写「睡 0.3 秒,它应该已经……了」。
    """
    deadline = _real_monotonic() + timeout
    while True:
        if predicate():
            return True
        if _real_monotonic() >= deadline:
            return False
        _real_sleep(interval)


def wait_status(client, job_id: str, timeout: float = 60.0) -> str:
    """等任务落终态,返回它;等满 `timeout` 还没落就返回当时的状态(断言会说清是哪一种)。

    上限是 60 秒而不是 10 秒:状态一落就返回,给多大都不花钱;而 code 节点每次要建、起、删一个容器,几套测试同时跑时
    十几秒也正常 —— 10 秒的上限让这类用例看到还在 running 就判了红(全套 23 分钟那次实测)。
    """
    deadline = time.monotonic() + timeout
    status = "queued"
    while time.monotonic() < deadline:
        status = client.get(f"/api/jobs/{job_id}").json()["status"]
        if status in ("succeeded", "failed", "cancelled"):
            return status
        time.sleep(0.15)
    return status


def wait_settled(client, job_id: str, timeout: float = 30.0) -> str:
    """等任务落终态,**再等落终态之后的收拾也做完**,返回终态。

    任务线程先提交终态,收拾(`jobs.register_settle_listener` 登记的:把失败原因抄到生成记录上、关掉这次运行开的浏览器
    会话……)挂在那次提交的 after_commit 上,在同一条线程里另开事务做。`wait_status` 看到 `failed` 的那一刻,收拾可能
    还没提交 —— 断言收拾的结果(生成记录的 `error`、会话是不是关了)就得用这个,不然机器一忙就读到收拾之前的样子。
    收拾跑在任务线程里,任务线程都结束了,收拾就一定做完了。
    """
    status = wait_status(client, job_id, timeout=timeout)
    if status in ("succeeded", "failed", "cancelled") and not wait_for_idle_jobs(timeout=timeout):
        raise AssertionError(f"任务 {job_id} 已经 {status},它的线程 {timeout} 秒还没结束 —— 落终态之后的收拾卡住了")
    return status


def add_provider(db, *, model: str = "", capability_ids=None, owner_username: str = "", make_default: bool = True, **fields):
    """建一条连接、它的模型行,以及一把钥匙。

    档案上不再有 default_model —— 模型是独立实体。直接构造 ProviderProfile 而不建模型行的
    话,任何按能力解析模型的地方都会拿到空串(这正是重构时十几条测试红掉的原因,而它们红得
    有道理:少了模型行,那条连接确实没有可用模型)。

    钥匙同理:`api_key` / `oauth_credential` 不再是连接上的列(见 domain/providers/credentials),
    传进来的落成**某个人**的钥匙 —— 默认是最早那个账号。要指名给谁就传 owner_username。
    没有"共享钥匙"这回事:每个人配自己的。
    """
    from app.db.models import ProviderProfile, User
    from app.domain.providers import credentials as provider_credentials
    from app.domain.providers import models as provider_models

    api_key = fields.pop("api_key", None)
    oauth_credential = fields.pop("oauth_credential", None)
    secrets = fields.pop("secrets", None)
    model_catalog = fields.pop("model_catalog", None)

    # 连接归人(见 db.models.ProviderProfile)。**主人和钥匙的主人是同一个** —— 分开的话
    # 造出来的是一条没人能用的连接:主人看得见但没钥匙,有钥匙的那个看不见它。
    query = db.query(User)
    owner = (
        query.filter(User.username == owner_username).one()
        if owner_username
        else query.order_by(User.created_at).first()
    )
    fields.setdefault("owner_user_id", owner.id if owner is not None else "")
    profile = ProviderProfile(**fields)
    db.add(profile)
    db.flush()
    if model:
        row = provider_models.upsert(db, profile, model, source="manual", capability_ids=capability_ids)
        # 顺手设成**钥匙主人自己的**默认。取默认模型没有任何兜底(既没有"随便挑一个",也没有
        # "部署默认"——见 provider_models.resolve_default),所以"配好了一条连接"在测试里必须包含
        # "某个人把它设成了自己的默认"。真实使用里也是同一步:谁配的钥匙,谁顺手选一下。
        # 已经有默认的能力不覆盖;要测「没有默认时怎么办」传 make_default=False。
        from app.domain.providers import defaults as provider_defaults

        if make_default:
            for capability in provider_models.effective_capabilities(row) if owner is not None else ():
                if provider_defaults.get_row(db, capability, owner.id) is None:
                    provider_defaults.set_default(db, capability, row, owner_user_id=owner.id)
    if api_key is not None or oauth_credential is not None or secrets or model_catalog is not None:
        if owner is not None:
            credential = provider_credentials.upsert(
                db, profile.id, owner.id, api_key=api_key or "", secrets=secrets or None
            )
            credential.oauth_credential = oauth_credential
            credential.model_catalog = model_catalog
    db.flush()
    return profile


@contextlib.contextmanager
def acting_as(db, user_id: str | None = None):
    """以某个人的身份跑一个工作流节点。

    引擎跑工作流时,节点通过 `jobs.current_actor` 拿到"这活儿替谁干"(父 job 上记着)。测试直接
    调节点时没有父 job —— 于是取供应商会拿不到任何钥匙。这里补上引擎本来会建立的那层上下文,
    而不是让领域代码去容忍"没有人"(那正是钥匙归人要消灭的状态)。

    用**调用方自己的会话**建这个 job:另开一个会话会和调用方尚未提交的行打架。

    建的是**不钉修订**的那一种任务(和画板跑一个节点同一种,`board_run`):只说替谁干,不说跑的是哪一版图。
    写成 `workflow` 却不钉修订,就成了「说不出执行的是哪一版」的工作流运行 —— 那样的运行谁的连接、账号都借不到
    (见 workflows.authority._voucher、ADR 0047),测的就不是节点本身了。
    """
    from app.db.models import User, Workspace
    from app.domain import jobs as jobs_domain

    actor = user_id or db.query(User).order_by(User.created_at).first().id
    job = jobs_domain.create_job(
        db,
        workspace_id=db.query(Workspace).first().id,
        kind="board_run",
        payload={},
        created_by=actor,
    )
    db.flush()
    token = jobs_domain.set_parent_job(job.id)
    try:
        yield actor
    finally:
        jobs_domain.reset_parent_job(token)


def make_voice(workspace_id: str, name: str = "测试音色") -> str:
    """在这个工作区的配音库里建一条克隆音色,返回 id。克隆那条路会核对音色的工作区。"""
    from app.core.db import SessionLocal
    from app.db.models import Voice

    with SessionLocal() as db:
        voice = Voice(workspace_id=workspace_id, name=name, reference_key="voices/ref.wav")
        db.add(voice)
        db.commit()
        return voice.id


def synthesize_cloned(client, voice_id: str, text: str, *, model: str = ""):
    """用本机克隆念配音库里的一把嗓子(`POST /api/tts/synthesize`,音色是一个 VoiceRef,ADR 0087)。工作区取那把嗓子的。"""
    from app.core.db import SessionLocal
    from app.db.models import Voice

    with SessionLocal() as db:
        workspace_id = db.get(Voice, voice_id).workspace_id
    voice = {"engine": "builtin:clone", "cloned_voice": voice_id, **({"model": model} if model else {})}
    return client.post("/api/tts/synthesize", json={"workspace_id": workspace_id, "text": text, "voice": voice})


def executable_source(module_or_path: object) -> str:
    """一个模块**会被执行的那部分**源码 —— 注释和 docstring 都剥掉。

    这条助手存在,是因为同一个错在这一轮里犯了五次:测试想断言"某段旧代码不在了",于是在源码
    文本里搜它 —— 而**解释这次改动的注释里正好引用了那段旧代码**,断言当场打到自己身上。

    判据和扫描面差一点点,棘轮就会误报或漏报;而误报和漏报一样坏,因为它教人学会忽略它。
    """
    import ast
    import inspect
    from pathlib import Path as _Path

    if isinstance(module_or_path, (str, _Path)):
        source = _Path(module_or_path).read_text(encoding="utf-8")
    else:
        source = inspect.getsource(module_or_path)  # type: ignore[arg-type]
    tree = ast.parse(source)
    # ast.unparse 只输出语法树 —— 注释本来就不在树里,docstring 在这里显式摘掉。
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree)


def user_id(username: str = "tester") -> str:
    """这个用户名的 id。修订要记作者(见 workflows.revisions),测试直接调领域函数时从这里取。"""
    from app.core.db import SessionLocal
    from app.db.models import User

    with SessionLocal() as db:
        return db.query(User).filter(User.username == username).one().id


def board_revision(client, board_id: str, workspace_id: str) -> int:
    """这张画板现在的版本号。存画布、在画板上跑产出者都要带着它(base_revision 必填)。"""
    return client.get(f"/api/boards/{board_id}", params={"workspace_id": workspace_id}).json()["revision"]


def run_on_board(client, board_id: str, workspace_id: str, *, producer: str, item_id: str, kind: str,
                 form: dict, x: float = 0, y: float = 0, base_revision: int | None = None, **request):
    """在画板上跑一次产出者(`POST /api/boards/{id}/run`)。没给版本号就取这张板现在的那一版。"""
    body = {
        "workspace_id": workspace_id,
        "base_revision": base_revision if base_revision is not None else board_revision(client, board_id, workspace_id),
        "item_id": item_id,
        "kind": kind,
        "x": x,
        "y": y,
        "producer": producer,
        "form": form,
    }
    return client.post(f"/api/boards/{board_id}/run", json=body, **request)


def run_on_board_settled(client, board_id: str, workspace_id: str, **run):
    """在画板上跑一次、**等它落定**再回:写字、截取、能力都是后台任务,产出(或失败原因)由回执落回那一格。

    起任务之前就被拒的(没写要求、没配连接……)照原样回那一次的回包;起起来了就等进程内的任务跑完,回这张画板
    此刻的样子(`GET /api/boards/{id}` 的回包,`canvas` 里那一格已经落定)。要在打桩(假模型)的 `with` 里调:
    任务线程是在这里等完的。"""
    from app.domain.jobs import wait_for_idle_jobs

    started = run_on_board(client, board_id, workspace_id, **run)
    if started.status_code != 200:
        return started
    assert wait_for_idle_jobs(timeout=60), "画板上跑的任务一直没落定"
    return client.get(f"/api/boards/{board_id}", params={"workspace_id": workspace_id})


def pinned(db, workflow) -> dict:
    """一条工作流 job 的载荷:钉住这条工作流的当前修订,和 engine.start_workflow_job 一样。

    节点里用私有账号 / 档案 / 本机文件时,被执行那一版的作者也要用得了(见 workflows.authority);
    说不出是哪一版的运行没有担保人。测试直接建 job 调节点时,从这里拿引擎本来会写的那份载荷。
    """
    from app.domain.workflows.revisions import current_workflow_revision

    revision = current_workflow_revision(db, workflow)
    return {"workflow_id": workflow.id, "workflow_revision_id": revision.id, "workflow_revision": revision.revision}


def settled_card(card_id: str, timeout: float = 30.0):
    """等自动放行判完、批准了的执行走到终态(approved 是中间态),再读这张确认卡(脱离会话的 ORM 行)。"""
    from app.core.db import SessionLocal
    from app.db.models import ToolConfirmation

    assert wait_for_idle_autopilot(timeout)
    deadline = time.monotonic() + timeout
    while True:
        with SessionLocal() as db:
            row = db.get(ToolConfirmation, card_id)
            db.expunge(row)
        if row.status != "approved" or time.monotonic() > deadline:
            return row
        time.sleep(0.02)


def register_temporary_tool(monkeypatch, fn, *, effect: str = "writes") -> None:
    """测试里临时登记一个智能体工具(和 `@tool` 登记的同一个待遇:HTTP 通道认得它)。测试结束自动撤掉。"""
    from app.agent_tools.registry import parameters_schema
    from app.domain.agent.tools import catalog
    from app.domain.agent.tools.catalog import ToolDefinition

    definition = ToolDefinition(
        name=fn.__name__, description=fn.__doc__ or "", parameters=parameters_schema(fn), effect=effect,
        awaits_answer=False, needs="", kit=None, audience="everyone", function=fn,
    )
    monkeypatch.setitem(catalog._DEFINITIONS, fn.__name__, definition)
