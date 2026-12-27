from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

ENV_PREFIX = "MOSAEL_"


def _prepare_data_dir() -> Path:
    """Resolve the Mosael data directory from the current namespace only."""
    configured = os.environ.get(f"{ENV_PREFIX}DATA_DIR")
    return Path(configured).expanduser().resolve() if configured else Path.home() / ".mosael"


DEFAULT_DATA_DIR = _prepare_data_dir()


#: 官方 MosaelCloud 的 API 根地址(`cloud_url` 的默认值)。带 `/api/cloud/v1` 后缀:转发按 `base + "/me"` 这样拼。
OFFICIAL_CLOUD_URL = "https://mosael.com/api/cloud/v1"

# 旧部署默认值可以回落，项目中点名这些引擎的选择必须由用户重新指定。
RETIRED_CLONE_ENGINES = frozenset({"fish-speech"})


def effective_clone_default(engine: str) -> str:
    """只在读取部署默认值时替代已下架的 Fish。显式模型和已清空的默认值保持原意。"""
    return "f5-tts" if engine in RETIRED_CLONE_ENGINES else engine


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, env_file=".env", extra="ignore")

    data_dir: Path = DEFAULT_DATA_DIR
    backend_host: str = "127.0.0.1"

    # 「允不允许自助注册」曾经在这里。它搬进库了(见 db.models.DeploymentConfig):改它是
    # 部署管理员在界面上就该能做的决定,而环境变量意味着要能碰到部署机、要重启进程。
    # `MOSAEL_OPEN_REGISTRATION` 仍然被读一次 —— 只在首次迁移时播种(core/db)。

    backend_port: int = 8800
    # 后端日志级别(MOSAEL_LOG_LEVEL=DEBUG 看更细的追溯,=WARNING 只看告警/错误)。
    # 不配的话 app.* 日志会冒泡到没挂 handler 的 root 被丢弃——见 core/logging.py。
    log_level: str = "INFO"
    #: 访问日志的详略。默认 "quiet":压掉 sidecar 每秒一次的轮询(`/worker/…` 且成功的那些),
    #: 它们会把真正要看的日志冲走。=all 恢复全量,排查 sidecar 本身时用。
    log_access: str = "quiet"
    scheduler_enabled: bool = True
    # 由桌面端(Electron)拉起时置 1。用来门控「按本机绝对路径导入素材」这类
    # 只在「后端与用户文件在同一台机器上」才成立的能力 —— 团队服务器部署不会有这个标记,
    # 于是客户端也就无法让服务器去读它自己的文件系统。
    local_desktop: bool = False
    # 应用版本。**唯一真相在根 package.json**,由 Electron 壳在拉起后端时传进来
    # (electron/main.cjs)。后端自己维护第二个版本号必然漂移——智能体的能力面板此前
    # 就一直显示 pyproject 里那个从未跟着发版更新过的 0.1.0。
    # 纯 `uvicorn` 起的开发后端拿不到,那时 app_version() 会回落去读仓库里的 package.json。
    app_version: str = ""
    feishu_autostart: bool = True
    # 第三方登录(留空 = 对应按钮不出现)。Google 用「Web 应用」型客户端并把
    # http://127.0.0.1:8800/api/auth/oauth/google/callback 登记为重定向 URI;
    # Apple 要求 HTTPS 回调,适用于有公网域名的团队部署,client_secret 填按
    # Apple 规范签好的 JWT。
    google_client_id: str = ""
    google_client_secret: str = ""
    apple_client_id: str = ""
    apple_client_secret: str = ""
    oauth_redirect_base: str = ""  # 团队部署时覆盖回调基址(默认 http://<host>:<port>)

    # 逗号分隔的 job kind 列表,把这些 kind 的执行模式翻成 external:任务只入队,
    # 由外部 worker 经 /api/jobs/worker/* 认领执行(如 MOSAEL_EXTERNAL_JOB_KINDS=render
    # 让渲染由团队服务器旁的独立 worker 机器承担)。默认全部 in_process。
    external_job_kinds: str = ""

    #: MosaelCloud 的 API 根地址。**默认就是官方的那一个**(ADR 0088 §0):安装版不注入任何环境变量,此前默认空串,
    #: 于是每一个安装版都显示「没接 MosaelCloud」。`MOSAEL_CLOUD_URL` 照旧能覆盖(开发指向本机的 Cloud、团队指向自己部署的);
    #: **显式设成空 = 这个部署不接 Cloud**(离线 / 内网)。它和本地账号是两套,见 docs/CLOUD_ACCOUNTS.md。
    cloud_url: str = OFFICIAL_CLOUD_URL

    #: 远程访问的局域网直连口(ADR 0115 §4)。只在有人打开「允许我的其他设备连接」时监听,只接受 Noise 握手、不出明文 HTTP。
    #: 被占用就退到系统分配的端口 —— 手机靠 Bonjour 和 Cloud 登记的地址找它,不靠这个数字。
    remote_lan_port: int = 47615
    #: 打洞直连的 UDP 口(ADR 0115 第 5 步):STUN、打洞包、QUIC 共用。同样被占就退到系统分配的 —— 手机拿到的是 STUN 问出来的公网地址。
    remote_punch_port: int = 47615

    #: 额外允许的浏览器来源(逗号分隔),给**部署到服务器**用。
    #:
    #: 默认那份白名单是照桌面端写死的:Electron 的 `file://`(Origin: null)和两个 dev 端口。
    #: 前端本来就能指向任意后端(设置里的「服务端地址」),但浏览器会先按 CORS 拦下来 ——
    #: 于是"能不能给几个人共用一台服务器"这件事,卡在一行写死的名单上。
    #:
    #: **仍然不接受 `*`**,理由见 main.py 那段:/api/auth 按性质开放,通配符下任何页面都能在
    #: 这个后端上给自己开个号并读回 token。要哪个域名就写哪个域名。
    cors_origins: str = ""
    #: 允许的 Host 头(逗号分隔,MOSAEL_ALLOWED_HOSTS)。桌面版不配也只认本机的名字;服务端部署配了才检查。见 allowed_hosts。
    allowed_hosts: str = ""

    # 远程部署的入口保护。None = 自动（桌面/回环关闭，监听外网地址时开启）；显式 0/1 可覆盖。
    # 这是单进程应用，所以进程内窗口与真实执行模型一致；若未来横向扩展，见 PROCESS_STATE。
    rate_limit_enabled: bool | None = None
    rate_limit_auth_per_minute: int = 10
    rate_limit_oauth_per_minute: int = 30
    rate_limit_billable_per_minute: int = 60
    # 只有这里列出的反向代理地址才允许用 X-Forwarded-For 作为客户端身份，避免伪造头绕过限流。
    rate_limit_trusted_proxies: str = ""

    #: 浏览器会话最后一次动作之后空着多少分钟就自动关掉(MOSAEL_BROWSER_SESSION_IDLE_MINUTES,≤0 不关)。
    #: 智能体用完多半不发「关闭」;具名 / 池档案会话一时刻只归一个 owner,没人关的那个会一直占着那份登录。
    browser_session_idle_minutes: int = 15

    #: 起 ffmpeg / ffprobe 一律读这两项(tests/test_ffmpeg_comes_from_settings 钉着)。缺省是 PATH 上的程序名。
    #: 它们是**这个进程正在用的那一份**:「管理 → 引擎 → FFmpeg」里填的路径(存库,ADR 0048)由 domain/media_tools
    #: 在启动时、保存后写进来;环境变量 MOSAEL_FFMPEG / MOSAEL_FFPROBE 给了的那项以环境变量为准,填的那格不动它
    #: (见下面的 FFMPEG_FIELDS_FROM_ENVIRONMENT)。
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    #: 媒体脚本沙箱镜像(必须带 python、ffmpeg、ffprobe);留空使用内置自动构建镜像。
    media_script_image: str = ""

    # Preview proxies: on video import, transcode a 720p H.264 short-GOP proxy the
    # WebCodecs compositor decodes instead of the original (export still uses the
    # original). Disable (MOSAEL_GENERATE_PROXIES=0) in tests to avoid spawning ffmpeg.
    generate_proxies: bool = True

    # 硬件加速导出:探测并优先使用 GPU/媒体引擎编码器(macOS VideoToolbox /
    # Windows NVENC·QSV·AMF),比 libx264 软件编码快数倍且几乎不占 CPU;都不可用时
    # 回落 libx264+CRF。测试里关掉(MOSAEL_HW_ENCODE=0)以保证软件编码的确定性,
    # 并避开 CI/VM 里硬件编码器缺失导致的失败。
    hw_encode: bool = True

    #: 构建好的前端在哪儿(画成片的那张页在里面,见 media/film/page)。空 = 仓库里的构建产物。
    frontend_dist: str = ""

    # ASR (逐字稿转写). The heavy funasr/whisperx stack runs in a separate
    # interpreter so this backend stays light; empty asr_python autodetects
    # (env → this interpreter).
    asr_python: str = ""
    #: 只在把旧的共用 venv 归给某个引擎时参考(asr_models 的一次性搬迁)。转写**用哪一家**不看它 ——
    #: 那是「设置 → 能力提供方 → 转写」里每个人自己定的(ADR 0032)。
    asr_provider: str = "auto"  # "auto" | "funasr" | "whisperx"
    asr_whisper_model: str = "small"

    # TTS / voice cloning. F5-TTS and Qwen3-TTS Base run in separate interpreters
    # (empty tts_python autodetects: env → this one).
    tts_python: str = ""
    tts_engine: Annotated[str, AfterValidator(effective_clone_default)] = "f5-tts"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "mosael.db"

    @property
    def database_url(self) -> URL:
        #: 给 URL 对象,不手拼 `sqlite:///{路径}`:SQLAlchemy 2.1 起解析 URL 字符串时会把库名里的 `%xx`
        #: 反转义 —— 数据目录名里带 `%41` 的话,打开的就是另一个目录下的库(多半根本不存在)。
        return URL.create("sqlite", database=str(self.db_path))

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def plugins_dir(self) -> Path:
        return self.data_dir / "plugins"


settings = Settings()

#: 启动时环境变量(或 .env)给定了 ffmpeg / ffprobe 里的哪几项。这一刻就要记下:之后 `settings.ffmpeg` 会被
#: 设置页那一格改写(domain/media_tools),到时候分不出是谁给的了。
FFMPEG_FIELDS_FROM_ENVIRONMENT = frozenset(settings.model_fields_set & {"ffmpeg", "ffprobe"})


def app_version() -> str:
    """当前应用版本。

    壳传进来的优先(那是发版时打进包里的那个数);纯 `uvicorn` 起的开发后端拿不到,
    回落去读仓库根的 package.json —— 开发时看到 "0.7.0-dev" 比看到一个假的定值有用。
    两个都没有就说 "dev",**不编一个版本号出来**。
    """
    if settings.app_version:
        return settings.app_version
    for parent in Path(__file__).resolve().parents:
        manifest = parent / "package.json"
        if manifest.is_file():
            try:
                import json

                version = json.loads(manifest.read_text(encoding="utf-8")).get("version")
            except (OSError, ValueError):
                break
            if version:
                return f"{version}-dev"
            break
    return "dev"


#: 凭据周期。放在这里(配置这个叶子模块)而不是 core/security:启动迁移要按它回填老行,
#: 而 security 会用到 db.models —— 让 db 去 import security 就成了 db ⇄ security ⇄ models
#: 的环(分层棘轮会红)。策略只有一份,两边都从这里取。
#:
#: 登录:桌面应用没人主动登出,靠**活跃续期**保持有效,这个数字实际约束的是"多久不用就要重登"。
LOGIN_SESSION_TTL = timedelta(days=30)
#: 服务令牌:一次有界操作的凭据(设备码登录几分钟、OAuth 刷新一瞬间)。半小时足够宽,又把"忘了撤销"
#: 的代价从永久压到半小时。对话回合的令牌被用着时按这个周期滑动续期(回合要等出图出视频,长度不设上限),
#: 见 core/security.renew_if_stale。
SERVICE_SESSION_TTL = timedelta(minutes=30)
#: 外部应用(ADR 0125):周期是「这个应用还在用」—— 被用着就往后续,九十天没人用自己过期。吊销是另一回事,随时可做。
APP_SESSION_TTL = timedelta(days=90)


def allowed_hosts() -> list[str]:
    """Host 头白名单:部署者配了就用配的;桌面版(和用户在同一台机器上)只认本机的名字 —— 挡 DNS rebinding
    (把自己的域名解析到 127.0.0.1 的网页发来的请求,Host 是它自己的域名)。服务端没配就不检查:那里用什么域名、
    IP 访问只有部署者知道,猜错就是整台服务器打不开。"""
    configured = [one.strip() for one in settings.allowed_hosts.split(",") if one.strip()]
    if configured:
        return configured
    return ["127.0.0.1", "localhost"] if settings.local_desktop else []

