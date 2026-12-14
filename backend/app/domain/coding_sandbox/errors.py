"""编码沙箱的错误:带文案 key(`codingSandboxErr_*`),按读的人的语言翻;模型读到的也是这一句。"""

from __future__ import annotations

from app.core.i18n import LocalizedError


class CodingSandboxError(LocalizedError, ValueError):
    """请求说不通:路径不对、副本太大、改动太多装不进一张卡……api 回 422,模型据这句话改了重来。"""


class SandboxMissing(CodingSandboxError, LookupError):
    """这段对话里没有这个副本(拼错了、已经关了,或者是别的对话的)。"""


class ContainerUnavailable(CodingSandboxError):
    """这台机器上没有能用的容器运行时(没装 Docker、守护进程没起来)—— 于是不跑,不退回到在本机直接跑。"""
