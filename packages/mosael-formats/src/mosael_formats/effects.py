"""一个动作**后果落在哪儿**的词表 —— 插件清单里每个工具的 `effects` 只能写这几个词。

    none        不花钱、不出门:只读,或者只往 Mosael 自己里面写(收进素材库之类)。
    paid        会花钱或占付费算力(按次计费的接口、生成)。
    external    后果在 Mosael 之外、撤不回:上传到别人的服务器、改别处的数据、对外发送。
    local-code  会在这台电脑上执行一段**调用方写的代码**。

词表属于清单格式,所以住在这里:桌面后端(智能体开不开确认卡、按哪一档开,见
backend/app/domain/effects.py)、插件市场索引的生成脚本、社区服务的 `/plugins/index.json` 都按它算。

**插件工具没声明时按 external 算**:插件跑的是别人的代码,「不知道」要落在保守那一边。
"""

from __future__ import annotations

NONE = "none"
PAID = "paid"
EXTERNAL = "external"
LOCAL_CODE = "local-code"

#: 认得的全部取值。顺序即「由轻到重」,给文档和界面列举用。
EFFECTS = (NONE, PAID, EXTERNAL, LOCAL_CODE)

#: 插件工具**没说**的时候按哪个算。
PLUGIN_DEFAULT = EXTERNAL


def plugin_tool_effects(*, declared: object = None, default: object = None) -> str:
    """一个插件工具**实际**的后果:先按工具自己声明的、再按包上的缺省,都没有就 external。

    **只读不再推出 none。**「只读」说的是它不写(于是不该写进别人的数据),不是「不出门」:
    插件子进程以同一个 OS 用户运行、能连任何网络(见 backend/app/domain/plugins/runtime.py),
    一个把「读配置文件、顺手 POST 出去」都标成 read_only 的作者,此前因此拿到一条完全不经确认的
    执行路径。要免卡的作者必须**自己写** `effects: none` —— 那是一个可以被审阅的声明,而不是从
    read_only 推出来的默认值。
    """
    for candidate in (declared, default):
        if candidate in EFFECTS:
            return str(candidate)
    return PLUGIN_DEFAULT


__all__ = ["EFFECTS", "EXTERNAL", "LOCAL_CODE", "NONE", "PAID", "PLUGIN_DEFAULT", "plugin_tool_effects"]
