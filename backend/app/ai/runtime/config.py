"""Runtime config for voice cloning (TTS). DB singleton (TtsConfig id='default')
overrides the MOSAEL_TTS_* env fallback so engine / interpreter / download source
are editable from Settings. Cached; call refresh()
after a write."""
from __future__ import annotations

from collections.abc import Callable

import threading
from dataclasses import dataclass
import logging
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)

_WINDOWS = __import__("sys").platform == "win32"

SINGLETON_ID = "default"

#: pip 索引预设。装引擎依赖要拉 2.5–3.5GB,国内直连 PyPI 常常慢到不可用,所以给常见镜像。
#: 空 = 官方 PyPI;不在表里的值当作用户自填的 index URL 直接用。
PIP_INDEXES = {
    "pypi": "",
    "tsinghua": "https://pypi.tuna.tsinghua.edu.cn/simple",
    "aliyun": "https://mirrors.aliyun.com/pypi/simple/",
    "tencent": "https://mirrors.cloud.tencent.com/pypi/simple",
}

#: npm 源预设。和 pip 那张表同一个用法:空 = 官方 registry.npmjs.org,不在表里的值当作自填的地址。
#: 本机引擎不用 npm;声明了 `package_sources: ["npm"]` 的插件(Remotion)装依赖时用它(见 domain/plugins/package_sources)。
NPM_REGISTRIES = {
    "npmjs": "",
    "npmmirror": "https://registry.npmmirror.com",
    "tencent": "https://mirrors.cloud.tencent.com/npm/",
    "huawei": "https://repo.huaweicloud.com/repository/npm/",
}

#: PyTorch 源预设(「让 Mosael 装」装 CUDA 版 PyTorch 用,ADR 0041 §4):值是 PEP 503 simple 索引的**根**,下面按
#: `cu130` 这类分频道,`--index-url <根>/cu130`。空 = 官方。2026-10-06 实测,只收真能这样用的:
#:
#: - 南京大学:download.pytorch.org/whl 的镜像,simple 索引带 sha256,torch / torchvision / torchaudio 和它们的依赖都在,
#:   cu126 / cu130 都解析得通(pip 对着 Windows cp313 做过一遍 dry-run);教育网的 mirrors.cernet.edu.cn 也是跳到它;
#: - 不收的:阿里云的 pytorch-wheels 是 find-links 那种平铺目录,而且没同步到 torch 2.14.1;上海交大的是 simple 索引,但从这里
#:   连它每次都要 30 秒才连上;清华、中科大、腾讯、华为、北外、浙大、南科大、北大这几家没有这个镜像(404 / 403 / 门户页)。
#:
#: Apple 芯片 Mac 的 PyTorch 是 PyPI 上的那个,走 pip 源,不看这一项。
PYTORCH_INDEXES = {
    "pytorch": "https://download.pytorch.org/whl",
    "nju": "https://mirror.nju.edu.cn/pytorch/whl",
}
#: 空的「PyTorch 源」就是官方那一个。
OFFICIAL_PYTORCH = "pytorch"

# Model-download source → the HF endpoint the worker/download subprocess should use.
# 只有 HuggingFace 系的源在这里 —— 它们的区别就是一个 base URL。
# ModelScope 不在:它不是 HF 兼容端点,走的是另一个客户端(见 ai/runtime/tts_worker),
# 所以它是"哪条路"的选择,不是"哪个 URL"的选择。曾经把它塞进这张表、指向 huggingface.co,
# 于是那个选项列在那里、选得中、却什么都不改变。
HF_ENDPOINTS = {
    "hf": "https://huggingface.co",
    "hf-mirror": "https://hf-mirror.com",
}

# 各引擎使用独立的解释器和依赖，安装或卸载不会修改其他引擎。
MANAGED_TTS_ROOT = settings.data_dir / "tts"

#: F5 走 ModelScope 时权重落在这里(HF 那条路由 f5_tts 自己落进 HF 缓存)。
#: 分开放是因为两条路的目录布局本来就不一样,硬凑成一个会让"装没装"更难判。
MANAGED_F5_MODEL = settings.data_dir / "tts" / "f5-tts-weights"

def managed_venv_dir(engine_id: str) -> Path:
    """这个引擎自己的托管 venv 目录。名字里带引擎 id,出问题时一眼看得出该删哪个。"""
    safe = engine_id.replace("/", "-").replace("..", "-")
    return MANAGED_TTS_ROOT / f"venv-{safe}"


def managed_venv_python(engine_id: str) -> Path:
    """这个引擎的托管解释器路径(不保证存在)。"""
    return _venv_python(managed_venv_dir(engine_id))


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts" if _WINDOWS else "bin") / ("python.exe" if _WINDOWS else "python")


@dataclass(frozen=True)
class TtsRuntimeConfig:
    engine: str
    python_path: str
    source: str
    #: 装引擎依赖时用的 pip 索引(预设 key 或自定义 URL)。带默认值放最后:它是可选设置,
    #: 不该逼所有构造点都改签名。
    pip_index: str = ""
    #: 插件装 npm 依赖时用的源(预设 key 或自定义 URL);空 = 官方。
    npm_registry: str = ""
    #: 「让 Mosael 装」装 CUDA 版 PyTorch 用的源(PYTORCH_INDEXES 的 key 或自定义的 simple 索引根地址);空 = 官方。
    pytorch_index: str = ""
    #: 下 GitHub 上钉死的压缩包时接在地址前面的镜像前缀(`https://…/`);空 = 直连。
    github_mirror: str = ""

    @property
    def pytorch_index_url(self) -> str:
        """PyTorch 源的根地址(下面按 `cu130` 分频道)。空、认不出 → 官方那一个:这一项和 pip 源不同,总得给一个地址。"""
        key = (self.pytorch_index or "").strip()
        if key in PYTORCH_INDEXES:
            return PYTORCH_INDEXES[key]
        if key.startswith(("http://", "https://")):
            return key.rstrip("/")
        return PYTORCH_INDEXES[OFFICIAL_PYTORCH]

    @property
    def pip_index_url(self) -> str:
        """要传给 pip 的 --index-url。空串表示用官方 PyPI(即不传这个参数)。"""
        key = (self.pip_index or "").strip()
        if not key:
            return ""
        if key in PIP_INDEXES:
            return PIP_INDEXES[key]
        # 不是预设 key → 当成用户自填的 index URL。只接受 http(s),避免把任意字符串塞进 argv。
        return key if key.startswith(("http://", "https://")) else ""

    @property
    def hf_endpoint(self) -> str:
        # ModelScope 不走这条 —— 它有自己的客户端;这里给它一个能用的 HF 兜底,
        # 免得同一次下载里别的 HF 调用(比如源码检出之外的小文件)没有端点可用。
        return HF_ENDPOINTS.get(self.source, "https://huggingface.co")


_lock = threading.Lock()
_cached: TtsRuntimeConfig | None = None


#: 从哪儿读用户存的配置。**默认只读环境变量** —— 这一层是基础设施,不认识数据库。
#: 组合层(app/main.py 的启动装配)把"读那张表"的函数装上;没装的时候(比如单跑一个 worker
#: 子进程)照样能工作,只是拿到的是环境变量那份默认值。
#:
#: 这条注入是 `ai` 不再依赖 `domain` 的最后一块:此前这个模块住在 domain 里、被运行时引用
#: 15 次,于是"在这台机器上跑模型"这件纯基础设施的事,被一张数据库表拴住了。
_source: "Callable[[], TtsRuntimeConfig] | None" = None


def use_source(loader: "Callable[[], TtsRuntimeConfig]") -> None:
    """装上配置来源。装完立刻失效缓存 —— 否则装之前读过的那份默认值会一直留着。"""
    global _source
    _source = loader
    refresh()


def _from_env() -> TtsRuntimeConfig:
    """没有配置来源时的那一份:全部取自环境变量。"""
    return TtsRuntimeConfig(
        engine=settings.tts_engine,
        python_path=settings.tts_python,
        source="hf-mirror",
        pip_index="",
    )


def _load() -> TtsRuntimeConfig:
    return (_source or _from_env)()


def get() -> TtsRuntimeConfig:
    global _cached
    with _lock:
        if _cached is None:
            _cached = _load()
        return _cached


def refresh() -> None:
    global _cached
    with _lock:
        _cached = None
