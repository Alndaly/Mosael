"""授权:这个人能不能碰这个工作区/这份素材。

**从 `app/core/permissions.py` 搬出来的。** 它原本住在 core —— 一个被二十几处 import 的底座,
却在对业务表(WorkspaceMember / Asset / Sequence)做鉴权。同一个文件里还挤着 FastAPI 的认证
插头(`Depends` / `Request` / `Query`),那部分现在在 `api/deps/auth.py`。

**为什么不整体搬进 api**(那里有 27/29 个调用点):授权必须能从**非 HTTP 入口**调用。飞书的
卡片回调不走路由,它和 HTTP 路由共用同一个 `authorize_and_approve`,而后者就在领域层调
`ensure_workspace_perm`(见 domain/agent/confirmations 的说明:两个入口各抄一遍校验时,
漏掉一处等于越权)。

**为什么抛领域异常而不是 HTTPException**:领域层此前 HTTPException 是 0 处。把 FastAPI 引进来
是拿一个倒置换另一个,而且换来的更糟 —— 领域逻辑正是要能脱离 HTTP 被 worker / MCP / 飞书复用。
状态码由 `api` 那一侧统一翻(见 main.py 的异常处理器),两个异常各自对应一个**故意的**答案:

- `NotVisible` → **404**:不是这个工作区的人,连"它存在"都不告诉他;
- `PermissionDenied` → **403**:是这里的人,但角色不够。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.credential_scope import within_scope
from app.core.i18n import LocalizedError
from app.domain.roles import role_at_least
from app.core.usage_scope import bind_workspace
from app.db.models import Asset, ProviderProfile, Sequence, User, WorkspaceMember


class PermissionDenied(LocalizedError):
    """是这个工作区的人,但角色不够。api 翻成 403。"""


class NotVisible(LocalizedError):
    """对他来说这个东西不存在(不是成员、或行本身没有)。api 翻成 **404 而不是 403** ——
    403 会告诉他"这个 id 是存在的",那正是要避免的泄漏。"""


def _member_row(db: Session, user: User, workspace_id: str) -> WorkspaceMember | None:
    """他在这个工作区的成员行 —— **工作区闸只此一处**,下面每个闸、问句都从这里取。

    凭据被限定在别的工作区时(外部应用,见 core/credential_scope)答「不是成员」:限定在 A 的令牌问 B,
    得到的和真不是成员同一个回答(404),连 B 存在都不告诉它。
    """
    if not within_scope(workspace_id):
        return None
    return db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )


def _membership(db: Session, user: User, workspace_id: str) -> WorkspaceMember:
    member = _member_row(db, user, workspace_id)
    if member is None:
        # Non-members get 404, never 403 — don't leak that the workspace exists.
        raise NotVisible("Not found")
    return member


# The current request's HTTP method, bound by the ASGI middleware in app/main.py.
# Lets the shared access chokepoint stay read-open but write-gated without every route
# passing the method through. Defaults to GET so non-HTTP call paths (tests, workers,
# daemon jobs) are treated as reads and never spuriously 403.


def ensure_workspace_member(db: Session, user: User, workspace_id: str) -> None:
    """Pure membership gate, method-agnostic — for read-only POSTs (search / retrieval
    test) that must stay open to viewers."""
    _membership(db, user, workspace_id)
    bind_workspace(workspace_id)


def ensure_workspace_access(db: Session, user: User, workspace_id: str) -> None:
    """**只读闸**:他是不是这个工作区的人。任何成员都能过。

    此前它还兼职判写权限 —— 「当前请求是不是 POST?是就额外要 edit」。那个方法名读自一个只在
    ASGI 中间件里绑定的 ContextVar,**默认 GET**,于是这道闸的正确性不取决于路由写了什么,而
    取决于它碰巧是从哪儿被调用的:后台线程(定时器、自动放行、工作流引擎、飞书回调)里同一个
    函数会安静地放行 viewer(ADR 0008 §2.2 与 D5,tests/test_write_permission_is_explicit.py
    里有复现)。

    现在要写的路由自己点名 `ensure_workspace_perm(..., "edit")`。少一个"聪明"的推断。
    """
    _membership(db, user, workspace_id)
    # 通过闸门 = 这次请求确实是关于这个工作区的。用量记账据此归属,不必再让每个调用点
    # 把 workspace_id 一路穿到底(见 core/usage_scope 的说明)。放在校验之后:没过闸门的
    # 请求不该在上下文里留下痕迹。
    bind_workspace(workspace_id)




def workspace_role(db: Session, user: User, workspace_id: str) -> str | None:
    member = _member_row(db, user, workspace_id)
    return member.role if member else None


#: 角色不够时说什么:按**要的那一档**给一句人话,说清要几档、找谁调。此前回的是开发者原话「Permission denied: edit」
#: 「Insufficient workspace role」,原样弹给只读成员(体检 UM-20)。
_NEEDS_ROLE = {
    "editor": "permErr_needsEditor",
    "admin": "permErr_needsAdmin",
    "owner": "permErr_needsOwner",
}


def _role_too_low(minimum: str) -> PermissionDenied:
    return PermissionDenied(_NEEDS_ROLE.get(minimum, "permErr_needsAdmin"))


def ensure_workspace_role(db: Session, user: User, workspace_id: str, minimum: str) -> str:
    """Member must hold at least `minimum` role. Returns the caller's role."""
    member = _membership(db, user, workspace_id)
    if not role_at_least(member.role, minimum):
        raise _role_too_low(minimum)
    return member.role


#: 老权限位 → 最低角色。**这不是一层新的间接**,是给 47 处调用点一次性换名的对照表:
#: 位与位之间的区别在这个产品里从来没有真实场景,而角色阶梯有。
_PERM_ROLE = {
    "upload": "editor",
    "edit": "editor",
    "delete": "editor",
    "export": "editor",
    "ai": "editor",
    "schedule": "editor",
    "publish": "editor",
    "members": "admin",
}


def minimum_role(perm: str) -> str:
    """这一类操作要哪一档角色(见 _PERM_ROLE)。

    **不认识的名字当场报错。** 此前不认识的名字悄悄落到 admin:找、补预览图的任务由编辑者发起(要 `edit`),轮询结果那一步
    写成了 `"view"` —— 表里没有这个名字,于是轮询要 admin,编辑者发起的任务自己看不到结果(403)。按最严的算看起来稳妥,
    实际是把一个笔误变成了一条只有低权限的人才撞得上、而且说不出原因的 403。要「只读」用 ensure_workspace_access。
    """
    try:
        return _PERM_ROLE[perm]
    except KeyError:
        raise ValueError(f"unknown workspace permission {perm!r}; known: {sorted(_PERM_ROLE)}") from None


def ensure_workspace_perm(db: Session, user: User, workspace_id: str, perm: str) -> None:
    """写闸:成员的角色要够。

    保留 `perm` 这个参数是为了让调用点自己说清「这是哪一类操作」—— 它读起来比一个裸的 "editor"
    有信息(`ensure_workspace_perm(..., "publish")` 一眼看出这条路由在发东西)。但它**不再是一个
    可以逐位开关的能力**,只是映射到一档角色(见 _PERM_ROLE)。名字得在表里(见 minimum_role)。
    """
    minimum = minimum_role(perm)
    member = _membership(db, user, workspace_id)
    if not role_at_least(member.role, minimum):
        raise _role_too_low(minimum)
    bind_workspace(workspace_id)


def holds_workspace_perm(db: Session, user: User, workspace_id: str, perm: str) -> bool:
    """`ensure_workspace_perm` 的问句版:不是成员或角色不够都答 False,不抛。

    给列表用 —— 「只列他能做的」要在出清单时就答出和写闸同一个结论,而不是等他点了再 403。
    """
    minimum = minimum_role(perm)
    role = workspace_role(db, user, workspace_id)
    return role is not None and role_at_least(role, minimum)


def ensure_deployment_admin(db: Session, user: User) -> None:
    """守**这个后端实例**的配置:网络出口、插件启用、解释器路径、模型下载。

    判据是 `users.is_deployment_admin` 一列 —— 一个事实,不是一个推断。

    此前它叫 `ensure_deployment_admin`,判据是「在**任意**工作区里是 owner/admin 且在那里持有某个
    权限位」。而任何登录用户都能新建工作区并在里面是 owner,所以那个判据是**自助的**:

        viewer 改实例级网络设置                  403
        他自己新建一个工作区之后再改一次          200   ← 复现过

    顺带,它的第二个条件从来没起过作用:editor 默认持有除 `members` 外的全部权限位,于是
    「持有 perm」恒真 —— 真正的判据只剩「角色 ≥ admin」。所以新判据不再接受 perm 参数。

    单机安装不受影响:那个人就是引导账号,库里第一个用户自动持有这一列。
    """
    if not user.is_deployment_admin:
        raise PermissionDenied("permErr_deploymentAdminOnly")




def require_asset(db: Session, user: User, asset_id: str, *, perm: str | None = None) -> Asset:
    """取素材并过闸。`perm` 是**写**路由必须点名的那一项(见 ensure_workspace_perm);
    只读路由不传,拿到的就是只读闸。"""
    asset = db.get(Asset, asset_id)
    if asset is None:
        raise NotVisible("Not found")
    if perm is None:
        ensure_workspace_access(db, user, asset.workspace_id)
    else:
        ensure_workspace_perm(db, user, asset.workspace_id, perm)
    return asset


def owning_workspace(db: Session, model: type, resource_id: str) -> str:
    """这份资源属于哪个工作区 —— 给**不带 workspace_id** 的只读详情路由用。

    素材和工作流的详情路由本来就不要 workspace_id(资源自带归属,见 require_asset),
    而笔记和画板要。这个不一致本身不是小事:引用胶囊的探活用的是同一个形状的 URL,
    于是点笔记和画板的胶囊**永远** 422 —— 界面上说的是「它已经不在了」,而它明明在。

    仍然要过闸:归属只决定"去哪个工作区问",能不能看由调用方的 ensure_* 说了算。
    """
    resource = db.get(model, resource_id)
    if resource is None:
        raise NotVisible("Not found")
    return str(resource.workspace_id)


def require_sequence_access(db: Session, user: User, sequence_id: str, *, perm: str | None = None) -> Sequence:
    """取序列并过闸。写路由传 `perm="edit"` —— 权限写在调用点上,而不是从请求方法推。"""
    sequence = db.get(Sequence, sequence_id)
    if sequence is None:
        raise NotVisible("Not found")
    if perm is None:
        ensure_workspace_access(db, user, sequence.workspace_id)
    else:
        ensure_workspace_perm(db, user, sequence.workspace_id, perm)
    return sequence


def require_own_profile(db: Session, user: User, profile_id: str, *, editing: bool = False) -> ProviderProfile:
    """**我自己那条**供应商连接,不是就当它不存在。

    连接归人(见 db.models.ProviderProfile)。"别人的连接"和"不存在的连接"对他是同一件事 ——
    回 403 等于告诉他这个 id 有效。归属判定只此一处:每个路由各写一遍的话,漏掉任何一处都不会
    报错,只会让那条路径能读到、改到别人的东西。(此前它是设置路由里的私有函数,被七个路由借用。)

    `editing=True`:要**改**这条连接本身(名字、端点、钥匙、模型行、参数模板)。插件连接改不得
    (ADR 0020)—— 它是插件实例在生成领域的把手,名字、地址、模型都跟着实例和插件目录走,
    在这里改了下次对齐就被冲掉,而用户会以为改成功了。去插件页改。

    **删掉的连接也是"不存在"**(见 connections.delete_connection):那一行留着只是为了让历史
    认得出处,不是一条还能读钥匙、改端点、拿来生成的连接。所以这里一并当它没有。
    """
    profile = db.get(ProviderProfile, profile_id)
    if profile is None or profile.deleted_at is not None or profile.owner_user_id != user.id:
        raise NotVisible("permErr_providerNotFound")
    if editing and profile.plugin_instance_id:
        raise PermissionDenied("permErr_providerManagedByPlugin")
    return profile
