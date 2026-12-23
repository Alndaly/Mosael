"""成片的画面用什么编码器、什么参数,声音和封装按格式怎么写。画面从哪儿来不归这里管。"""

from __future__ import annotations

import functools
import logging

from app.core.child_process import run_logged
from app.core.config import settings
from app.core.text import blame_line
from app.media.render_plan import OutputSettings
from app.media.sound_mix import SAMPLE_RATE

logger = logging.getLogger(__name__)

#: 各格式的声音编码。mp4 / mov / m4a 是 AAC;webm 只认 Opus / Vorbis,用 Opus;wav 是无损 PCM(16 bit)。
_CONTAINER_AUDIO: dict[str, list[str]] = {
    "mp4": ["-c:a", "aac", "-b:a", "192k"],
    "mov": ["-c:a", "aac", "-b:a", "192k"],
    "webm": ["-c:a", "libopus", "-b:a", "160k"],
    "mp3": ["-c:a", "libmp3lame", "-b:a", "192k"],
    "wav": ["-c:a", "pcm_s16le"],
    "m4a": ["-c:a", "aac", "-b:a", "192k"],
}
#: 这几种是 MP4 一族:moov 挪到文件头(+faststart),边下边播、拖进度条不用先读到文件尾。
_FASTSTART_CONTAINERS = frozenset({"mp4", "mov", "m4a"})


def audio_bitrate_kbps(container: str) -> int:
    """声音那一路大约多少 kbps(估盘用):wav 是 48 kHz × 16 bit × 2 声道,其余按编码给的码率。"""
    return SAMPLE_RATE * 16 * 2 // 1000 if container == "wav" else 192


def container_tail(output: OutputSettings) -> list[str]:
    """输出末尾那几项:声音编码、元数据、MP4 一族的 +faststart。

    元数据(AI 生成内容的 AIGC 隐式标识)只用标准键,不开 use_metadata_tags:那样写出来的 mdta 键在 remux / 转码后
    会丢,见 domain.render.aigc_metadata。comment / description 在 webm(Matroska 标签)、mp3(ID3)、wav(INFO)
    里也各有对应,照写。"""
    return [
        *_CONTAINER_AUDIO[output.container],
        *[part for key, value in output.metadata for part in ("-metadata", f"{key}={value}")],
        *(["-movflags", "+faststart"] if output.container in _FASTSTART_CONTAINERS else []),
    ]


# 硬件 H.264 编码器,顺序即优先级。VideoToolbox 是 macOS 系统媒体引擎(Apple Silicon 与
# Intel Mac 都走);NVENC/QSV/AMF 分别对应 Windows 上的 N卡 / Intel 核显 / A卡。同机极少
# 同时具备多个,先探到谁用谁即可。
_HW_ENCODER_PRIORITY = ("h264_videotoolbox", "h264_nvenc", "h264_qsv", "h264_amf")


@functools.lru_cache(maxsize=1)
def _available_hw_encoder() -> str | None:
    """探测本机 ffmpeg 支持哪个硬件 H.264 编码器,进程内缓存一次。

    只看 `ffmpeg -encoders` 里“列出”的名字 —— 是否真能跑还取决于驱动/权限/是否有显卡,
    所以跑到一半才失败时渲染会改用软件 libx264 再来一遍。探测本身失败(ffmpeg
    缺失等)按“无硬件”处理。"""
    try:
        proc = run_logged(
            [settings.ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=20, what="硬件编码器探测", level=logging.DEBUG)
    except Exception:
        return None
    listed = proc.stdout or ""
    for name in _HW_ENCODER_PRIORITY:
        if name in listed:
            return name
    return None


def target_bitrate_kbps(output: OutputSettings) -> int:
    """由 分辨率×帧率×每像素比特(bpp) 推目标码率,bpp 受 CRF 调节。

    硬件编码器大多没有 x264 那种成熟的 CRF 恒定质量,得给码率。把用户设的 CRF 映射成 bpp:
    CRF 20 ≈ 0.10 bpp(1080p30 ≈ 6Mbps 的高画质),CRF 每 +6 码率减半、每 −6 翻倍,和 x264
    的 CRF 手感一致。最后夹在 [0.5, 120] Mbps 的合理区间内。"""
    width = max(int(output.width), 2)
    height = max(int(output.height), 2)
    fps = output.fps if output.fps > 0 else 30.0
    bpp = 0.10 * (2.0 ** ((20 - int(output.crf)) / 6.0))
    kbps = width * height * fps * bpp / 1000.0
    return int(max(500.0, min(kbps, 120_000.0)))


def _videotoolbox_quality(crf: int) -> int:
    """x264 的 CRF → VideoToolbox 恒定质量 `-q:v`(1–100,越大越好)。

    两个标定点是真 ffmpeg 对着 x264 veryfast 同档量 SSIM 定的:标准档 CRF 20 ↔ q 66、体积小档
    CRF 26 ↔ q 50。在 360p/720p/1080p 的分形、测试图、渐变颗粒、满屏噪声上(30fps)都不低于
    x264 同档 —— 最难的满屏噪声上 q 63 还差 0.03,所以取 66;代价是文件大三到五成。之间线性
    插值。q 和 CRF 不一样,不随帧率给码:10fps 的噪声片 x264 每帧给的码多出一倍多,硬件追不上,
    好在导出是序列帧率(24–60)。此前给的是按分辨率×帧率推出来的固定码率,硬件「高画质」只有
    0.978,比软件「体积小」的 0.981 还低,档位名不副实。"""
    return int(round(max(1.0, min(100.0, 66 - (crf - 20) * 8 / 3))))


def _hw_encode_args(encoder: str, output: OutputSettings) -> list[str]:
    """给定硬件编码器的完整 -c:v 参数(yuv420p,保证各家播放器都能放)。

    VideoToolbox 用恒定质量(见 _videotoolbox_quality);其余几家在本机量不到,仍是码率模式。"""
    if encoder == "h264_videotoolbox":
        # 非实时(-realtime 0)换更好画质;-allow_sw 1 在个别机器无硬件编码单元时回落苹果的
        # 软件实现而不是直接报错。-q:v 只有 Apple Silicon 认 —— Intel Mac 上起不来,由
        # _hw_encoder_works 的小样自检挡在开跑之前。
        return [
            "-c:v", encoder, "-q:v", str(_videotoolbox_quality(int(output.crf))),
            "-pix_fmt", "yuv420p", "-realtime", "0", "-allow_sw", "1",
        ]
    kbps = target_bitrate_kbps(output)
    common = [
        "-c:v",
        encoder,
        "-b:v",
        f"{kbps}k",
        "-maxrate",
        f"{int(kbps * 1.5)}k",
        "-bufsize",
        f"{kbps * 2}k",
        "-pix_fmt",
        "yuv420p",
    ]
    if encoder == "h264_nvenc":
        # p5 是质量/速度的平衡档,vbr 走上面的 b:v/maxrate,spatial_aq 改善平坦区域观感。
        return common + ["-preset", "p5", "-rc", "vbr", "-spatial-aq", "1"]
    if encoder == "h264_qsv":
        return common + ["-preset", "medium"]
    if encoder == "h264_amf":
        return common + ["-quality", "balanced", "-rc", "vbr_peak"]
    return common


#: CRF 低于这个(「高画质」档是 18)直接软件编码。硬件恒定质量追到 x264 medium CRF 18 的画质,
#: 实测 q 71 仍略低(复杂画面 SSIM 0.9936 对 0.9940)而文件还大三成;选了「高画质」的人要的
#: 是画质,不是快那一两倍。其余几家硬件编码器在本机量不到,同样不让它们接这一档。
_HW_MIN_CRF = 20
#: 比这短的片子直接软件编码:硬件编码器开一次会话的固定开销抵掉了它的速度,实测 10 秒
#: 1080p 的简单画面软件 0.8 秒、硬件 2.3 秒;复杂画面到 60 秒以上硬件才快出一倍。
_HW_MIN_DURATION = 30.0
#: 小样自检通过过的 (ffmpeg, 宽, 高, 编码参数)。只记成功:一次失败可能只是当时 GPU 忙。
_HW_SELF_TESTED: set[tuple] = set()


def _hw_encoder_works(encoder: str, output: OutputSettings) -> bool:
    """用这次导出的分辨率、帧率和编码参数先编 0.2 秒黑场,看硬件编码器到底起不起得来。

    `-encoders` 里列着不等于能用:没有显卡、驱动或权限不对、分辨率超出硬件上限、Intel Mac 不认
    VideoToolbox 的 -q:v,都要到开编那一刻才报错。先编一小段,挂了就一开始走软件。"""
    args = _hw_encode_args(encoder, output)
    key = (settings.ffmpeg, output.width, output.height, tuple(args))
    if key in _HW_SELF_TESTED:
        return True
    fps = output.fps if output.fps and output.fps > 0 else 30
    try:
        probe = run_logged(
            [settings.ffmpeg, "-v", "error", "-f", "lavfi",
             "-i", f"color=black:s={output.width}x{output.height}:r={fps:g}:d=0.2",
             *args, "-f", "null", "-"],
            capture_output=True, text=True, timeout=30, what="硬件编码小样自检", level=logging.DEBUG,
        )
    except Exception:
        logger.warning("render: hardware encoder %s self-test could not run", encoder, exc_info=True)
        return False
    if probe.returncode != 0:
        logger.warning("render: hardware encoder %s failed its self-test: %s", encoder, blame_line(probe.stderr))
        return False
    _HW_SELF_TESTED.add(key)
    return True


def choose_hardware_encoder(output: OutputSettings, seconds: float) -> str | None:
    """这条 `seconds` 秒长的片子用哪个硬件编码器;None = 软件编码。

    开关关着、没有硬件编码器、「高画质」档(_HW_MIN_CRF)、片子太短(_HW_MIN_DURATION)、
    小样自检没过,都走软件。"""
    if not settings.hw_encode or output.audio_only or output.container == "webm":
        return None  # webm 是 VP9(硬件编码器都是 H.264);只导出声音没有画面要编
    encoder = _available_hw_encoder()
    if encoder is None or output.crf < _HW_MIN_CRF or seconds < _HW_MIN_DURATION:
        return None
    return encoder if _hw_encoder_works(encoder, output) else None


def final_avc_quantizer(output: OutputSettings, hardware: str | None) -> int | None:
    """只有校验过画质的硬件和档位才允许 WebCodecs 直接编成片。QP 越小越清晰。

    硬件开关、短片、自检等条件已由 choose_hardware_encoder 决定。其余档位仍由 ffmpeg 控制质量。
    """
    if hardware != "h264_videotoolbox" or output.container not in ("mp4", "mov"):
        return None
    # 「体积小」在带颗粒的画面上用固定 QP 容易超出预期大小,仍交给原编码器。
    return 24 if output.crf == 20 else None


def video_encode_args(output: OutputSettings, hardware: str | None) -> list[str]:
    """画面的编码参数:`hardware` 是 choose_hardware_encoder 挑的那个。webm 装不了 H.264,走 VP9。"""
    if output.container == "webm":
        return _vp9_encode_args(output)
    if hardware:
        return _hw_encode_args(hardware, output)
    return [
        "-c:v", "libx264", "-preset", output.encode_preset, "-crf", str(output.crf), "-pix_fmt", "yuv420p",
        "-chroma_sample_location", "left",
    ]


def _vp9_encode_args(output: OutputSettings) -> list[str]:
    """webm 的画面:libvpx-vp9 恒定质量(-crf 配 -b:v 0)。x264 的 CRF 按 ×1.5 对到 VP9 的 0–63 刻度 —— 「高画质 /
    标准 / 体积小」的 18 / 20 / 26 成了 27 / 30 / 39,落在 libvpx 文档给 1080p 推荐的 15–35 前后。
    -deadline good + -cpu-used 5 + 行级多线程是速度和画质的折中:VP9 软件编码本来就比 x264 veryfast 慢得多。"""
    return [
        "-c:v", "libvpx-vp9", "-crf", str(min(63, round(int(output.crf) * 1.5))), "-b:v", "0",
        "-deadline", "good", "-cpu-used", "5", "-row-mt", "1", "-pix_fmt", "yuv420p",
    ]
