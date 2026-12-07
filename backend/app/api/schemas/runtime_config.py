"""这台机器上的配置:本机运行时、网络出口、TTS,以及几种引擎/模型的安装状态。"""

from __future__ import annotations

from pydantic import Field
from app.api.schemas.plugins import PackageSourcePresetOut
from app.api.schemas.base import ApiModel
from app.ai.speech_speed import SpeedControl


class NetworkConfigOut(ApiModel):
    """出站代理设置。空 proxy_url = 直连。"""

    proxy_url: str = ""
    no_proxy: str = ""


class NetworkConfigUpdate(ApiModel):
    proxy_url: str | None = None
    no_proxy: str | None = None


class AiRuntimeConfigOut(ApiModel):
    max_retries: int = 3


class AiRuntimeConfigUpdate(ApiModel):
    # 供应商瞬断时的最大重试次数(不含首次);0 表示不重试。
    max_retries: int = Field(ge=0, le=10)


class FfmpegSettingsOut(ApiModel):
    """「管理 → 引擎 → FFmpeg」(ADR 0048):填的路径,和正在用的那个 ffmpeg 探出来的样子。"""

    #: 填的路径;空 = 用 PATH 上的 `ffmpeg`。
    path: str = ""
    #: 正在用的那一个在哪(填的路径、环境变量给的、或按 PATH 找到的那个文件;找不到时是程序名本身)。
    in_use: str
    #: 环境变量 MOSAEL_FFMPEG 给了:填的路径不生效。
    pinned_by_environment: bool = False
    found: bool
    version: str = ""
    libass: bool = False
    #: 带字幕 / 花字 / AI 标识的导出走哪条路:browser、libass;null = 两条都不通,这类导出会被拒。
    text_burn_in: str | None = None
    #: 让 Mosael 自己装一个带 libass 的完整版:「这台机器上装哪个构建、能不能装、装好了在哪」。
    install: "FfmpegInstallOut" = Field(default_factory=lambda: FfmpegInstallOut())


class FfmpegInstallOut(ApiModel):
    """这台机器上能不能让 Mosael 自己把完整版 FFmpeg 装上(清单里有没有对得上的构建)。"""

    available: bool = False
    #: 清单里的平台键(darwin-arm64、win32-x86_64……)。
    target: str = ""
    version: str = ""
    #: 要下几个包(Windows 一个装全,macOS / Linux 是 ffmpeg 和 ffprobe 两个)。
    archives: int = 0
    #: 不能装时的原因(`mediaToolErr_*`,前端按读的人的语言翻);能装时为空。
    reason: str = ""
    #: 原因里的补充(哪个平台)。
    detail: str = ""
    #: 已经装好了的那一份 ffmpeg 的路径(有就说明装过)。
    installed: str = ""


class FfmpegInstallRequest(ApiModel):
    """装是一次后台任务,任务要挂在一个工作区上(任务中心按工作区看)。"""

    workspace_id: str


class FfmpegSettingsUpdate(ApiModel):
    path: str = Field(default="", max_length=1000)


class TtsEngineOut(ApiModel):
    id: str
    label: str
    detail: str
    status: str
    #: 能不能克隆(配音库的嗓子走它)。Qwen3-TTS 是 False:它只念预置音色,不进「克隆引擎」下拉。
    clones_voices: bool = True
    downloaded_bytes: int = 0
    total_bytes: int = 0
    expected_bytes: int = 0
    #: 上面那个体积是**问下载源问出来的**,还是目录里写死的估算。
    #: 界面据此决定要不要说「约」—— 把一个猜出来的数字显示成实测值,用户会拿它当准数
    #: (然后发现进度条走到 93% 就完成了,或者反过来永远差最后几个百分点)。
    total_is_estimate: bool = True
    speed_bps: float = 0.0
    eta_seconds: float | None = None
    message: str = ""
    # Fish Speech only: the source checkout is separate from the weights, so surface it
    # on its own (weights can be "installed" while the source is still missing).
    needs_source: bool = False
    source_ready: bool = False
    source_dir: str = ""
    #: 这个引擎**真的**能用的下载源,按顺序给。界面据此渲染,而不是自己猜哪个引擎配哪些源
    #: —— 让界面猜的下场就是「ModelScope」最早的样子:列在那里、选得中、却什么都不改变。
    sources: list[str] = []
    #: 语速由谁来调:引擎自己(`native`),还是宿主合成之后变速(`stretch`)。界面据此标明后处理变速。
    speed_control: SpeedControl = "stretch"
    #: **权重在不在盘上,和跑不跑得起来是两件事。** status 说前者,这个说后者:有没有一个
    #: Python 解释器能 import 这个引擎。两者完全可以一真一假(权重是别的工具下的、或者
    #: 托管 venv 被删了),而把它们合成一句「已安装,声音克隆可用」正是这一页说谎的方式。
    runtime_ready: bool = False
    #: 探过了没有。**"还没测过"和"测过了、跑不起来"是两回事** —— 探测要起子进程 import
    #: torch,不能卡在请求里,所以列状态时可能还没有答案。把未知说成"未就绪"就是拿一个未知
    #: 冒充一个结论。
    runtime_checked: bool = True


class TtsEngineChoiceOut(ApiModel):
    """An engine the配音 UI can offer. Distinct from TtsEngineOut, which describes a downloadable
    LOCAL model — same word, different thing, and defining both as TtsEngineOut silently
    shadowed the older one and broke /tts/models' response validation."""

    id: str
    label: str
    needs_key: bool
    needs_voice_id: bool
    voices: list[str] = []
    #: 语速由谁来调,同上。语速对每个引擎都可调;`stretch` 的那几家是合成之后变速,界面会标出来。
    speed_control: SpeedControl = "native"
    note: str = ""
    #: 这台机器上现在就能跑吗。远程引擎恒真(能不能跑取决于档案,那是另一件事);
    #: 本地克隆按解释器探测结果给,好让界面在**挑引擎**时就说清楚。
    ready: bool = True
    #: 这个引擎能把配音库里的嗓子复刻上去、用它念(ADR 0037;目前是百炼 CosyVoice)。配音库据此摆「复刻到百炼」,
    #: 音色下拉据此多一组克隆音色。
    clones_voices: bool = False
    #: 这是不是这台机器默认那一对里的引擎(见 domain/voices/defaults)。**同一个答案只有一处来源**:
    #: 不另开「当前默认」的 GET,就标在候选列表上。
    is_default: bool = False
    #: 这一项是插件连接(不是内置引擎)。部署默认只收内置引擎 —— 插件连接属于某个人,
    #: 拿它当"这台机器的默认"对别人不成立(见 domain/voices/defaults 的模块说明)。
    plugin: bool = False


class TtsConfigOut(ApiModel):
    engine: str
    python_path: str = ""
    pip_index: str = ""  # 空 = 官方 PyPI
    fish_repo_dir: str = ""  # Fish Speech source checkout
    fish_model_dir: str = ""  # Fish Speech weights dir (contains codec.pth)
    worker_ready: bool = False  # an interpreter with the engine installed was found
    worker_python: str = ""  # the resolved interpreter path (for display)
    #: 探过了没有。**「还没测过」和「测过了、跑不起来」是两回事** —— 探测要起子进程
    #: import f5_tts(连带 torch,实测 7 秒),所以这个接口不等它。同 AsrModelOut.runtime_checked。
    worker_checked: bool = True


class TtsConfigUpdate(ApiModel):
    engine: str = Field(pattern="^(f5-tts|fish-speech)$")
    python_path: str = ""
    #: 没有 source(模型下载源)—— 同一个理由:本机识别(NSFW)、Mosael 起的本机 ComfyUI 下模型读的也是它,
    #: 它归「安装源」(`PUT /settings/install-source` 的 `model_source`)。
    #: 没有 pip_index:它不属于克隆 —— 转写和人声分离装依赖时读的也是它,所以它有自己的接口
    #: (`PUT /settings/install-source`)。留在这里的话,克隆表单不发它时默认成 "",每保存一次
    #: 克隆设置,镜像就被悄悄重置回官方 PyPI。
    fish_repo_dir: str = ""
    fish_model_dir: str = ""


class InstallSourceOut(ApiModel):
    """「管理 → 下载源」:装东西从哪个镜像拉。本机引擎(转写、克隆、分离)用 pip 那一行;声明了
    `package_sources` 的插件在没自己覆盖时跟随这两行(见 domain/plugins/package_sources)。"""

    #: 预设 key(pypi/tsinghua/aliyun/tencent)或自定义 index URL;空 = 官方 PyPI。
    pip_index: str = ""
    #: 预设 key(npmjs/npmmirror/tencent/huawei)或自定义地址;空 = 官方 npm。
    npm_registry: str = ""
    #: 两行下拉的预设 —— 名字由后端给,界面不写死镜像清单。
    pip_presets: list[PackageSourcePresetOut] = Field(default_factory=list)
    npm_presets: list[PackageSourcePresetOut] = Field(default_factory=list)
    #: 「让 Mosael 装」装 CUDA 版 PyTorch 的源:预设 key(nju)或自定义的 simple 索引根地址;空 = 官方(ADR 0041 §4)。
    pytorch_index: str = ""
    pytorch_presets: list[PackageSourcePresetOut] = Field(default_factory=list)
    #: 模型权重从哪儿下:`hf-mirror` / `hf` / `modelscope`。声音克隆、本机识别(NSFW)、Mosael 起的本机 ComfyUI 都读它;
    #: ModelScope 只有支持它的克隆引擎会走(见 ai/runtime/tts_models.effective_source),别的照旧从 HuggingFace 拉。
    model_source: str = "hf-mirror"
    #: 能选哪几个(名字由界面按 key 翻)。
    model_sources: list[str] = Field(default_factory=list)
    #: 下 GitHub 上钉死的压缩包时接在前面的镜像前缀(以 `/` 结尾);空 = 直连。
    github_mirror: str = ""
    #: 应用更新包的下载根地址(electron-updater generic provider);空 = 只用 GitHub Releases。
    update_feed_url: str = ""
    #: 插件市场的完整 registry.json 地址;空 = 用内置默认。
    plugin_registry_url: str = ""


class InstallSourceUpdate(ApiModel):
    #: 只改给了的那一行;空串 = 官方源。
    pip_index: str | None = Field(default=None, max_length=200)
    npm_registry: str | None = Field(default=None, max_length=200)
    pytorch_index: str | None = Field(default=None, max_length=200)
    #: 空串 = 直连。
    github_mirror: str | None = Field(default=None, max_length=500)
    model_source: str | None = Field(default=None, pattern="^(hf|hf-mirror|modelscope)$")
    #: 空串分别 = 只用 GitHub Releases / 内置插件市场索引。
    update_feed_url: str | None = Field(default=None, max_length=500)
    plugin_registry_url: str | None = Field(default=None, max_length=500)


class DenoiseEngineOut(ApiModel):
    """一个降噪引擎:它是什么、现在能不能用、要不要装。

    界面**不认识任何引擎**,所以要显示的话都由这里给:`description` 说适合什么、代价是什么,
    `setup_hint` 说没准备好时去哪儿准备,`removes_music` 让界面把"会去掉音乐"单独标出来。
    `strengths` 为空 = 这个引擎没有档位,界面不摆那个旋钮。

    `installable` 的引擎要下载一次,`status` 是 installed / missing / installing / failed /
    unsupported(这个平台没有发布文件);其余引擎的 `status` 只有 ready / unavailable。
    """

    engine: str
    label: str
    description: str
    setup_hint: str = ""
    ready: bool
    strengths: list[str]
    removes_music: bool
    installable: bool = False
    status: str
    message: str = ""
    size_bytes: int = 0
    #: 是不是这台机器在管理 → 引擎里设的**默认降噪引擎**。只有部署默认这一个布尔,不是"这次会用谁"
    #: —— 后者还要叠上每个人自己的选择(见 domain/denoise_defaults.resolve_denoise_engine)。
    is_default: bool = False


class DenoiseDefaultUpdate(ApiModel):
    """把哪一种降噪引擎设成这台机器的默认。存的是能力表里的提供方 id(`builtin:<引擎>`)。"""

    engine: str


class SeparationEngineOut(ApiModel):
    """一个人声/背景音分离引擎装没装。

    和转写模型那一页同一条区分:**文件在不在盘上**和**跑不跑得起来**是两件事。这里只有后者
    有意义 —— 权重是第一次分离时引擎自己拉的,所以 `status` 说的是"这个引擎 import 得进来吗"。

    `runtime_checked` 是第三种答案:**还没测过**。探一次要起子进程 import torch,而列状态是
    一次纯读的请求,所以它不等 —— 界面据此接着轮询,而不是把"未知"画成"没装"。
    """

    engine: str
    label: str
    #: 这一家是什么模型、适合什么(已按读的人的语言翻好)。
    detail: str
    #: 装下来大约多大(运行环境 + 权重,已翻好)。
    size: str
    status: str  # "installed" | "missing" | "installing" | "failed"
    runtime_ready: bool = False
    runtime_checked: bool = False
    #: 正在装的哪一步,或者失败的原因。空串 = 没什么要说的。
    message: str = ""


class AsrModelOut(ApiModel):
    id: str
    engine: str
    label: str
    detail: str
    status: str  # "installed" | "missing" | "downloading" | "failed"
    #: **模型文件在不在盘上,和跑不跑得起来是两件事。** status 说前者,这个说后者:有没有一个
    #: Python 解释器装了 funasr/whisperx。两者完全可以一真一假(模型缓存是别的工具下的),
    #: 而把它们合成一个「已安装」正是这一页此前说谎的原因。
    runtime_ready: bool = False
    #: 探过了没有。**"还没测过"和"测过了、跑不起来"是两回事** —— 探测要起子进程 import
    #: torch,不能卡在请求里,所以列状态时可能还没有答案。把未知说成"未就绪"就是拿一个未知
    #: 冒充一个结论。
    runtime_checked: bool = True
    downloaded_bytes: int = 0
    total_bytes: int = 0
    expected_bytes: int = 0
    #: 上面那个体积是问下载源问出来的,还是写死的估算(同 TtsEngineOut.total_is_estimate)。
    total_is_estimate: bool = True
    speed_bps: float = 0.0
    eta_seconds: float | None = None
    message: str = ""
    #: 是不是**这台机器**的默认转写模型(管理 → 引擎 → 转写模型里设的那一个)。
    #: 只有一个默认:列表里至多一行是 true。
    is_default: bool = False
