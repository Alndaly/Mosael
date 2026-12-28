"""内容形状(ADR 0076):一条发布不只可能是视频。

这一版先把**数据和校验**立起来:平台声明自己能发哪几种形状(image-text / article),任务记下
`content_kind` 与多份素材 `asset_ids`,正文进 `body`;老数据靠默认值不必迁移。

测试钉三件事:
1. 注册表与 `contracts/platform-contracts.json`(真机核对的图数上限)**不能各说各的**;
2. `start_publish` 真的按平台声明拦(不认的形状、超张数、视频带多份);
3. 读的一侧对老任务有回退(`asset_ids` 为空 → `[asset_id]`),不然老记录会显示成「零份素材」。
"""

from __future__ import annotations

import json
from pathlib import Path

from app.core.db import SessionLocal
from app.db.models import PublishTask
from app.domain.publish import CONTENT_KINDS, PUBLISH_PLATFORMS, content_limits, content_kinds, implemented_kinds
from tests.util import create_asset, fresh_client, make_video_asset

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "platform-contracts.json"


def _client():
    return fresh_client()


def _workspace(client) -> str:
    return client.post("/api/workspaces", json={"name": "W"}).json()["id"]


def _account(client, workspace_id: str, platform: str) -> dict:
    response = client.post(
        "/api/publish/accounts",
        json={"workspace_id": workspace_id, "platform": platform, "name": f"{platform}-1", "config": {}},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _image(client, workspace_id: str, name: str) -> dict:
    return create_asset(
        client,
        {"workspace_id": workspace_id, "kind": "image", "name": name, "file_key": f"media/test-publish/{name}.jpg"},
    )


def test_every_declared_kind_is_one_of_the_three_real_shapes() -> None:
    for platform, meta in PUBLISH_PLATFORMS.items():
        assert "kinds" in meta, f"{platform}: 必须显式声明 kinds(空元组 = 仅登录/未接入发布)"
        declared = tuple(meta.get("kinds") or ())
        assert set(declared) <= set(CONTENT_KINDS), f"{platform} 声明了不存在的形状"
        if not declared:
            assert meta.get("login_only") is True, f"{platform}: 空 kinds 只能用于显式 login_only 的平台"
            continue
        for kind in declared:
            if kind == "video":
                continue
            #: 没核实过的上限允许是 None(B 站动态的图片张数就是这种);声明了就必须是正数。
            limit = content_limits(platform, kind).get("max_items")
            assert limit is None or limit > 0, platform


def test_image_limits_match_the_verified_platform_contract() -> None:
    """真机核对的上限只有一份事实:契约文件与后端注册表不能漂。"""
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    for platform, value in contract["platforms"].items():
        image_max = value["limits"].get("imageMax")
        if image_max is None:
            continue
        backend_max = content_limits(platform, "image-text").get("max_items")
        assert backend_max == image_max, (
            f"{platform}: 契约写 {image_max} 张,后端注册表写 {backend_max} —— 两份会漂"
        )


def test_wechat_official_articles_are_saved_as_drafts_without_assets() -> None:
    """微信公众号复用文档编辑器：长文不需要上传素材，草稿任务不带 media_paths。"""
    from tests.util import worker_client

    assert content_kinds("wechat-official") == ("article",)
    assert implemented_kinds("wechat-official") == ("article",)
    limits = content_limits("wechat-official", "article")
    assert limits["title_max"] == 64
    assert limits["cover"] == "optional"

    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "微信公众号")
    assert account["platform"] == "wechat-official"
    platforms = {one["platform"]: one for one in client.get("/api/publish/platforms").json()}
    assert platforms["wechat-official"]["kinds"] == ["article"]
    assert platforms["wechat-official"]["implemented_kinds"] == ["article"]

    response = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "content_kind": "article",
            "title": "从文档编辑器排版",
            "body": "<p>正文</p>",
            "asset_ids": [],
        },
    )
    assert response.status_code == 200, response.text
    task = response.json()
    assert task["asset_id"] is None
    assert task["asset_ids"] == []
    assert task["action"] == "draft"
    assert task["body"] == "<p>正文</p>"

    claimed = worker_client().post("/api/publish/worker/claim", json={"worker": "w1", "exclude_accounts": []})
    assert claimed.status_code == 200, claimed.text
    handed = claimed.json()["task"]
    assert handed["id"] == task["id"]
    assert handed["content_kind"] == "article"
    assert handed["media_paths"] == []


def test_wechat_inline_image_markers_resolve_to_worker_paths() -> None:
    from tests.util import worker_client

    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "微信公众号")
    image = _image(client, workspace_id, "inline-body")
    body = f"<p>正文前</p><p>MOSAEL_WX_IMAGE_{image['id']}</p><p>正文后</p>"
    response = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "asset_ids": [],
            "content_kind": "article",
            "title": "带正文图",
            "body": body,
        },
    )
    assert response.status_code == 200, response.text
    task = response.json()
    claimed = worker_client().post("/api/publish/worker/claim", json={"worker": "w-inline", "exclude_accounts": []})
    assert claimed.status_code == 200, claimed.text
    handed = claimed.json()["task"]
    assert handed["id"] == task["id"]
    assert handed["media_paths"] == []
    assert handed["inline_media"][image["id"]].endswith("inline-body.jpg")


def test_article_with_cover_none_can_be_created_without_assets() -> None:
    """小红书长文自己生成封面：没有封面素材也能建任务（此前第一步会因 items 为空炸掉）。"""
    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "xiaohongshu")
    response = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "content_kind": "article",
            "title": "没有封面",
            "body": "正文",
            "asset_ids": [],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["asset_id"] is None


def test_a_platform_that_has_no_article_shape_says_so() -> None:
    """文章形态是按平台真机核过的。

    X 的 Articles 入口 2026-10-24 找到了(`x.com/compose/articles` 的「Write」新建草稿),
    所以现在**声明** article;YouTube 仍然没有(Studio 里没有社区帖 / 长文入口)。"""
    assert "article" in content_kinds("x")  # Articles:编辑端点「Write」新建
    assert "article" not in content_kinds("youtube")
    assert "article" in content_kinds("xiaohongshu")  # 写长文(标题 64)
    assert "article" in content_kinds("douyin")  # 发布文章(正文 20000)


def test_image_text_task_keeps_every_asset_in_order() -> None:
    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "xiaohongshu")
    first = _image(client, workspace_id, "封面")
    second = _image(client, workspace_id, "第二张")

    response = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "content_kind": "image-text",
            "asset_ids": [first["id"], second["id"]],
            "title": "一条笔记",
            "body": "正文写在这里",
            "description": "",
            "tags": ["测试"],
        },
    )
    assert response.status_code == 200, response.text
    task = response.json()
    assert task["content_kind"] == "image-text"
    assert task["asset_ids"] == [first["id"], second["id"]]
    assert task["body"] == "正文写在这里"
    #: 第一份仍写进 asset_id —— 老读者(列表、作品查询)不用改。
    assert task["asset_id"] == first["id"]


def test_xiaohongshu_refuses_more_than_eighteen_images() -> None:
    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "xiaohongshu")
    ids = [_image(client, workspace_id, f"图{i}")["id"] for i in range(19)]

    response = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "content_kind": "image-text",
            "asset_ids": ids,
            "title": "太多了",
        },
    )
    assert response.status_code == 422
    assert "18" in response.text


def test_a_kind_the_platform_does_not_accept_is_refused_before_creating_anything() -> None:
    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "youtube")
    image = _image(client, workspace_id, "图")

    response = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "content_kind": "article",
            "asset_ids": [image["id"]],
            "title": "文章",
        },
    )
    assert response.status_code == 422
    assert client.get(f"/api/publish/tasks?workspace_id={workspace_id}").json() == []


def test_video_is_still_exactly_one_asset() -> None:
    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "douyin")
    one = make_video_asset(client, workspace_id)
    two = make_video_asset(client, workspace_id)

    response = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "content_kind": "video",
            "asset_ids": [one["id"], two["id"]],
            "title": "两条视频",
        },
    )
    assert response.status_code == 422


def test_a_body_over_the_platform_limit_is_refused() -> None:
    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "xiaohongshu")
    image = _image(client, workspace_id, "图")

    response = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "content_kind": "image-text",
            "asset_ids": [image["id"]],
            "title": "超长",
            "body": "字" * 1001,
        },
    )
    assert response.status_code == 422
    assert "1000" in response.text


def test_the_migration_backfills_the_single_asset_and_the_kind() -> None:
    """**形状由迁移统一,不靠运行时回退**。

    这一条此前测的是"读的一侧在 asset_ids 为空时回退到 [asset_id]" —— 那条回退让"老形状"永远
    活着。现在改成测迁移:空 asset_ids + 空 content_kind 的行,迁移后被填成「一份素材 / video」,
    而运行时只认库里那两个字段。
    """
    from app.db.migrations import _migrate_publish_tasks_get_content_shape

    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "douyin")
    asset = make_video_asset(client, workspace_id)
    created = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "asset_ids": [asset["id"]],
            "content_kind": "video",
            "title": "老形状",
        },
    ).json()

    with SessionLocal() as db:
        task = db.get(PublishTask, created["id"])
        #: 模拟迁移之前落下的那一行。
        task.asset_ids = []
        task.content_kind = ""
        db.commit()

    _migrate_publish_tasks_get_content_shape()

    with SessionLocal() as db:
        task = db.get(PublishTask, created["id"])
        assert task.asset_ids == [asset["id"]]
        assert task.content_kind == "video"


def test_the_worker_gets_every_asset_in_order_and_the_content_shape() -> None:
    """执行器认领时拿到的是**全部**素材(按顺序)与内容形状 —— 它按 kind 挑上传方法。"""
    from tests.util import worker_client

    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "xiaohongshu")
    first = _image(client, workspace_id, "封面")
    second = _image(client, workspace_id, "第二张")
    task = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "content_kind": "image-text",
            "asset_ids": [first["id"], second["id"]],
            "title": "一条笔记",
            "body": "正文",
        },
    ).json()

    worker = worker_client()
    claimed = worker.post("/api/publish/worker/claim", json={"worker": "w1", "exclude_accounts": []})
    assert claimed.status_code == 200, claimed.text
    payload = claimed.json()
    assert payload["task"]["id"] == task["id"]
    handed = payload["task"]
    assert handed["content_kind"] == "image-text"
    assert handed["body"] == "正文"
    assert len(handed["media_paths"]) == 2
    #: **只有一种形状**:`media_paths`(按顺序)。协议里不再有 `video_path` —— 视频就是第一个。
    assert "video_path" not in handed


def test_article_cover_requirement_is_declared_per_platform() -> None:
    """文章要不要封面,是**平台的声明**(`content.article.cover`),不是通用表单里的一句话。

    抖音文章的封面必填;微信公众号草稿、小红书长文、B站专栏、X 长文的封面可选。
    这条钉住两端的"谁说了算":后端声明。
    """
    assert content_limits("douyin", "article")["cover"] == "required"
    assert content_limits("xiaohongshu", "article")["cover"] == "optional"
    assert content_limits("bilibili", "article")["cover"] == "optional"
    assert content_limits("x", "article")["cover"] == "optional"
    #: 没声明的平台落到默认:可给可不给(不猜它不需要,也不硬说它需要)。
    assert content_limits("tiktok", "article").get("cover") in (None, "optional")


def test_a_required_cover_is_rejected_at_create_time_not_at_publish_time() -> None:
    """投稿时就拦:抖音文章没有封面,不该等执行器在真实页面上才发现。"""
    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "douyin")

    response = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "title": "一篇文章",
            "body": "正文",
            "content_kind": "article",
            "asset_ids": [],
            "tags": [],
            "options": {"visibility": "private"},
        },
    )
    #: 领域错误映射成 422(和"标题超长"那些同一条路);文案要说清"需要一张封面"。
    assert response.status_code == 422
    assert "封面" in response.text


def test_xiaohongshu_long_article_accepts_optional_cover() -> None:
    """小红书长文的「自定义封面」是可选素材:传了就记进任务,不传由平台生成。"""
    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "xiaohongshu")
    image = _image(client, workspace_id, "封面")

    response = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "title": "一篇长文",
            "body": "正文",
            "content_kind": "article",
            "asset_ids": [image["id"]],
            "tags": [],
            "options": {},
        },
    )
    assert response.status_code == 200, response.text
    created = response.json()
    with SessionLocal() as db:
        task = db.get(PublishTask, created["id"])
        assert task is not None and task.asset_ids == [image["id"]]


def test_publish_node_assets_are_required_only_for_image_text() -> None:
    """公众号文章可无封面素材；工作流节点的必填条件不能把文章也拦死。"""
    from app.domain.workflows.field_activation import config_field_required
    from app.domain.workflows.node_types import NODE_TYPES

    specs = NODE_TYPES["publish"]["config"]
    assert config_field_required(specs["asset_ids"], {"content_kind": "image-text"}, specs) is True
    assert config_field_required(specs["asset_ids"], {"content_kind": "article"}, specs) is False
    assert config_field_required(specs["asset_ids"], {"content_kind": "video"}, specs) is False
    assert config_field_required(specs["asset_id"], {"content_kind": "video"}, specs) is True


def test_agent_publish_card_can_publish_wechat_article_without_asset(monkeypatch) -> None:
    """智能体卡片的 publish_asset 也要能走文章/null 素材路径,复用同一个 start_publish。"""
    from types import SimpleNamespace

    import app.domain.agent.confirmable.external as external
    monkeypatch.setattr(external.publish_uc, "ensure_can_publish", lambda *_: None)
    from app.domain.agent.confirmable.external import PublishAssetRequest

    captured: dict = {}

    def fake_start_publish(db, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(id="task-1", status="pending")

    monkeypatch.setattr(external, "start_publish", fake_start_publish)

    class FakeDb:
        def get(self, model, key):
            return SimpleNamespace(workspace_id="w1", platform="wechat-official")

    request = PublishAssetRequest(account_id="acc-1", title="标题", body="正文", content_kind="")
    confirmation = SimpleNamespace(workspace_id="w1", payload=request.model_dump())
    result = external._execute_publish_asset(FakeDb(), confirmation, actor="user-1")

    assert result == {"task_id": "task-1", "status": "pending"}
    assert captured["kind"] == "article"
    assert captured["assets"] == []
    assert captured["body"] == "正文"
    assert captured["title"] == "标题"

def test_publish_node_separates_article_cover_from_image_text_gallery() -> None:
    from app.domain.workflows.field_activation import config_field_active
    from app.domain.workflows.node_types import NODE_TYPES

    fields = NODE_TYPES["publish"]["config"]
    assert config_field_active(fields["asset_ids"], {"content_kind": "image-text"}, fields) is True
    assert config_field_active(fields["asset_ids"], {"content_kind": "article"}, fields) is False
    assert config_field_active(fields["cover_asset_id"], {"content_kind": "article"}, fields) is True
    assert fields["cover_asset_id"]["editor"] == "asset_picker"
    assert config_field_active(fields["short_title"], {"content_kind": "video"}, fields) is True
    assert config_field_active(fields["short_title"], {"content_kind": "article"}, fields) is False


def test_x_image_text_is_one_weighted_body_without_title() -> None:
    from app.domain.publish import x_weighted_length

    assert x_weighted_length("你好") == 4
    assert x_weighted_length("a" * 10 + " https://example.com/" + "x" * 100) == 34
    limits = content_limits("x", "image-text")
    assert limits["title_max"] == 0
    assert limits["title_enabled"] is False
    assert limits["body_max"] is None

    client = _client()
    workspace_id = _workspace(client)
    account = _account(client, workspace_id, "X")
    image = _image(client, workspace_id, "x-post")

    def create(body: str):
        return client.post(
            "/api/publish/tasks",
            json={
                "workspace_id": workspace_id,
                "account_id": account["id"],
                "asset_ids": [image["id"]],
                "content_kind": "image-text",
                "title": "",
                "body": body,
            },
        )

    assert create("a" * 280).status_code == 200
    assert create("汉" * 141).status_code != 200
    assert create("https://example.com/" + "x" * 300).status_code == 200


def test_publish_asset_agent_tool_accepts_explicit_action(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.domain.agent.confirmable import external
    monkeypatch.setattr(external.publish_uc, "ensure_can_publish", lambda *_: None)

    captured: dict[str, object] = {}

    class _Db:
        def get(self, _model, _id):
            return SimpleNamespace(workspace_id="w1", platform="wechat-official")

    def fake_start_publish(_db, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(id="task-1", status="pending")

    original = external.start_publish
    external.start_publish = fake_start_publish
    try:
        external._execute_publish_asset(
            _Db(),
            SimpleNamespace(workspace_id="w1", payload={
                "account_id": "a1", "title": "标题", "body": "正文", "content_kind": "article", "action": "draft",
            }),
            actor="u1",
        )
    finally:
        external.start_publish = original
    assert captured["options"] == {"action": "draft"}


def test_wechat_api_config_requires_both_credentials_and_reaches_worker() -> None:
    from tests.util import worker_client

    client = _client()
    workspace_id = _workspace(client)
    cover = _image(client, workspace_id, "api-cover")
    bad = client.post(
        "/api/publish/accounts",
        json={
            "workspace_id": workspace_id,
            "platform": "wechat-official",
            "name": "只填一半",
            "config": {"wechat_api_app_id": "wx-app"},
        },
    )
    assert bad.status_code in (400, 422)
    account = client.post(
        "/api/publish/accounts",
        json={
            "workspace_id": workspace_id,
            "platform": "wechat-official",
            "name": "API 公众号",
            "config": {"wechat_api_app_id": "wx-app", "wechat_api_app_secret": "wx-secret"},
        },
    ).json()
    assert account["binding_status"] == "bound"
    assert account["config"]["wechat_api_app_secret"] == "••••••"
    task = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "asset_ids": [cover["id"]],
            "content_kind": "article",
            "title": "API 草稿",
            "body": "<p>正文</p>",
            "options": {"action": "draft"},
        },
    ).json()
    worker = worker_client()
    claimed = worker.post("/api/publish/worker/claim", json={"worker": "w-api", "exclude_accounts": []}).json()["task"]
    assert claimed["api_config"] == {"app_id": "wx-app", "app_secret": "wx-secret"}
    worker.patch("/api/publish/worker/report", json={"task_id": task["id"], "status": "success", "post": None})


def test_wechat_api_config_edit_keeps_secret_or_clears_credentials() -> None:
    from tests.util import worker_client

    client = _client()
    workspace_id = _workspace(client)
    cover = _image(client, workspace_id, "api-cover-edit")
    account = client.post(
        "/api/publish/accounts",
        json={
            "workspace_id": workspace_id,
            "platform": "wechat-official",
            "name": "API 公众号",
            "config": {"wechat_api_app_id": "wx-app", "wechat_api_app_secret": "wx-secret"},
        },
    ).json()
    worker = worker_client()

    updated = client.patch(f"/api/publish/accounts/{account['id']}", json={"config": {"wechat_api_app_id": "wx-new"}})
    assert updated.status_code == 200, updated.text
    assert updated.json()["config"]["wechat_api_app_secret"] == "••••••"
    task = client.post(
        "/api/publish/tasks",
        json={
            "workspace_id": workspace_id,
            "account_id": account["id"],
            "asset_ids": [cover["id"]],
            "content_kind": "article",
            "title": "编辑凭据后的草稿",
            "body": "<p>正文</p>",
            "options": {"action": "draft"},
        },
    ).json()
    claimed = worker.post("/api/publish/worker/claim", json={"worker": "w-api-edit", "exclude_accounts": []}).json()["task"]
    assert claimed["api_config"] == {"app_id": "wx-new", "app_secret": "wx-secret"}
    worker.patch("/api/publish/worker/report", json={"task_id": task["id"], "status": "success", "post": None})

    cleared = client.patch(f"/api/publish/accounts/{account['id']}", json={"config": {"wechat_api_app_id": ""}})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["config"].get("wechat_api_app_secret") in (None, "")
    assert cleared.json()["binding_status"] == "login_required"


