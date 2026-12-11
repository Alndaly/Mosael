"""MosaelCloud 的部署配置 —— 只从 `CLOUD_*` 环境变量读,测试可以直接构造。

`CloudConfig` 是**显式**的:生产入口 `cloud.main:app` 从环境变量建一份,测试建自己的那一份。
这样同一个进程里可以起好几个互不相干的 Cloud 实例(隔离测试用),不必去改全局单例。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

APP_ROOT = Path(__file__).resolve().parent

API_PREFIX = "/api/cloud/v1"

#: `CLOUD_SMTP_TLS` 只有这三种取值。`starttls` 是 587 提交通道,`ssl` 是 465,`none` 给本地 Mailpit。
SMTP_TLS_MODES = frozenset({"starttls", "ssl", "none"})

#: 第三方登录只支持这两家。名字同时出现在表、路径和配置里,不要在不同地方各写一份字符串。
OAUTH_PROVIDERS = ("github", "google")


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _host_and_port(value: str, default_port: int) -> tuple[str, int]:
    """`localhost:1025` 这种写法拆成 host + port;没有端口就用缺省值。

    只有"最后一个冒号后面全是数字"才当端口 —— `smtp.example.com` 不会被误拆。
    IPv6 字面量这一期不支持,写主机名或 IPv4。
    """
    host, separator, port = value.rpartition(":")
    if separator and port.isdigit():
        return host, int(port)
    return value, default_port


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})


def _loopback_aliases(origin: str) -> set[str]:
    """本地开发时 `localhost` 与 `127.0.0.1` 是同一台机器,但浏览器按 Origin 字符串比较。

    官网常用 `localhost:3100` 打开,而 Cloud 配置里可能只写了 `127.0.0.1:3100`;
    两边都放行,免得同源闸把本机开发误判成跨站。非回环 Origin 一个都不扩展。
    """
    split = urlsplit(origin)
    if split.scheme not in {"http", "https"} or split.hostname not in LOOPBACK_HOSTS:
        return set()
    port = split.port or (443 if split.scheme == "https" else 80)
    return {
        f"{split.scheme}://localhost:{port}",
        f"{split.scheme}://127.0.0.1:{port}",
    }


@dataclass(frozen=True)
class CloudConfig:
    #: 数据目录。默认库是它下面的 `cloud.db`。
    data_dir: Path
    #: 官网的公开地址(没有结尾斜杠)。同源校验和 OAuth 回调都以它为原点。
    public_url: str = "http://localhost:3000"
    #: 显式数据库地址;空 = 数据目录里的 SQLite。生产写 `postgresql+psycopg://…`。
    database_url: str = ""
    #: 会话 cookie。生产必须 Secure;本地 http 开发显式关掉。
    cookie_secure: bool = True
    cookie_name: str = "mosael_cloud_session"
    #: 会话 cookie 的作用路径。**必须是 `/`**:官网的控制台、社区页是在服务端渲染时读这份 cookie
    #: 判断"谁在看"的(见 website 的 loadViewer),限定成 `/api/cloud/v1` 的 cookie 根本到不了页面请求,
    #: 结果就是"浏览器里明明登录了,点开头像却跳登录页"。
    cookie_path: str = "/"
    #: 登录会话活多久。没有滑动续期:到期就要重新登录,撤销靠删行。
    session_ttl_days: int = 30
    #: 密码长度下限。上限只是挡住拿超长串做 DoS 的请求,不是强度策略。
    password_min_length: int = 8
    password_max_length: int = 128
    #: 可选 TOTP 双因素 secret 的落库加密钥(Fernet)。和上游 Key 的 `CLOUD_CHANNEL_KEY` 分开。
    mfa_key: str = ""
    mfa_ticket_ttl_seconds: int = 300
    mfa_max_attempts: int = 5
    #: 发信(SMTP)。**没配 `smtp_host` 时发码接口明确报错**,不假装发出。
    #: `CLOUD_SMTP_HOST` 可以写成 `host:port`(开发时就是 `localhost:1025`,即 Mailpit)。
    smtp_host: str = ""
    smtp_port: int = 587
    #: `starttls`(587)/ `ssl`(465)/ `none`(本地 Mailpit)。没显式配时:有用户名按 starttls,
    #: 没有用户名按 none —— 后者让 `CLOUD_SMTP_HOST=localhost:1025` 一个变量就能连 Mailpit。
    smtp_tls: str = "starttls"
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = "no-reply@mosael.com"
    #: 收件端看到的发件人名字。
    smtp_from_name: str = "Mosael 团队"
    #: 腾讯云短信(验证码登录)。SecretId/SecretKey 用 CAM 子账号,只授短信发送权限。
    #: **空 = 短信入口没启用**,接口明确 503,不假装发出。
    tencent_sms_secret_id: str = ""
    tencent_sms_secret_key: str = ""
    tencent_sms_sdk_app_id: str = ""
    tencent_sms_sign_name: str = ""
    tencent_sms_template_id: str = ""
    #: 腾讯云短信回执回调 URL 里的令牌。为空时回调接口关闭，不暴露一个任何人都能改状态的口子。
    tencent_sms_callback_token: str = ""
    #: 管理台群发用的**通知模板**(腾讯云审核通过,正文一个 `{1}` 参数)。和验证码模板分开:
    #: 把群发文案塞进验证码模板会被腾讯判成内容不匹配,也不该动登录链路。
    tencent_sms_region: str = "ap-guangzhou"
    #: 第三方登录的 OAuth 应用凭据。**空 = 这个入口没启用**,接口会明确报错而不是假装能用。
    #: client id / secret 只从环境变量读,代码里不出现任何真实值。
    github_client_id: str = ""
    github_client_secret: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    #: 一次 OAuth 登录的 state / nonce 活多久。10 分钟够用户看完第三方的授权页再回来。
    oauth_state_ttl_seconds: int = 600
    #: 把 state 绑到发起请求的浏览器的那枚短命 cookie 的名字。
    oauth_cookie_name: str = "mosael_cloud_oauth_state"
    #: 官方发布账号。**它是一个可以正常登录的账号**(不是"内容占位符"):种子命令按这三个值
    #: 建号 / 设密码,运营改环境变量就能改密码。handle / email 只在**建号时**使用;
    #: 已存在的官方账号不会被种子改 handle / email(见 `cloud.official`)。
    official_handle: str = "mosael"
    official_email: str = "official@mosael.example"
    #: 官方号的密码。**空 = 不改密码**:新账号因此没有密码(密码登录 401),不是启动错误。
    #: 非空时短于 `password_min_length` 直接让配置构造失败 —— 不静默接受一个弱密码。
    official_password: str = ""
    #: 是否在 Cloud 进程内启动异步任务 worker(单实例/小部署足够;多实例靠数据库租约)。
    worker_enabled: bool = False
    #: 单用户同时进行中的生成任务上限(0 = 不限制)。防止一个人把 ComfyUI 队列塞满。
    generation_max_active_per_user: int = 8
    #: 同一模型全局进行中的生成任务上限(0 = 不限制)。保护单条上游通道。
    generation_max_active_per_model: int = 64
    #: 已提交但长时间没有队列位置/状态变化的任务,多久判为卡住(秒)。
    generation_stalled_after_seconds: int = 6 * 60 * 60
    #: 上游通道 API Key 的落库加密钥(Fernet,`python -m cloud.cli channel-key` 生成)。**空 = 网关没配置**:
    #: 对话接口明确回 503 `gateway_not_configured`,加通道的命令拒绝执行 —— 不把 Key 明文落库。
    channel_key: str = ""
    #: 支付宝当面付(ADR 0088 第 3 步)。三项配齐才开这个渠道;密钥可以是 PEM 内容,也可以是 PEM 文件的路径。
    alipay_app_id: str = ""
    alipay_private_key: str = ""
    alipay_public_key: str = ""
    alipay_gateway: str = "https://openapi.alipay.com/gateway.do"
    #: `precreate` = 当面付扫码；`page` = 电脑网站支付（iframe 自动提交表单）。
    alipay_mode: str = "precreate"
    #: 微信支付 Native(APIv3)。七项配齐才开;公钥用「微信支付公钥」(带公钥 id),不用平台证书。
    wechatpay_mchid: str = ""
    wechatpay_appid: str = ""
    wechatpay_serial_no: str = ""
    wechatpay_private_key: str = ""
    wechatpay_apiv3_key: str = ""
    wechatpay_public_key: str = ""
    wechatpay_public_key_id: str = ""
    #: 设备互连的中转月度额度(字节,ADR 0115 拍板 3):免费账号够看图、聊天、批确认卡;有生效中的订阅用后者。
    relay_monthly_bytes_free: int = 2 * 1024**3
    relay_monthly_bytes_subscribed: int = 20 * 1024**3
    #: APNs(ADR 0115 §7)。前三项齐了才真的发推送;没配时手机照样能登记令牌,事件只记一行日志。
    #: 私钥是 Apple 开发者后台下发的 `.p8` 的内容(PEM),**只从环境变量读**。主题是 App 的 bundle id。
    apns_key_id: str = ""
    apns_team_id: str = ""
    apns_private_key: str = ""
    apns_topic: str = "dev.mosael.ios"
    #: 打洞直连的 STUN(ADR 0115 第 5 步):Cloud 在这个 UDP 口上告诉设备「你从外面看是哪个地址」。**0 = 关掉打洞**,
    #: 手机和电脑只走局域网和中转。部署(`from_env`)默认 3478;直接构造(测试)默认关,免得每个测试都去占这个口。
    stun_port: int = 0
    #: 告诉设备去哪儿问:默认是 `public_url` 的主机名加 `stun_port`;前面套了 CDN / 只代理 HTTP 时写明直达这台机器的地址。
    stun_address: str = ""
    #: 对象存储(Cloudflare R2)。五项齐了才启用直传;否则退回本地磁盘。
    #: **密钥只从环境变量读**,不写进仓库;桶私有,公开访问走自定义域名。
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = "mosael-cloud"
    r2_public_base_url: str = ""
    #: 从 `public_url` 推出来的同源校验名单(允许的 Origin)。
    #: 允许的 Origin。**默认就是 `public_url` 的那一个**;本地开发时官网(3100)和桌面后端(8000)
    #: 都要来调接口,而它们不是同一个 Origin —— 用 `CLOUD_ALLOWED_ORIGINS` 显式列出来。
    #: 生产不必设(官网和云同一个域名)。
    allowed_origins: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        public = self.public_url.rstrip("/")
        # `__Host-` 让浏览器强制 host-only + Path=/ + Secure：同站子域（media.…）不能再写一条
        # 同名 `Domain=…` 影子 cookie 来覆盖会话。本地 http 开发没有 Secure，保持原名。
        if self.cookie_secure:
            for name in ("cookie_name", "oauth_cookie_name"):
                value = getattr(self, name)
                if not value.startswith("__Host-"):
                    object.__setattr__(self, name, f"__Host-{value}")
        object.__setattr__(self, "public_url", public)
        # public_url 是主入口,永远在名单里;CLOUD_ALLOWED_ORIGINS 只追加第二入口。
        origins = set(self.allowed_origins)
        split = urlsplit(public)
        if split.scheme and split.netloc:
            origins.add(f"{split.scheme}://{split.netloc}")
        expanded = set(origins)
        for origin in origins:
            expanded.update(_loopback_aliases(origin))
        object.__setattr__(self, "allowed_origins", frozenset(expanded))
        if self.session_ttl_days <= 0:
            raise ValueError("session_ttl_days must be positive")
        if self.mfa_ticket_ttl_seconds <= 0:
            raise ValueError("mfa_ticket_ttl_seconds must be positive")
        if self.mfa_max_attempts <= 0:
            raise ValueError("mfa_max_attempts must be positive")
        if self.alipay_mode not in {"precreate", "page"}:
            raise ValueError("alipay_mode must be precreate or page")
        if self.smtp_tls not in SMTP_TLS_MODES:
            raise ValueError(f"smtp_tls must be one of {sorted(SMTP_TLS_MODES)}")
        if not 0 < self.smtp_port < 65536:
            raise ValueError("smtp_port must be between 1 and 65535")
        if self.oauth_state_ttl_seconds <= 0:
            raise ValueError("oauth_state_ttl_seconds must be positive")
        # 官方号是人类要登录的账号,它和人自己设的密码守同一条下限。**启动时失败**,不是等到
        # 第一次登录才说 —— 部署方会立刻看到配置有问题,而不是得到一个弱密码的运营账号。
        if self.official_password and len(self.official_password) < self.password_min_length:
            raise ValueError(
                f"CLOUD_OFFICIAL_PASSWORD must be at least {self.password_min_length} characters"
            )

    @property
    def stun_endpoint(self) -> str | None:
        """设备该去问的 STUN 地址(`host:port`);关掉打洞时是 None。"""
        if not self.stun_port:
            return None
        return self.stun_address or f"{urlsplit(self.public_url).hostname}:{self.stun_port}"

    @property
    def apns_enabled(self) -> bool:
        return bool(self.apns_key_id and self.apns_team_id and self.apns_private_key)

    @property
    def resolved_database_url(self) -> str:
        return self.database_url or f"sqlite:///{self.data_dir / 'cloud.db'}"

    @property
    def r2_configured(self) -> bool:
        return bool(
            self.r2_account_id.strip()
            and self.r2_access_key_id.strip()
            and self.r2_secret_access_key.strip()
            and self.r2_bucket.strip()
            and self.r2_public_base_url.strip()
        )

    @property
    def smtp_configured(self) -> bool:
        """有没有地方可以发信。**空 host = 没有**,调用方必须报错而不是吞掉。"""
        return bool(self.smtp_host.strip() and self.smtp_from.strip())

    @property
    def sms_delivery_callback_url(self) -> str | None:
        """腾讯云控制台要填的回调地址；令牌只从环境变量读。"""
        token = self.tencent_sms_callback_token.strip()
        if not token:
            return None
        from urllib.parse import quote

        return f"{self.public_url}{API_PREFIX}/sms/status?token={quote(token, safe='')}"

    @property
    def sms_configured(self) -> bool:
        """腾讯云短信五项凭据/签名/模板齐了才启用。"""
        return all(
            value.strip()
            for value in (
                self.tencent_sms_secret_id,
                self.tencent_sms_secret_key,
                self.tencent_sms_sdk_app_id,
                self.tencent_sms_sign_name,
                self.tencent_sms_template_id,
            )
        )

    def oauth_credentials(self, provider: str) -> tuple[str, str] | None:
        """某个 provider 的 `(client_id, client_secret)`;任缺一项就当作没配置。"""
        values = {
            "github": (self.github_client_id, self.github_client_secret),
            "google": (self.google_client_id, self.google_client_secret),
        }.get(provider)
        if values is None or not values[0].strip() or not values[1].strip():
            return None
        return values

    def oauth_configured(self, provider: str) -> bool:
        return self.oauth_credentials(provider) is not None

    def oauth_redirect_uri(self, provider: str) -> str:
        """回调地址**只由 `public_url` 推出**,不看请求的 Host / X-Forwarded-*。

        这样它天然与官网同源,也避免代理头被伪造时把授权码送去别处。
        """
        return f"{self.public_url}{API_PREFIX}/oauth/{provider}/callback"

    @property
    def development(self) -> bool:
        return not self.cookie_secure

    @classmethod
    def from_env(cls) -> "CloudConfig":
        data_dir = Path(os.environ.get("CLOUD_DATA_DIR", "./cloud-data")).expanduser().resolve()
        smtp_host, smtp_port = _host_and_port(
            os.environ.get("CLOUD_SMTP_HOST", "").strip(),
            int(os.environ.get("CLOUD_SMTP_PORT", "587")),
        )
        smtp_username = os.environ.get("CLOUD_SMTP_USERNAME", "").strip()
        smtp_tls = (
            os.environ.get("CLOUD_SMTP_TLS", "").strip().lower()
            or ("starttls" if smtp_username else "none")
        )
        return cls(
            data_dir=data_dir,
            public_url=os.environ.get("CLOUD_PUBLIC_URL", "http://localhost:3000").strip(),
            allowed_origins=frozenset(
                part.strip()
                for part in os.environ.get("CLOUD_ALLOWED_ORIGINS", "").split(",")
                if part.strip()
            ),
            database_url=os.environ.get("CLOUD_DATABASE_URL", "").strip(),
            r2_account_id=os.environ.get("CLOUD_R2_ACCOUNT_ID", "").strip(),
            r2_access_key_id=os.environ.get("CLOUD_R2_ACCESS_KEY_ID", "").strip(),
            r2_secret_access_key=os.environ.get("CLOUD_R2_SECRET_ACCESS_KEY", "").strip(),
            r2_bucket=os.environ.get("CLOUD_R2_BUCKET", "mosael-cloud").strip() or "mosael-cloud",
            r2_public_base_url=os.environ.get("CLOUD_R2_PUBLIC_BASE_URL", "").strip().rstrip("/"),
            cookie_secure=_flag("CLOUD_COOKIE_SECURE", True),
            cookie_name=os.environ.get("CLOUD_COOKIE_NAME", "mosael_cloud_session").strip() or "mosael_cloud_session",
            cookie_path=os.environ.get("CLOUD_COOKIE_PATH", "/").strip() or "/",
            session_ttl_days=int(os.environ.get("CLOUD_SESSION_TTL_DAYS", "30")),
            password_min_length=int(os.environ.get("CLOUD_PASSWORD_MIN_LENGTH", "8")),
            mfa_key=os.environ.get("CLOUD_MFA_KEY", "").strip(),
            mfa_ticket_ttl_seconds=int(os.environ.get("CLOUD_MFA_TICKET_TTL_SECONDS", "300")),
            mfa_max_attempts=int(os.environ.get("CLOUD_MFA_MAX_ATTEMPTS", "5")),
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            smtp_tls=smtp_tls,
            smtp_username=smtp_username,
            smtp_password=os.environ.get("CLOUD_SMTP_PASSWORD", ""),
            smtp_from=os.environ.get("CLOUD_SMTP_FROM", "no-reply@mosael.com").strip() or "no-reply@mosael.com",
            smtp_from_name=os.environ.get("CLOUD_SMTP_FROM_NAME", "Mosael 团队").strip() or "Mosael 团队",
            tencent_sms_secret_id=os.environ.get("CLOUD_TENCENT_SMS_SECRET_ID", "").strip(),
            tencent_sms_secret_key=os.environ.get("CLOUD_TENCENT_SMS_SECRET_KEY", "").strip(),
            tencent_sms_sdk_app_id=os.environ.get("CLOUD_TENCENT_SMS_SDK_APP_ID", "").strip(),
            tencent_sms_sign_name=os.environ.get("CLOUD_TENCENT_SMS_SIGN_NAME", "").strip(),
            tencent_sms_template_id=os.environ.get("CLOUD_TENCENT_SMS_TEMPLATE_ID", "").strip(),
            tencent_sms_callback_token=os.environ.get("CLOUD_TENCENT_SMS_CALLBACK_TOKEN", "").strip(),
            tencent_sms_region=os.environ.get("CLOUD_TENCENT_SMS_REGION", "ap-guangzhou").strip() or "ap-guangzhou",
            github_client_id=os.environ.get("CLOUD_GITHUB_CLIENT_ID", "").strip(),
            github_client_secret=os.environ.get("CLOUD_GITHUB_CLIENT_SECRET", "").strip(),
            google_client_id=os.environ.get("CLOUD_GOOGLE_CLIENT_ID", "").strip(),
            google_client_secret=os.environ.get("CLOUD_GOOGLE_CLIENT_SECRET", "").strip(),
            oauth_state_ttl_seconds=int(os.environ.get("CLOUD_OAUTH_STATE_TTL_SECONDS", "600")),
            # 密码**不 strip**:前后空格就是密码的一部分,原样交给 hash_password。
            official_handle=os.environ.get("CLOUD_OFFICIAL_HANDLE", "").strip() or "mosael",
            official_email=os.environ.get("CLOUD_OFFICIAL_EMAIL", "").strip() or "official@mosael.example",
            worker_enabled=os.environ.get("CLOUD_WORKER_ENABLED", "").strip().lower() in {"1", "true", "yes"},
            generation_max_active_per_user=max(0, int(os.environ.get("CLOUD_GENERATION_MAX_ACTIVE_PER_USER", "8"))),
            generation_max_active_per_model=max(0, int(os.environ.get("CLOUD_GENERATION_MAX_ACTIVE_PER_MODEL", "64"))),
            generation_stalled_after_seconds=max(0, int(os.environ.get("CLOUD_GENERATION_STALLED_SECONDS", str(6 * 60 * 60)))),
            channel_key=os.environ.get("CLOUD_CHANNEL_KEY", "").strip(),
            alipay_app_id=os.environ.get("CLOUD_ALIPAY_APP_ID", "").strip(),
            alipay_private_key=os.environ.get("CLOUD_ALIPAY_PRIVATE_KEY", "").strip(),
            alipay_public_key=os.environ.get("CLOUD_ALIPAY_PUBLIC_KEY", "").strip(),
            alipay_gateway=os.environ.get("CLOUD_ALIPAY_GATEWAY", "").strip() or "https://openapi.alipay.com/gateway.do",
            alipay_mode=os.environ.get("CLOUD_ALIPAY_MODE", "precreate").strip().lower(),
            wechatpay_mchid=os.environ.get("CLOUD_WECHATPAY_MCHID", "").strip(),
            wechatpay_appid=os.environ.get("CLOUD_WECHATPAY_APPID", "").strip(),
            wechatpay_serial_no=os.environ.get("CLOUD_WECHATPAY_SERIAL_NO", "").strip(),
            wechatpay_private_key=os.environ.get("CLOUD_WECHATPAY_PRIVATE_KEY", "").strip(),
            wechatpay_apiv3_key=os.environ.get("CLOUD_WECHATPAY_APIV3_KEY", "").strip(),
            wechatpay_public_key=os.environ.get("CLOUD_WECHATPAY_PUBLIC_KEY", "").strip(),
            wechatpay_public_key_id=os.environ.get("CLOUD_WECHATPAY_PUBLIC_KEY_ID", "").strip(),
            official_password=os.environ.get("CLOUD_OFFICIAL_PASSWORD", ""),
            relay_monthly_bytes_free=int(os.environ.get("CLOUD_RELAY_MONTHLY_BYTES_FREE", str(2 * 1024**3))),
            relay_monthly_bytes_subscribed=int(
                os.environ.get("CLOUD_RELAY_MONTHLY_BYTES_SUBSCRIBED", str(20 * 1024**3))
            ),
            apns_key_id=os.environ.get("CLOUD_APNS_KEY_ID", "").strip(),
            apns_team_id=os.environ.get("CLOUD_APNS_TEAM_ID", "").strip(),
            apns_private_key=os.environ.get("CLOUD_APNS_PRIVATE_KEY", "").strip(),
            apns_topic=os.environ.get("CLOUD_APNS_TOPIC", "dev.mosael.ios").strip(),
            stun_port=int(os.environ.get("CLOUD_STUN_PORT", "3478")),
            stun_address=os.environ.get("CLOUD_STUN_ADDRESS", "").strip(),
        )
