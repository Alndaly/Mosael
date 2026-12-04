"""生成会话:建、删、他看得见的生成历史,以及两道闸 —— **看**和**写**。路由和生成漏斗都来这里问。

生成会话是某人的私人工作线程(见 domain/sharing.KINDS)。共享给同事是给他**看**;改名、删除、收进分组、
换模型 / 连接、在里面接着生成,只有主人。判据和对话会话一字不差,所以写在 domain/sharing
(`readable` / `writable` / `ensure_writable`),这里只绑上种类与权限档。每一条写路径被拒、读路径放行,
由 tests/test_generation_session_access.py 钉着。
"""

from __future__ import annotations

import base64
from datetime import datetime
from typing import Any

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.orm import Session

from app.db.models import GeneratedAsset, GenerationJob, GenerationSession, Job, ProviderUsageEvent, User
from app.domain import sharing
from app.domain.billing import usage
from app.domain.generation.origins import STUDIO, Origin
from app.domain.permissions import NotVisible

#: 共享记录里这一类叫什么(见 domain/sharing.KINDS)。
SHARE_KIND = "generation_session"


def generation_cursor(created_at: datetime, generation_id: str) -> str:
    """生成历史的一页游标:记录时间 + id。不把 SQL 排序键暴露给界面,翻页只认这个串。"""
    raw = f"{created_at.isoformat()}|{generation_id}".encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def parse_generation_cursor(cursor: str) -> tuple[datetime, str]:
    """游标解不开就是 422,不静默从头再来。"""
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        stamp, _, generation_id = raw.partition("|")
        if not stamp or not generation_id:
            raise ValueError
        return datetime.fromisoformat(stamp), generation_id
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("invalid generation cursor") from exc

#: 创作会话的种类和它们各属哪一「族」(ADR 0055 §2):生成管线的三种(ADR 0022),加上由配音那一族做的语音、播客。
#: 一条会话有了记录之后只在同一族里换模型 —— 视觉一族保留「拿上一张图生视频」;要念字、要出歌就新开一条。
SESSION_FAMILIES: dict[str, str] = {
    "image": "visual",
    "video": "visual",
    "audio": "music",
    "speech": "speech",
    "podcast": "podcast",
}
SESSION_KINDS: tuple[str, ...] = tuple(SESSION_FAMILIES)


def same_family(one: str | None, other: str | None) -> bool:
    """两种是不是同一族。认不出的种类(老库里的空值)不拦。"""
    if not one or not other or one not in SESSION_FAMILIES or other not in SESSION_FAMILIES:
        return True
    return SESSION_FAMILIES[one] == SESSION_FAMILIES[other]


def has_records(db: Session, session: GenerationSession) -> bool:
    return db.scalar(select(GenerationJob.id).where(GenerationJob.session_id == session.id).limit(1)) is not None


def readable_session(db: Session, user: User, session_id: str) -> GenerationSession:
    """他看得见的那条会话。看不见 = 不存在(404)。"""
    return sharing.readable(db, SHARE_KIND, user, session_id)


def writable_session(db: Session, user: User, session_id: str) -> GenerationSession:
    """他能改的那条会话:看得见(否则 404)+ 工作区的 `ai` 权限 + 是主人(否则 403)。"""
    return sharing.writable(db, SHARE_KIND, user, session_id, perm="ai")


def ensure_writable(db: Session, session: GenerationSession, actor_id: str | None) -> None:
    """写之前的最后一道:只有主人。生成漏斗往一条点了名的会话里放生成之前也过这里。"""
    sharing.ensure_writable(db, SHARE_KIND, session, actor_id)


# ---------- 任务总线上的生成 ----------
#
# 每次生成在任务总线(`jobs` 表)上也有一行,任务中心、生成页的进度都从那里读 —— 而那一行的 payload 里就是提示词
# 和整份请求。所以总线上的这一行跟着它那条生成所在的会话走:看不见那条会话,就看不见这个任务(否则「私有」
# 只挡住了会话列表,内容还在任务中心里);取消它是在那条会话里写,只有主人。不挂在生成记录上的任务(导出、转写、
# 工作流……)是工作区的,不受这里管。


def hidden_job_ids(db: Session, user: User, workspace_id: str) -> set[str]:
    """这个人在这个工作区看不见的生成任务 id。一次列表请求算一次,最近/运行中两条查询共同复用。"""
    visible_sessions = select(GenerationSession.id).where(sharing.visible_filter(SHARE_KIND, user, workspace_id))
    hidden = select(GenerationJob.job_id).where(
        GenerationJob.job_id.is_not(None),
        GenerationJob.session_id.is_not(None),
        GenerationJob.session_id.not_in(visible_sessions),
    )
    return {str(job_id) for job_id in db.scalars(hidden) if job_id}


def jobs_filter(job_id_column: Any, hidden: set[str]) -> Any:
    """`jobs` 表上可见任务的 SQL 条件。`hidden` 必须来自本次请求的 hidden_job_ids。"""
    return job_id_column.not_in(sorted(hidden))


def ensure_job_readable(db: Session, user: User, job_id: str) -> None:
    """按 id 看一个任务之前。它是某条会话里的生成时,得看得见那条会话(否则 404)。"""
    _session_of_job(db, user, job_id)


def ensure_job_writable(db: Session, user: User, job_id: str) -> None:
    """取消一个任务之前。它是某条会话里的生成时,得看得见(否则 404)且是会话主人(否则 403)。"""
    session = _session_of_job(db, user, job_id)
    if session is not None:
        ensure_writable(db, session, user.id)


def _session_of_job(db: Session, user: User, job_id: str) -> GenerationSession | None:
    session_id = db.scalar(select(GenerationJob.session_id).where(GenerationJob.job_id == job_id))
    return readable_session(db, user, session_id) if session_id else None


# ---------- 建、删 ----------


def new_session(
    db: Session,
    *,
    workspace_id: str,
    owner_user_id: str | None,
    title: str,
    provider_profile_id: str | None,
    model: str,
    kind: str,
    origin: Origin,
) -> GenerationSession:
    """开一条生成会话。界面上点「新生成」和生成漏斗里没点名会话时现开的那条,走的都是这里。

    **必须有主**:列表按 `owner_user_id == 我 或 被共享` 过滤,没主人的会话连建它的人自己都看不见。
    生成会话默认不共享给工作区(见 domain/sharing.KINDS),所以这里只记下主人。

    `origin`:在哪一处开的(ADR 0052,见 generation.origins)。创作页开的标题空着就是「新生成」;别处开的标题留空 ——
    界面写那一处现在叫什么(画板改了名跟着变、删了写「已删除的画板」),用户改过名才用他起的。
    """
    session = GenerationSession(
        workspace_id=workspace_id,
        owner_user_id=owner_user_id,
        title=title.strip() or ("新生成" if origin.kind == STUDIO else ""),
        provider_profile_id=provider_profile_id,
        model=model,
        kind=kind,
        origin_kind=origin.kind,
        origin_id=origin.id,
    )
    db.add(session)
    db.flush()
    return session


def session_at(db: Session, *, workspace_id: str, owner_user_id: str | None, origin: Origin) -> GenerationSession | None:
    """这个人在这一处的那条会话(ADR 0052 §2,D42):别处的生成一处一条。迁移之前一次一条的老会话没合并(D46),同一处可能
    有几条 —— 接着用最近用过的那条。"""
    return db.scalars(
        select(GenerationSession)
        .where(
            GenerationSession.workspace_id == workspace_id,
            GenerationSession.owner_user_id.is_(owner_user_id) if owner_user_id is None
            else GenerationSession.owner_user_id == owner_user_id,
            GenerationSession.origin_kind == origin.kind,
            GenerationSession.origin_id == origin.id,
        )
        .order_by(GenerationSession.updated_at.desc(), GenerationSession.id.desc())
        .limit(1)
    ).first()


def delete_session(db: Session, session: GenerationSession) -> None:
    """删会话,连同里面的生成记录、它们在任务总线上的那几行,和共享记录。"""
    job_ids = [
        job_id for job_id in db.scalars(select(GenerationJob.job_id).where(GenerationJob.session_id == session.id)) if job_id
    ]
    db.execute(delete(GenerationJob).where(GenerationJob.session_id == session.id))
    if job_ids:
        db.execute(delete(Job).where(Job.id.in_(job_ids)))
    db.execute(delete(GenerationSession).where(GenerationSession.id == session.id))
    sharing.forget(db, "generation_session", session.id)


# ---------- 他看得见的生成历史 ----------


def visible_history(
    db: Session, user: User, workspace_id: str, *, kind: str | None = None, session_id: str | None = None,
    before: str | None = None, limit: int | None = None,
) -> tuple[list[GenerationJob], bool]:
    """这个人在这个工作区里看得见的生成记录,按时间正序;每条带上全部产出与花费(瞬态属性)。

    记录跟着它所属的会话走:私有会话里生成的东西不该在工作区的总列表里露出来 —— 否则「私有」只挡住了
    标题,内容还在。不属于任何会话的老记录(session_id 为空)照旧全工作区可见。

    `before` 是上一页最旧一条的游标,`limit` 是这一页最多几条。返回 ``(按时间正序的这一页, 还有没有更早的)``:
    取 ``limit + 1`` 条来判断有没有下一页,多出来的那条下一轮会跟着更早的记录一起回来。
    """
    visible_sessions = select(GenerationSession.id).where(sharing.visible_filter(SHARE_KIND, user, workspace_id))
    stmt = select(GenerationJob).where(
        GenerationJob.workspace_id == workspace_id,
        (GenerationJob.session_id.is_(None)) | (GenerationJob.session_id.in_(visible_sessions)),
    )
    if session_id:
        if readable_session(db, user, session_id).workspace_id != workspace_id:
            raise NotVisible("Not found")
        stmt = stmt.where(GenerationJob.session_id == session_id)
    if kind:
        stmt = stmt.where(GenerationJob.kind == kind)
    # 按记录自身时间排序,不 join jobs:job 被任务中心清掉后(job_id 置空)
    # 记录仍要出现在会话历史里 —— inner join 会把它们整个吞掉。
    if limit is not None:
        if before:
            stamp, last_id = parse_generation_cursor(before)
            stmt = stmt.where(
                or_(
                    GenerationJob.created_at < stamp,
                    and_(GenerationJob.created_at == stamp, GenerationJob.id < last_id),
                )
            )
        newest = stmt.order_by(GenerationJob.created_at.desc(), GenerationJob.id.desc()).limit(limit + 1)
        rows = list(db.scalars(newest))
        more = len(rows) > limit
        rows = rows[:limit]
        generations = list(reversed(rows))
    else:
        generations = list(db.scalars(stmt.order_by(GenerationJob.created_at.asc(), GenerationJob.id.asc())))
        more = False
    _attach_costs(db, generations)
    _attach_assets(db, generations)
    return generations, more


def _attach_assets(db: Session, generations: list[GenerationJob]) -> None:
    """把每条生成的**全部**产出贴到瞬态属性上,供 GenerationJobOut 读。

    result_asset_id 那一栏只放得下封面,而一次生成可能出多份(图像接口的 n)。真正的账在
    generated_assets 里 —— 每一份产出一行。封面排第一,其余按它们登记的顺序跟在后面。
    """
    job_ids = [g.job_id for g in generations if g.job_id]
    by_job: dict[str, list[str]] = {}
    if job_ids:
        for row in db.scalars(select(GeneratedAsset).where(GeneratedAsset.job_id.in_(job_ids))):
            by_job.setdefault(str(row.job_id), []).append(row.asset_id)
    for gen in generations:
        cover = gen.result_asset_id
        rest = [one for one in by_job.get(gen.job_id or "", []) if one != cover]
        gen.result_asset_ids = ([cover] if cover else []) + rest  # type: ignore[attr-defined]


def _attach_costs(db: Session, generations: list[GenerationJob]) -> None:
    """把各生成记录的计费(用量事件 source_type=generation_job)贴到瞬态属性上,供 GenerationJobOut 读。

    一条生成可能有多个事件(started/succeeded…):已知费用按币种各自求和(usage.costs_by_currency,
    人民币和美元不相加;免费的、没扣钱的不算钱)。`cost_confidence` 是界面说哪一句的依据,按先后:花了钱的那几条的
    (估的、报的……)→ 有没定价的就是 `unknown`(「未定价」)→ 只有没扣钱的失败是 `not_billed`(「未扣费」,不是
    「费用 US$0.00」—— 没定价的模型失败了,账上那笔 0 的币种只是猜的)→ 只有免费的是 `free`。
    """
    ids = [g.id for g in generations]
    if not ids:
        return
    scope = (ProviderUsageEvent.source_type == "generation_job", ProviderUsageEvent.source_id.in_(ids))
    costs = usage.costs_by_currency(db, *scope, group_by=(ProviderUsageEvent.source_id,))
    seen: dict[str, set[str]] = {}
    for source_id, cost_micros, cost_confidence in db.execute(
        select(ProviderUsageEvent.source_id, ProviderUsageEvent.cost_micros, ProviderUsageEvent.cost_confidence).where(
            *scope
        )
    ).all():
        seen.setdefault(source_id, set()).add(cost_confidence if cost_micros is not None else "unknown")
    for gen in generations:
        gen.costs = costs.get((gen.id,), [])  # type: ignore[attr-defined]
        gen.cost_confidence = _cost_state(seen.get(gen.id, set()))  # type: ignore[attr-defined]


def _cost_state(found: set[str]) -> str | None:
    """一条生成的那几条账合起来该怎么说(见 _attach_costs)。"""
    spent = sorted(found - {"unknown", *usage.NOT_SPENT})
    if spent:
        return spent[0]
    for state in ("unknown", "not_billed", "free"):
        if state in found:
            return state
    return None
