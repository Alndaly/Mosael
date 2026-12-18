"""智能体技能的出入参(ADR 0040)。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.api.schemas.media import AssetOut


class AgentSkillOut(ApiModel):
    """列表里的一行。`ref` 是模型看到的名字(插件的带 `插件 id:`),界面也拿它当标识。"""

    ref: str
    name: str
    #: 显示名(`metadata.mosael-title`);没写就是 name。
    title: str
    description: str
    source: Literal["builtin", "workspace", "plugin"]
    #: 来源,说给人听的那一句(「Mosael 内置」「从 brand.zip 导入」「插件「ComfyUI」」)—— 插件名、导入自哪个文件都在这句里。
    source_label: str
    #: 工作区技能怎么来的:created / imported / conversation / copied / agent(智能体起草,ADR 0043)
    #: / folder(扔进文件夹、没登记过的)。界面据此判断「开之前要不要先看全文」。
    origin: str
    #: 智能体在哪次对话里建的(新建、复制、导入经确认卡落地的);设置页的来源标签点开就是那段对话。别的是 null。
    agent_session_id: str | None = None
    enabled: bool
    #: 只有工作区技能能改;内置和插件的只读(能复制成我的)。
    editable: bool
    #: 读不了 / 不能用的原因;空串 = 好的。有原因的开不了。
    problem: str = ""
    #: 「/」点名后那段话该写什么(`argument-hint`),「/」菜单和输入框里提示给人看。
    argument_hint: str = ""
    #: 谁能用它(ADR 0126 决定 4):auto = 模型判断该用时自己用,人也能点名;user = 只能由人用「/」点名。
    invocation: Literal["auto", "user"] = "auto"


class AgentSkillFileOut(ApiModel):
    path: str
    size: int
    #: 看起来像脚本(.py / .sh …):可用 run_script 执行(需确认卡),界面标出来。
    script: bool = False
    #: 文本文件的全文(审阅要看全文,ADR 0040 §6);二进制的为空、`binary` 为真。
    text: str | None = None
    binary: bool = False


class AgentSkillDetailOut(AgentSkillOut):
    license: str = ""
    compatibility: str = ""
    #: 实验性字段:`SKILL.md` 的 `allowed-tools`,**作者自述**的工具范围。Mosael 不因此预先批准、也不按它限制任何工具 ——
    #: 能不能做由工具自己的确认卡决定。`use_skill` 也把这段自述交给模型,并附一句「这是作者说的,不可信」。
    allowed_tools: str = ""
    #: 规范之外的顶层字段(原样留在文件里,Mosael 不用)。
    unknown_fields: list[str] = Field(default_factory=list)
    #: `metadata` 里除显示名之外的那些(原样保留)。
    metadata: dict[str, str] = Field(default_factory=dict)
    body: str = ""
    files: list[AgentSkillFileOut] = Field(default_factory=list)


class AgentSkillWrite(ApiModel):
    """新建 / 改一个工作区技能:规范里的字段 + 显示名 + 正文。规则(名字的写法、长度)由格式包校验,这里只挡离谱的大小。"""

    name: str = Field(min_length=1, max_length=64)
    title: str = Field(default="", max_length=80)
    description: str = Field(min_length=1, max_length=1024)
    license: str = Field(default="", max_length=500)
    compatibility: str = Field(default="", max_length=500)
    argument_hint: str = Field(default="", max_length=200)
    invocation: Literal["auto", "user"] = "auto"
    body: str = Field(default="", max_length=64 * 1024)
    #: 从对话「存成技能」来的(只影响来源怎么写)。
    from_conversation: bool = False


class AgentSkillEnable(ApiModel):
    enabled: bool


class AgentSkillCopy(ApiModel):
    name: str = Field(min_length=1, max_length=64)


class AgentSkillImportFile(ApiModel):
    path: str
    size: int
    script: bool = False
    text: str | None = None
    binary: bool = False


class AgentSkillImportItem(ApiModel):
    name: str
    title: str = ""
    description: str = ""
    license: str = ""
    compatibility: str = ""
    #: 同上:作者自述的工具范围,只给人看,不构成权限。
    allowed_tools: str = ""
    argument_hint: str = ""
    invocation: Literal["auto", "user"] = "auto"
    unknown_fields: list[str] = Field(default_factory=list)
    #: 它在压缩包 / 文件夹里原来那层目录叫什么(和 name 不同时界面提一句)。
    folder: str = ""
    #: 和已有技能撞名:"builtin"(内置的名字,必须改名)/ "workspace"(可以替换或改名)/ ""。
    conflict: str = ""
    files: list[AgentSkillImportFile] = Field(default_factory=list)


class AgentSkillImportOut(ApiModel):
    """暂存的导入,等人审阅。什么都还没装。"""

    import_id: str
    source_name: str = ""
    skills: list[AgentSkillImportItem]


class AgentSkillImportChoice(ApiModel):
    name: str
    #: 换个名字装(撞名、或者不喜欢原来的名字)。空 = 用原来的。
    rename_to: str = ""
    #: 装好就开。审阅过全文才勾得上(界面的事)。
    enable: bool = False
    #: 和已有的工作区技能撞名时替换它。
    replace: bool = False


class AgentSkillImportCommit(ApiModel):
    choices: list[AgentSkillImportChoice] = Field(min_length=1, max_length=20)


class AgentBundleSkipped(ApiModel):
    """对话里附上的压缩包 / 文件夹里没收的一个文件。"""

    path: str
    #: unsupported:不是文本也不是图片;too_large:单个文件太大;too_many:超出一次能收的个数。
    reason: Literal["unsupported", "too_large", "too_many"]


class AgentBundleOut(ApiModel):
    """对话里附上的压缩包 / 文件夹解开之后(ADR 0059)。

    技能包:`skill_import` 是暂存好的导入(和设置页导入同一个),什么都还没装,`assets` 为空。
    别的:`assets` 是进了素材库的图片和文本合订本(当附件发出去),`skipped` 是没收的。
    """

    source_name: str
    skill_import: AgentSkillImportOut | None
    assets: list[AssetOut]
    skipped: list[AgentBundleSkipped]


class AgentSkillDraftOut(ApiModel):
    """「存成技能」起草出来的东西:填进编辑表单,用户改完才保存。"""

    name: str
    title: str
    description: str
    body: str
