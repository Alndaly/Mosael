"""后果**不在这个应用里**的那几件事:发出去的帖子、别人服务器上的改动、本机跑过的代码,
以及用用户已登录的身份开浏览器。

前面几档最坏是花钱或改坏自己的数据(撤得回),这一档撤不回来 —— 卡上的措辞要和「编辑时间线」
明显不同,用户才会真的看一眼再点。"""

from __future__ import annotations

from typing import Any

from pydantic import Field
from sqlalchemy.orm import Session

from app.core.i18n import LocalizedError, fragment
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError
from sqlalchemy import select

from app.db.models import Asset, PublishAccount, User
from app.domain import sharing
from app.domain.publish import (
    PLATFORM_ACTIONS, content_kinds, normalize_options, publish_actions, start_publish, use_cases as publish_uc,
)
from app.domain.workflows.executors.basic import run_http, run_python


def _summarize_publish_asset(db: Session, payload: dict[str, Any]) -> Summary:
    title = str(payload.get("title") or "").strip()
    what = fragment("confirm_publishTitled", title=title) if title else fragment("confirm_publishUntitled")
    if payload.get("_publish_account"):
        return "confirm_publishCollection", {
            "what": what, "count": payload["_count"], "account": payload["_publish_account"],
            "kind": payload["_kind"], "visibility": payload["_visibility"],
        }
    return "confirm_publishAsset", {"what": what}

def _publication(
    db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None,
) -> tuple[PublishAccount, list[Asset], str, dict[str, Any]]:

    user = db.get(User, actor) if actor else None
    if user is None:
        raise ConfirmationError("confirmErr_noActor")
    publish_uc.ensure_can_publish(db, user, workspace_id)
    single = str(payload.get("asset_id") or "").strip()
    ids = [one.strip() for one in payload.get("asset_ids") or []]
    if (single and ids) or any(not one for one in ids):
        raise ConfirmationError("confirmErr_publishAssetList")
    try:
        account, assets = publish_uc.publishing_inputs(
            db, workspace_id, str(payload["account_id"]), [single] if single else ids,
        )
    except publish_uc.NotInWorkspace as exc:
        if exc.key == "routeErr_publishAccountNotInWorkspace":
            raise ConfirmationError("confirmErr_publishAccountNotFound") from exc
        raise ConfirmationError("confirmErr_assetNotFound") from exc
    kind = str(payload.get("content_kind") or "").strip()
    if not kind:
        kind = "article" if not assets and "article" in content_kinds(account.platform) else "video"
    if kind == "article" and len(assets) > 1:
        raise ConfirmationError("publishErr_articleTooManyAssets", count=len(assets))
    if kind == "video" and not assets:
        raise ConfirmationError("confirmErr_assetNotFound")
    if any(asset.kind != ("video" if kind == "video" else "image") for asset in assets):
        raise ConfirmationError("confirmErr_publishMediaKind", kind=kind)
    action = str(payload.get("action") or "").strip()
    options = dict(payload.get("options") or {})
    option_action = str(options.pop("action", "") or "").strip()
    if action and option_action and option_action != action:
        raise ConfirmationError("confirmErr_publishActionsConflict")
    action = action or option_action
    if action:
        if action not in publish_actions(account.platform):
            raise ConfirmationError(
                "confirmErr_publishActionUnsupported",
                action=action,
                platform=account.platform,
            )
        if account.platform in PLATFORM_ACTIONS:
            options["action"] = action
    return account, assets, kind, options


def _validate_publication(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    if not (payload.get("asset_ids") is not None or payload.get("options") or payload.get("tags")):
        return
    try:
        account, assets, kind, options = _publication(db, workspace_id, payload, actor)
        sharing.ensure_usable(db, "publish_account", account, actor)
        selected = normalize_options(account.platform, options)
    except LocalizedError as exc:
        raise ConfirmationError.relay(exc) from exc
    payload.update(_publish_account=f"{account.platform} / {account.name}", _count=len(assets), _kind=kind,
                   _visibility=selected.get("visibility") or selected.get("action") or "—")


def _execute_publish_asset(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload
    account, assets, kind, options = _publication(db, confirmation.workspace_id, payload, actor)
    body = str(payload.get("body") or "")
    task = start_publish(
        db,
        workspace_id=confirmation.workspace_id,
        account=account,
        assets=assets,
        kind=kind,
        title=str(payload.get("title") or ""),
        description=str(payload.get("description") or "") if kind == "video" else "",
        body=body if kind != "video" else "",
        tags=list(payload.get("tags") or []),
        short_title=str(payload.get("short_title") or ""),
        options=options or None,
        # 批准这张卡的人 —— 智能体自己不是主体,它用的是批准者的授权(见 confirmations._execute_approved)。
        actor=actor,
    )
    return {"task_id": task.id, "status": task.status}

def _validate_http_request(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    url = str(payload.get("url") or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        # file:// 会把本机文件读成「请求结果」交回给模型。只认 http(s),而且在**开卡时**就认 ——
        # 一张说不清要请求什么的卡,没有让用户去点批准的道理。
        raise ConfirmationError("confirmErr_httpOnly")

def _summarize_http_request(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_httpRequest", {
        "method": payload.get("method", "POST"),
        "url": str(payload.get("url") or "")[:120],
    }

def _execute_http_request(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload

    return run_http(
        method=str(payload.get("method") or "POST"),
        url=str(payload["url"]),
        headers={str(k): str(v) for k, v in (payload.get("headers") or {}).items()},
        body=str(payload.get("body") or ""),
    )

def _validate_run_code(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    from app.domain import sandbox

    if sandbox.active_backend() is None:
        raise ConfirmationError(
            "这台机器上没有可用的代码隔离环境,因此不执行代码。请在部署机上安装并启动 Docker。"
        )

def _summarize_run_code(db: Session, payload: dict[str, Any]) -> Summary:
    code = str(payload.get("code") or "")
    head = code.strip().splitlines()[0][:60] if code.strip() else ""
    return "confirm_runCode", {
        "chars": len(code),
        "head": fragment("confirm_codeHead", head=head) if head else "",
    }

def _execute_run_code(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload

    return run_python(str(payload.get("code") or ""), dict(payload.get("inputs") or {}))

def _validate_run_host_code(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    from app.domain import host_code

    reason = host_code.available()
    if reason:
        raise ConfirmationError(reason)

def _summarize_run_host_code(db: Session, payload: dict[str, Any]) -> Summary:
    code = str(payload.get("code") or "")
    head = code.strip().splitlines()[0][:60] if code.strip() else ""
    return "confirm_runHostCode", {
        "chars": len(code),
        "head": fragment("confirm_codeHead", head=head) if head else "",
    }

def _execute_run_host_code(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    from app.domain import host_code, host_files

    payload = confirmation.payload
    # 不隔离的代码能读写这台电脑上的一切 —— 它是部署主人的,批准的人得是部署管理员
    # (见 domain/host_files)。同事经远程访问批准这张卡,读不到主人的文件。
    try:
        host_files.ensure_whole_machine(db, actor=actor)
    except host_files.HostFileNotAllowed as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    try:
        return {
            "job_id": host_code.start_job(
                db,
                workspace_id=confirmation.workspace_id,
                code=str(payload.get("code") or ""),
                inputs=dict(payload.get("inputs") or {}),
                created_by=actor,
            ).id,
        }
    except host_code.HostCodeError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc

def _validate_browser_open(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    url = str(payload.get("url") or "").strip()
    if url and not (url.startswith("http://") or url.startswith("https://")):
        raise ConfirmationError("confirmErr_browserHttpOnly")

def _summarize_browser_open(db: Session, payload: dict[str, Any]) -> Summary:
    url = str(payload.get("url") or "").strip()
    named = str(payload.get("session_mode")) == "named"
    return "confirm_browserOpen", {
        "mode": fragment("confirm_browserNamed" if named else "confirm_browserEphemeral"),
        "target": fragment("confirm_browserTarget", url=url) if url else "",
    }

def _agent_owner(confirmation: Any) -> str:
    """智能体开的浏览器会话归**哪次对话**:同一次对话里再开同名会话是复用,别的对话、别的人开就是「被占用」。

    此前 owner 一律是 ("agent", ""):所有人、所有对话共用同一个具名会话 —— A 的对话登录好的视图,B 的对话
    接着在上面点。外部智能体(MCP / 飞书)的卡没有对话,就归这张卡自己。没人关的会话按空闲收回
    (见 browser.reclaim_idle_sessions)。
    """
    return str(confirmation.session_id or confirmation.id)


def _execute_browser_open(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload
    from app.domain import browser as browser_domain

    session = browser_domain.open_session(
        db,
        workspace_id=confirmation.workspace_id,
        kind="named" if str(payload.get("session_mode")) == "named" else "ephemeral",
        name=str(payload.get("session_name") or ""),
        owner_kind="agent",
        owner_id=_agent_owner(confirmation),
        actor=actor,
    )
    notice = browser_domain.login_notice(db, session)
    url = str(payload.get("url") or "").strip()
    status = _agent_navigate(browser_domain, session.id, url) if url else None
    return {"session_id": session.id, "url": url, "status": status, **({"notice": notice} if notice else {})}


def _agent_navigate(browser_domain: Any, session_id: str, url: str) -> int | None:
    """智能体打开网址:404 / 5xx 的错误页照样打开、状态码交给模型 —— 它读得懂页面上写了什么,自己决定下一步。
    (工作流节点默认把错误页当失败,那里没有人在看着。)"""
    out = browser_domain.run_action(session_id, "navigate", {"url": url, "allow_error_page": True})
    status = out.get("value")
    return status if isinstance(status, int) else None

def _validate_browser_pool_open(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    from app.domain import browser as browser_domain

    url = str(payload.get("url") or "").strip()
    if url and not (url.startswith("http://") or url.startswith("https://")):
        raise ConfirmationError("confirmErr_browserHttpOnly")
    try:
        profile = browser_domain.get_profile(db, workspace_id, str(payload.get("profile_id") or ""))
    except browser_domain.BrowserDomainError as exc:
        raise ConfirmationError(str(exc)) from exc
    # 把档案名/平台落进 payload,让确认卡点名是哪个登录身份(_summarize 无 db)。
    payload["profile_name"] = profile.name
    account = db.scalar(select(PublishAccount).where(PublishAccount.profile_id == profile.id))
    payload["platform"] = account.platform if account else None

def _summarize_browser_pool_open(db: Session, payload: dict[str, Any]) -> Summary:
    name = str(payload.get("profile_name") or payload.get("profile_id") or "")
    platform = payload.get("platform")
    who = (fragment("confirm_profilePublish", name=name, platform=platform) if platform
           else fragment("confirm_profileGeneric", name=name))
    url = str(payload.get("url") or "").strip()
    return "confirm_browserPoolOpen", {
        "who": who,
        "target": fragment("confirm_browserTarget", url=url) if url else "",
    }

def _execute_browser_pool_open(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload
    from app.domain import browser as browser_domain

    # 用户已在确认卡上显式授权使用这个登录身份 → 在该池档案分区开会话(受租约)。
    # 「批准」只是同意,不是权限:批准的人自己得能用这个档案 —— 别人的私有档案在 open_session 里被拒。
    session = browser_domain.open_session(
        db,
        workspace_id=confirmation.workspace_id,
        profile_id=str(payload.get("profile_id") or ""),
        owner_kind="agent",
        owner_id=_agent_owner(confirmation),
        actor=actor,
    )
    url = str(payload.get("url") or "").strip()
    status = _agent_navigate(browser_domain, session.id, url) if url else None
    return {"session_id": session.id, "url": url, "status": status}

class PublishAssetRequest(CardRequest):
    """`publish_asset` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    account_id: str
    asset_id: str | None = None
    asset_ids: list[str] | None = Field(default=None, max_length=64)
    tags: list[str] | None = Field(default=None, max_length=24)
    short_title: str | None = Field(default=None, max_length=80)
    options: dict[str, Any] | None = None
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    body: str | None = Field(default=None, max_length=40000)
    content_kind: str | None = None
    action: str | None = None


confirmable_tool(ConfirmableTool(
    name="publish_asset",
    request=PublishAssetRequest,
    permission="external",
    cost="none",
    writes=("publish_tasks",),
    gate="publish",
    gate_label="公开发布",
    always_asks=lambda payload: bool(payload.get("_publish_account")),
    validate=_validate_publication,
    summarize=_summarize_publish_asset,
    execute=_execute_publish_asset,
))


class HttpRequestRequest(CardRequest):
    """`http_request` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    url: str
    method: str = "POST"
    headers: dict[str, Any] = {}
    body: str = ""


confirmable_tool(ConfirmableTool(
    name="http_request",
    request=HttpRequestRequest,
    permission="external",
    cost="none",
    #: 后果在应用之外
    writes=(),
    gate="http_request",
    gate_label="对外请求",
    summarize=_summarize_http_request,
    execute=_execute_http_request,
    validate=_validate_http_request,
))


class RunCodeRequest(CardRequest):
    """`run_code` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    code: str
    inputs: Any = None


confirmable_tool(ConfirmableTool(
    name="run_code",
    request=RunCodeRequest,
    permission="external",
    cost="none",
    #: 跑在隔离环境里,结果交回给智能体
    writes=(),
    gate="run_code",
    gate_label="沙箱执行代码",
    summarize=_summarize_run_code,
    execute=_execute_run_code,
    validate=_validate_run_code,
))


class RunHostCodeRequest(CardRequest):
    """`run_host_code` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    code: str
    inputs: Any = None


confirmable_tool(ConfirmableTool(
    name="run_host_code",
    request=RunHostCodeRequest,
    permission="external",
    cost="none",
    #: 后果在应用之外(这台电脑上)
    writes=(),
    gate="run_host_code",
    gate_label="不隔离执行代码",
    summarize=_summarize_run_host_code,
    execute=_execute_run_host_code,
    validate=_validate_run_host_code,
))


class BrowserOpenRequest(CardRequest):
    """`browser_open` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    url: str | None = None
    session_mode: Any = None
    session_name: str | None = None


confirmable_tool(ConfirmableTool(
    name="browser_open",
    request=BrowserOpenRequest,
    permission="edit",
    cost="none",
    #: 浏览器池的网页列表自己跟着会话走,不在缓存里
    writes=(),
    summarize=_summarize_browser_open,
    execute=_execute_browser_open,
    validate=_validate_browser_open,
))


class BrowserPoolOpenRequest(CardRequest):
    """`browser_pool_open` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    profile_id: str
    url: str | None = None


confirmable_tool(ConfirmableTool(
    name="browser_pool_open",
    request=BrowserPoolOpenRequest,
    permission="external",
    cost="none",
    #: 同上
    writes=(),
    summarize=_summarize_browser_pool_open,
    execute=_execute_browser_pool_open,
    validate=_validate_browser_pool_open,
))


