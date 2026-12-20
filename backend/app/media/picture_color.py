"""画面写出去时用哪种颜色编码。整个产品只有两种去处,各有一条约定;规定在这里,别处只引用。

RGB 变成视频里的 YUV 有几套系数,解码的一方得知道用的是哪套。不说,ffmpeg 就按素材协商:成片以图片开头时用了
BT.601 的系数又没写标记,播放器按 BT.709 去解,整条片子偏色(橙 226,86,42 成了 238,98,39)。反过来,JPEG
没有地方写标记、约定就是 BT.601 全范围,把 BT.709 的视频帧原样存进去,取出来的帧也是偏的。

素材自己写了标记就认它的。没写的(很多生成出来的视频都没写)一律当 BT.709:高清视频的通行约定,预览里 Chromium
播常见尺寸时也这么猜。**只声明,不换算** —— 让 ffmpeg 去「换算」一段来历不明的画面,它会把每个像素重算一遍,
颗粒被抹平一层,颜色却一点没变。所以取这种素材时先接 UNMARKED,再接去处的那一段。

只管系数和范围,不动原色与传递曲线。
"""

from __future__ import annotations

from pathlib import Path

from app.media.probe import names_its_color

#: 缩放和换颜色一律用精确取整。除了更准,它还绕开 ffmpeg 一条会崩的快路:换系数时中间要过一道 RGB24,而「RGB24 转
#: YUV420」的 ARM 汇编两行一组地读,**高度是奇数时多读一整行**,缓冲区恰好停在页边界就段错误(9.1 上实测)。
#: JPEG 叠在视频上打缩放关键帧,逐帧的高度必然扫过奇数 —— 同一条时间线导出时好时坏。
#:
#: `full_chroma_int` 不能省:只写 `accurate_rnd` 时,从 YUV 换回 RGB 的那条路一律往小了取,每种颜色暗 2–3 级。打了
#: 关键帧的元素在 RGB 里合成、抽帧和预览图也存 RGB,都会暗一截 —— `#f4f6fa` 的底色在预览图里成了 `#f2f4f7`。
SCALER_FLAGS = "bicubic+accurate_rnd+full_chroma_int"

#: 接在一段没写标记的素材后面:声明它是 BT.709。
UNMARKED = "setparams=colorspace=bt709"

#: 去处一:视频(成片、参考视频)。BT.709、有限范围。`scale` 不给尺寸就只换颜色,已经是这一套时原样放行。
FILM = f"scale=out_color_matrix=bt709:out_range=tv:flags={SCALER_FLAGS},format=yuv420p"

#: 纯色的画布。先按 RGB 画再换:直接用 YUV 画的话,它先按 BT.601 取一次整、再换到 BT.709 取一次,底色就差几个数。
CANVAS = f"format=gbrp,{FILM}"

#: 去处二:JPEG 图片。BT.601、全范围 —— JFIF 规定的那一套。
_JPEG = f"scale=out_color_matrix=bt601:out_range=pc:flags={SCALER_FLAGS},format=yuvj420p"


def picture_file_color(target: Path) -> str:
    """把一帧存成 `target` 时接在滤镜链末尾的那一段:JPEG 按 JFIF 的约定,PNG 这类直接存 RGB。"""
    return _JPEG if target.suffix.lower() in {".jpg", ".jpeg"} else "format=rgb24"


def frame_filter(source: Path, target: Path, *steps: str) -> str:
    """从 `source` 抽帧存成 `target` 的整条 -vf:认清素材的颜色 → 中间的步骤(缩放、抽帧……)→ 按图片格式写出去。"""
    unmarked = [] if names_its_color(source) else [UNMARKED]
    return ",".join([*unmarked, *steps, picture_file_color(target)])
