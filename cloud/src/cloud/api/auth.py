"""账号:注册、登录、登出、/me、删号。

**会话是一个 HttpOnly cookie,不是返回给 JS 的令牌。** 这是刻意的:官网这一期是纯浏览器页面,
令牌放进 localStorage 等于把长期凭据交给任何一段注入脚本。cookie 带 HttpOnly + SameSite=Lax,
写请求另过 `app.py` 的同源校验。
"""

from __future__ import annotations

from datetime import timedelta
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from cloud.api.deps import CurrentConfig, CurrentUser, DbSession, Hub
from cloud.config import API_PREFIX, CloudConfig
from cloud.domain import mfa as mfa_domain
from cloud.domain.identity import account_user, give_default_identity
from cloud.domain.email_codes import consume_code, issue_code
from cloud.phone import normalize_phone
from cloud.domain.phone_codes import consume_phone_code, issue_phone_code
from cloud.errors import CloudError
from cloud.limits import login as login_limits
from cloud.models import CloudDeviceToken, CloudSession, CloudUser, now
from cloud.security import hash_password, new_token, token_digest, verify_password

router = APIRouter(tags=["accounts"])


class EmailIn(BaseModel):
    email: EmailStr


class SignupIn(BaseModel):
    email: EmailStr
    #: 先 POST /signup/code 拿到的 6 位码。留空由路由给一句"请输入验证码",而不是 pydantic 的字段路径。
    code: str = Field(default="", max_length=12)
    #: 长度策略在路由里判 —— 报错要能说清"至少几位",而不是 pydantic 的字段路径。
    password: str = Field(min_length=1, max_length=512)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=512)


class LoginCodeIn(BaseModel):
    email: EmailStr
    code: str = Field(default="", max_length=12)


class PhoneIn(BaseModel):
    phone: str = Field(min_length=1, max_length=32)


class PhoneCodeIn(PhoneIn):
    code: str = Field(default="", max_length=12)


class PhoneLoginIn(PhoneIn):
    password: str = Field(min_length=1, max_length=512)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(default="", max_length=512)
    new_password: str = Field(min_length=1, max_length=512)


def _phone(body: PhoneIn) -> str:
    try:
        return normalize_phone(body.phone)
    except ValueError as exc:
        raise CloudError(400, "phone_invalid") from exc


def request_ip(request: Request) -> str:
    """限流用的来源 IP。

    nginx 用 `$remote_addr` **覆盖** X-Forwarded-For，uvicorn 的 proxy headers 再把它作为
    `request.client.host`；这里不再自己取 XFF，避免与 `app.client_ip()` 各取一端。
    """
    return request.client.host if request.client is not None else ""


def set_session_cookie(response: Response, config: CloudConfig, raw: str, max_age: int) -> None:
    # 一次性清理:早先的会话 cookie 被限定在 `/api/cloud/v1` 上,浏览器里可能还留着一条同名的。
    # 同名不同 path 的两条会一起发给接口,服务端收到哪条全看解析顺序 —— 那会让"登录了却像没登录"
    # 随机复现。发新 cookie 的同时把旧路径那条作废,不留两套。
    response.delete_cookie(config.cookie_name, path=API_PREFIX, httponly=True,
                           secure=config.cookie_secure, samesite="lax")
    response.set_cookie(
        config.cookie_name,
        raw,
        max_age=max_age,
        path=config.cookie_path,
        httponly=True,
        secure=config.cookie_secure,
        samesite="lax",
    )


def clear_session_cookie(response: Response, config: CloudConfig) -> None:
    response.delete_cookie(
        config.cookie_name,
        path=config.cookie_path,
        httponly=True,
        secure=config.cookie_secure,
        samesite="lax",
    )


def open_session(db, config: CloudConfig, user: CloudUser, response: Response) -> None:
    """给一次成功的认证发会话。注册、密码登录、验证码登录、第三方登录**共用这一条路径**,行为才不会分叉。

    官方账号**也走这一条**:它是一个由部署方持有密码的正常登录账号。它能不能登录取决于
    认证本身(密码 / 邮箱验证码),不取决于 `official` 这个公开标记 —— 这里没有特判,
    所以也就不存在"拿到密码 / 拿到码却换不到会话"的第三道闸。
    """
    if user.banned_at is not None:
        raise CloudError(403, "account_banned")
    raw = new_token()
    expires_at = now() + timedelta(days=config.session_ttl_days)
    db.add(CloudSession(token_hash=token_digest(raw), user_id=user.id, expires_at=expires_at))
    db.commit()

    set_session_cookie(response, config, raw, max_age=int((expires_at - now()).total_seconds()))
    response.headers["Cache-Control"] = "no-store"


def login_result(db, config: CloudConfig, user: CloudUser, response: Response) -> dict[str, object]:
    """一次主认证成功之后:开了 MFA 就发一次性票据,否则直接发会话。"""
    if user.banned_at is not None:
        raise CloudError(403, "account_banned")
    response.headers["Cache-Control"] = "no-store"
    if mfa_domain.enabled(user):
        ticket = mfa_domain.create_ticket(db, user, config)
        db.commit()
        return {"mfa_required": True, "ticket": ticket, "methods": ["totp", "recovery"]}
    open_session(db, config, user, response)
    return {"user": account_user(user)}


@router.post("/signup/code")
def signup_code(body: EmailIn, db: DbSession, request: Request) -> dict[str, object]:
    """注册第一步：发码。已注册邮箱仍回 409（产品选择），但先过失败计数，避免无限枚举。"""
    email = str(body.email).strip().lower()
    ip = request_ip(request)
    login_limits.check(email, ip)
    try:
        issue_code(
            db,
            email=email,
            purpose="signup",
            request_ip=ip,
            sender=request.app.state.code_sender,
        )
    except CloudError as exc:
        if exc.code == "email_taken":
            login_limits.failed(email, ip)
        raise
    login_limits.succeeded(email, ip)
    return {"sent": True}


@router.post("/signup", status_code=201)
def signup(body: SignupIn, db: DbSession, config: CurrentConfig, response: Response) -> dict[str, object]:
    """注册:**必须带邮箱验证码**,验过才建账号,并把 `email_verified_at` 写上。

    **注册成功即登录**:和密码 / 验证码登录共用同一个 `open_session`,响应里直接是会话
    cookie,紧接着 `GET /me` 就是 200。注册页不必再让用户"用刚设的邮箱登录一次"。
    """
    if len(body.password) < config.password_min_length:
        raise CloudError(400, "password_too_short", min=config.password_min_length)
    if len(body.password) > config.password_max_length:
        raise CloudError(400, "password_too_long", max=config.password_max_length)

    email = str(body.email).strip().lower()
    # 先看重复:已注册的邮箱没有可发的注册码,直接给 409,别让人先等一封邮件。
    if db.scalar(select(CloudUser.id).where(CloudUser.email == email)) is not None:
        raise CloudError(409, "email_taken")

    code = body.code.strip()
    if not code:
        raise CloudError(400, "email_code_required")
    consume_code(db, email=email, purpose="signup", code=code)

    user = CloudUser(email=email, password_hash=hash_password(body.password), email_verified_at=now())
    # 注册即给默认身份:新账号一进来就能分享,不用先去起名字(之后在「个人信息」里改)。
    give_default_identity(user)
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        # 并发注册同一个邮箱:唯一索引先撞上,给同一句人话。
        db.rollback()
        raise CloudError(409, "email_taken") from exc
    open_session(db, config, user, response)
    return {"user": account_user(user)}


@router.post("/login")
def login(body: LoginIn, request: Request, db: DbSession, config: CurrentConfig, response: Response) -> dict[str, object]:
    email = str(body.email).strip().lower()
    ip = request_ip(request)
    login_limits.check(email, ip)
    user = db.scalar(select(CloudUser).where(CloudUser.email == email))
    # 不区分"邮箱没注册"和"密码错" —— 否则这个接口就成了账号探测器。
    # 第三方登录建出来的账号 `password_hash` 为空:它没有密码可验,只能走验证码那条路。
    # 官方账号**不在这里特判**:它密码来自部署配置,和普通账号走同一条 verify_password。
    if (
        user is None
        or not user.password_hash
        or not verify_password(body.password, user.password_hash)
    ):
        login_limits.failed(email, ip)
        raise CloudError(401, "invalid_credentials")

    login_limits.succeeded(email, ip)
    return login_result(db, config, user, response)


@router.post("/login/phone")
def login_with_phone(body: PhoneLoginIn, request: Request, db: DbSession, config: CurrentConfig, response: Response) -> dict[str, object]:
    """手机号 + 密码登录。和邮箱密码登录共用会话与同一句 `invalid_credentials`。"""
    phone = _phone(body)
    ip = request_ip(request)
    login_limits.check(phone, ip)
    user = db.scalar(select(CloudUser).where(CloudUser.phone == phone))
    if (
        user is None
        or user.phone_verified_at is None
        or not user.password_hash
        or not verify_password(body.password, user.password_hash)
    ):
        login_limits.failed(phone, ip)
        raise CloudError(401, "invalid_credentials")
    login_limits.succeeded(phone, ip)
    return login_result(db, config, user, response)


@router.post("/login/code")
def send_login_code(body: EmailIn, db: DbSession, request: Request) -> dict[str, object]:
    """登录第一步:发码。**未注册邮箱也回同一句** `{"sent": true}`,不泄露这个邮箱有没有注册。"""
    email = str(body.email).strip().lower()
    issue_code(
        db,
        email=email,
        purpose="login",
        request_ip=request_ip(request),
        sender=request.app.state.code_sender,
    )
    return {"sent": True}


@router.post("/login/code/verify")
def login_with_code(
    body: LoginCodeIn, db: DbSession, config: CurrentConfig, response: Response
) -> dict[str, object]:
    """登录第二步:码换会话。会话 cookie 与密码登录完全同一条路径。"""
    email = str(body.email).strip().lower()
    code = body.code.strip()
    if not code:
        raise CloudError(400, "email_code_required")

    user = db.scalar(select(CloudUser).where(CloudUser.email == email))
    if user is None:
        # 未知邮箱根本收不到码;统一报"码无效",与"码错"不可区分。
        raise CloudError(400, "email_code_invalid")
    consume_code(db, email=email, purpose="login", code=code)

    return login_result(db, config, user, response)


@router.post("/login/sms/code")
def send_login_sms_code(body: PhoneIn, db: DbSession, request: Request) -> dict[str, object]:
    """短信登录第一步。号码未注册也回同一句:验证码验过后会自动建号。"""
    phone = _phone(body)
    issue_phone_code(
        db,
        phone=phone,
        purpose="login",
        request_ip=request_ip(request),
        sender=request.app.state.sms_sender,
    )
    return {"sent": True}


@router.post("/login/sms/verify")
def login_with_sms(
    body: PhoneCodeIn, db: DbSession, config: CurrentConfig, request: Request, response: Response
) -> dict[str, object]:
    """短信登录第二步:码换会话。号码首次登录时自动建一个手机号账号。"""
    phone = _phone(body)
    code = body.code.strip()
    if not code:
        raise CloudError(400, "phone_code_required")
    consume_phone_code(db, phone=phone, purpose="login", code=code)
    user = db.scalar(select(CloudUser).where(CloudUser.phone == phone))
    if user is None:
        user = CloudUser(email=None, phone=phone, phone_verified_at=now())
        give_default_identity(user)
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            # 两个请求同时验证同一号码:唯一索引先撞上,读回已建的那一个。
            db.rollback()
            user = db.scalar(select(CloudUser).where(CloudUser.phone == phone))
            if user is None:
                raise
        else:
            user = db.scalar(select(CloudUser).where(CloudUser.id == user.id))
    elif user.phone_verified_at is None:
        user.phone_verified_at = now()
        db.commit()
    return login_result(db, config, user, response)


@router.post("/me/password")
async def change_password(
    body: PasswordChangeIn, request: Request, user: CurrentUser, db: DbSession, config: CurrentConfig, hub: Hub
) -> dict[str, object]:
    """设置或修改 MosaelCloud 密码。

    邮箱码 / OAuth 登录的账号可以在这里第一次设密码;已有密码时必须先验旧密码。
    只改登录密码,不动当前会话——改完这台设备仍然是登录状态。
    短信账号同样可以设置,之后走 `POST /login/phone` 用手机号 + 密码登录。
    """
    if len(body.new_password) < config.password_min_length:
        raise CloudError(400, "password_too_short", min=config.password_min_length)
    if len(body.new_password) > config.password_max_length:
        raise CloudError(400, "password_too_long", max=config.password_max_length)
    ip = request_ip(request)
    key = user.email or user.phone or user.id
    login_limits.check(key, ip)
    if user.password_hash and (
        not body.current_password or not verify_password(body.current_password, user.password_hash)
    ):
        login_limits.failed(key, ip)
        raise CloudError(401, "current_password_invalid")
    login_limits.succeeded(key, ip)
    user.password_hash = hash_password(body.new_password)
    #: 改密必须让其他会话重新认证；设备令牌是长期凭据，一并吊销（当前浏览器会话保留）。
    raw = request.cookies.get(config.cookie_name, "")
    current_hash = token_digest(raw) if raw else ""
    revoked_devices = list(db.scalars(select(CloudDeviceToken.id).where(CloudDeviceToken.user_id == user.id)))
    db.query(CloudSession).filter(
        CloudSession.user_id == user.id,
        CloudSession.token_hash != current_hash,
    ).delete(synchronize_session=False)
    db.query(CloudDeviceToken).filter(CloudDeviceToken.user_id == user.id).delete(synchronize_session=False)
    db.commit()
    #: 删行不等于断线:已经握过手的控制 / 中转 Socket 还活着。和吊销单枚令牌同一条处理。
    for token_id in revoked_devices:
        await hub.close_token(token_id)
    return {"user": account_user(user)}


@router.post("/logout", status_code=204)
def logout(request: Request, db: DbSession, config: CurrentConfig):
    """只撤这一份会话,别的设备 / 浏览器照旧登录着。"""
    raw = request.cookies.get(config.cookie_name, "")
    if not raw:
        raise CloudError(401, "not_authenticated")
    session = db.get(CloudSession, token_digest(raw))
    if session is not None:
        db.delete(session)
        db.commit()
    response = Response(status_code=204)
    clear_session_cookie(response, config)
    return response


@router.get("/me")
def me(user: CurrentUser) -> dict[str, object]:
    return {"user": account_user(user)}


@router.delete("/me", status_code=204)
def delete_me(user: CurrentUser, request: Request, db: DbSession, config: CurrentConfig):
    from sqlalchemy import select

    from cloud.models import CloudMediaArtifact, CloudMediaUpload

    keys = list(db.scalars(select(CloudMediaArtifact.storage_key).where(CloudMediaArtifact.user_id == user.id))) + list(
        db.scalars(select(CloudMediaUpload.storage_key).where(CloudMediaUpload.user_id == user.id))
    )
    db.delete(user)
    db.commit()
    for key in keys:
        try:
            request.app.state.artifact_storage.delete(key)
        except Exception:  # noqa: BLE001
            pass
    response = Response(status_code=204)
    clear_session_cookie(response, config)
    return response
