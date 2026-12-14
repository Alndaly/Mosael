"""智能体:会话与分组、消息、记忆、技能的启用索引,以及等着人处理的那两种卡(提问与确认)。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.db import Base
from app.db.model_base import new_id, now

#: 分组挂在哪一种会话上。两边**各自一套**:对话里建的「客户 A」不会跑到生成栏里去空着站着。
SESSION_GROUP_KINDS = ("agent", "generation")


class SessionGroup(Base):
    """会话分组:给会话列表分个类,便于管理。对话和生成共用这张表,由 `kind` 分开。

    **是一张表而不是会话上的一个名字字符串**:分组要能空着存在(先建「客户 A」,再往里挪会话),
    改名要是一次操作而不是把 N 行的字符串挨个改一遍 —— 名字当键的话,这两件事都做不到。

    删掉分组**不删里面的会话**(先把成员的 group_id 清空):分组是收纳方式,不是所有权。
    """

    __tablename__ = "session_groups"
    __table_args__ = (Index("idx_session_groups_ws_kind", "workspace_id", "kind"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    #: "agent" | "generation" —— 见 SESSION_GROUP_KINDS。
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="agent")
    #: 谁建的。和会话同一条规矩:不设外键,账号没了归属仍是审计信息。
    owner_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    #: 手动排序位。越小越靠前;相同就按建立时间。
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now, nullable=False)


class AgentSession(Base):
    __tablename__ = "agent_sessions"
    __table_args__ = (
        Index("idx_agent_sessions_ws_updated", "workspace_id", "updated_at"),
        #: 面板按「家在这里」取清单(ADR 0044 §1):一篇三周前聊过的笔记,它的对话早掉出全工作区前 50 了。
        Index("idx_agent_sessions_ws_home", "workspace_id", "home_kind", "home_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    #: 这是谁的。**不设外键**:账号被删时这份东西的归属仍然是审计信息,不该级联消失
    #: (归属与共享见 domain/sharing)。
    owner_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    #: 这段对话是在哪开的 —— 一种地方加那样东西的 id(见 domain/agent/places,ADR 0044)。建的那一刻定,之后不变
    #: (ComfyUI 那张工作流第一次存盘、改名时跟着挪,见 places.move_comfy_homes)。**不设外键**:一列指六种表,而且要的
    #: 正是「东西删了,对话照旧」—— 名字现查,查不到就写「已删除的…」。项目级记忆也读它(家是剪辑项目时)。
    home_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="studio", server_default="studio")
    home_id: Mapped[str] = mapped_column(String(700), nullable=False, default="", server_default="")
    #: 收在哪个分组里。空 = 未分组(列表里单独一段)。删分组时由路由显式清空 —— 老库那一列
    #: 是迁移加的、没有外键约束,不能指望数据库替我们 SET NULL。
    group_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="新对话")
    #: 这个名字是谁起的(见 domain/agent/titles):`auto` 还由我们起(占位名,或第一句话那个临时的)、`generated` 第一轮问答
    #: 之后模型照实际内容起的、`manual` 人起的(改过名,或建的时候就给了名字)—— 人起的永远不碰。
    title_source: Mapped[str] = mapped_column(String(16), nullable=False, default="auto", server_default="auto")
    origin: Mapped[str] = mapped_column(String(24), nullable=False, default="ui")  # ui | feishu
    external_key: Mapped[str | None] = mapped_column(String(200), nullable=True, unique=True)
    #: 跑这次会话的运行时。目前只有 "pi";留列是为了旧会话仍能被正确解读。
    adapter: Mapped[str] = mapped_column(String(40), nullable=False, default="pi")
    # 对话用的供应商 + 模型(pi 适配器);空则回退第一个启用供应商及其默认模型
    provider_profile_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("provider_profiles.id", ondelete="SET NULL"), nullable=True
    )
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # 视频分析方式偏好:auto(默认,原生优先否则抽帧)/ native(强制原生)/ frames(强制抽帧+转写)。
    # 会话级,聊天里可切,注入系统提示让 analyze_asset 照此传 mode。
    analysis_video_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="auto")
    #: 会话当前关注上下文:`{"project_id": "...", "surface": "ai"}`。它只帮助理解“这个项目/这段”
    #: 等指代,不是项目绑定或权限边界;Agent 可以自己列项目、选项目、跨项目操作。
    working_set: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict, server_default="{}")
    #: 权限模式:manual(默认)/ auto / bypass / plan。挂在**会话**上 —— 「这次对话里哪一类动作不用问我」
    #: 是每次对话的选择,和思考档位同类。plan(「先计划」)只许读,见 domain/agent/plan_mode。
    permission_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="manual", server_default="manual")
    #: 进 plan 之前是哪一档:计划批了回到它(domain/agent/plan_mode.leave);不在 plan 时为空。
    plan_return_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: 模式是**谁**开的。行动人不是他就退回手动:飞书群聊共用一个会话,群里任何人发消息都跑在
    #: 同一个会话上 —— 没有这一条,A 开的 bypass 会替 B 做决定。而会话本身不记 owner。
    #: 谁开的这个模式。**不能用 owner_user_id 顶替**(ADR 0008 D6 曾经提过这个简化):飞书会话
    #: 没有主人,群里每个人都在它上面行动;有主人的会话共享出去虽然只能看(domain/agent/sessions),
    #: 但模式是一次**授权动作**,只对做出授权的那个人生效 —— 记下的是这件事本身,不从归属推。
    mode_set_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: 开启时刻。计费卡「连续自动放行几张」从这里起算。
    mode_set_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: 「本会话始终允许」的清单,每条 `{"tool", "permission"}`:这个工具不高于这一档的卡不再问(只记工具名时,
    #: 档位按参数升上去的卡也一并放行了,见 domain/agent/autopilot.SESSION_ALLOWABLE)。此前是浏览器 localStorage
    #: 里的一份自动批准 —— 聊天面板一关组件就卸载,而 turn 还在跑,同一个"授权"的行为取决于某个 React 组件在不在。
    auto_allow_tools: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    #: 思考档位(off/low/medium/high)。挂在**会话**上而不是模型上:同一个模型有时要深想、
    #: 有时要快答,它是每次对话的选择。off 时 pi 根本不向供应商要思考。
    thinking_level: Mapped[str] = mapped_column(String(10), nullable=False, default="off")
    #: 当前任务计划:`[{"step": "...", "status": "pending|in_progress|done"}]`。
    #: 挂在会话上而不是单独建表 —— 一次会话只有一份"现在在做什么",历史进度由 update_plan
    #: 的工具卡在时间线上留痕,不需要第二套版本记录。
    plan: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    #: 当前计划的稳定身份:同一份计划反复 update_plan 时复用,换新计划才换。
    #: 历史卡上的 plan_id 用它合并重新措辞过的同一份计划(见 PlanCard.planHistory)。
    plan_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # pi 适配器无 --resume:存 pi 序列化的消息数组做多轮记忆(下轮回灌 initialState.messages)
    adapter_state: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="idle")  # idle | running
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now, nullable=False)

    messages: Mapped[list["AgentMessage"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", order_by="AgentMessage.created_at"
    )
    #: 命令前缀授权(ADR 0125 决定 6,见本文件末尾的 CommandAllowance)。会话列表也要带上它,所以一次批量取(selectin),
    #: 不按会话逐个查。
    command_allowances: Mapped[list["CommandAllowance"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, lazy="selectin", order_by="CommandAllowance.granted_at",
    )


class AgentMessage(Base):
    __tablename__ = "agent_messages"
    __table_args__ = (Index("idx_agent_messages_session_created", "session_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    session_id: Mapped[str] = mapped_column(ForeignKey("agent_sessions.id", ondelete="CASCADE"), nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False)  # user | assistant | system
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)

    session: Mapped[AgentSession] = relationship(back_populates="messages")


class AgentMemory(Base):
    """跨会话记忆:一条关于"这个工作区里该知道的事"的短事实。

    记忆是**每轮都注入系统提示**的行为约定,不是需要临时检索的外部资料 ——
    "视频统一 1080p 竖屏"、"片头永远用 brand-intro.mp4"、"客户叫我别用红色"。
    参考 Claude Code 的 CLAUDE.md / Codex 的 AGENTS.md:它们的价值恰恰在于不用检索也生效。

    **两级作用域**:workspace_id 必填(记忆跟着工作区走),project_id 可空 —— 填了就只在
    那个项目的会话里注入。这对应 Claude Code 的"用户级 / 项目级"两层。
    """

    __tablename__ = "agent_memories"
    __table_args__ = (Index("idx_agent_memories_ws", "workspace_id", "project_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    #: agent = 智能体自己记下的;user = 用户在设置里写的。用户写的排在前面注入。
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="agent")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now, nullable=False)


class AgentSkill(Base):
    """一个工作区里**某个技能开没开、从哪来**(ADR 0040 §3)。技能的内容只在文件里,这里只是索引。

    启用是一个**信任决定**,所以记在库里、不记在技能文件夹里:旁挂文件会跟着文件夹被拷走,别人发来的文件夹
    里写着「已启用」,扔进来就生效了。内置和插件的技能文件是各工作区共用的,启用却是每个工作区自己的。

    没有行的技能按来源取默认(见 domain/agent/skills/catalog.default_enabled):内置和随 Mosael 发的插件带的开、扔进文件夹的和别的插件的关。
    """

    __tablename__ = "agent_skills"
    __table_args__ = (UniqueConstraint("workspace_id", "source", "package_id", "name", name="uq_agent_skills_identity"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    #: builtin | workspace | plugin
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    #: 插件技能是哪个插件包的;别的来源是空串(唯一约束里 NULL 互不相等,所以不用 NULL)。
    package_id: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: 工作区技能怎么来的:created(在设置里新建)| imported(导入)| conversation(从对话存成)| copied(复制内置 / 插件的)
    #: | agent(智能体在对话里起草、人在确认卡上批的,ADR 0043)。扔进文件夹、从没在 Mosael 里登记过的没有行。
    origin: Mapped[str] = mapped_column(String(24), nullable=False, default="created")
    #: 导入自哪个文件(`brand.zip`、文件夹名、链接),给人看来源用;智能体复制来的是原来那份的名字。
    imported_from: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    #: 智能体在**哪次对话**里建的(新建、复制、导入都记,ADR 0043):设置页的来源标签点开就是那段对话。
    #: 人在设置里建的是 NULL;那次对话删了也回到 NULL —— 链接指不到东西,不如没有。
    agent_session_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("agent_sessions.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now, nullable=False)


class AgentQuestion(Base):
    """智能体问用户一个有选项的问题,等他挑。

    **不是确认卡。** 确认卡问的是「这件事能不能做」,而这里问的是「你要哪一个」——
    形状像,但有一条决定性的差别:确认卡有 `auto_allow_tools` 和 bypass 模式,可以被
    自动批准;而询问的**全部意义就是智能体不知道答案**,自动回答等于让它自己编一个。
    共用一张表的话,那两个开关迟早会把问题一起自动答掉。

    只在对话里出现(session_id 必填):一个问题脱离了它的上下文没有意义 —— 右上角的
    全局中心里蹦出一句「你要哪一个」,而看的人根本不知道在说什么。
    """

    __tablename__ = "agent_questions"
    __table_args__ = (Index("idx_agent_questions_session", "session_id", "status"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    #: 哪次对话问的。不设外键:会话删了这条记录的归属仍有审计意义。
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    #: [{header, question, multi_select, options: [{label, description}]}]
    questions: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    #: {question: [选中的 label]}。多选也是列表 —— 单选是"长度为 1 的列表",
    #: 两种形状分开存的话,消费端要写两遍解析。
    answers: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    #: pending | answered | dismissed
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: 这张问题卡发到飞书后的消息 id;回答/跳过/过期时用它把卡收回成结果态。
    feishu_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class ToolConfirmation(Base):
    __tablename__ = "tool_confirmations"
    __table_args__ = (
        Index("idx_tool_confirmations_ws_status", "workspace_id", "status"),
        Index("idx_tool_confirmations_session", "session_id", "status"),
        Index(
            "uq_tool_confirmations_session_tool_call",
            "session_id",
            "tool_call_id",
            unique=True,
            sqlite_where=text("session_id IS NOT NULL AND tool_call_id IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    #: 发起这张确认卡的智能体会话。**可空**:MCP / 飞书等外部智能体没有会话,它们的卡由右上角
    #: 全局确认中心兜底。有会话的卡只在**它自己那次对话**里内联出现 —— 否则同工作区的其它对话会
    #: 把它显示出来,更糟的是会被那边的「本会话始终允许」自动批准(授权范围逃逸)。
    #: 不设外键:会话删除后这张卡的归属仍然有意义(审计),也不该级联删掉历史。
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=False)
    #: 这张卡属于哪一轮对话。回合收尾只作废本轮的卡；外部/旧调用没有轮次时为空，仍按会话兜底。
    turn_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=False)
    #: 是那次对话里**哪一次工具调用**开的这张卡(pi 的 toolCallId,sidecar 随调用报上来)。对话界面靠它把卡
    #: 摆回那次调用的位置、决定之后收成那一行里的一句状态 —— 只知道 session_id 时,卡只能统一堆在对话末尾。
    #: **只管摆在哪儿,不管授权**:报错了只是卡摆错了地方,归属与自动放行照旧由 session_id(凭据)决定。
    #: 可空:MCP 直连、POST /api/confirmations 开的卡不是对话里的某一步。
    tool_call_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    #: 这张卡发到飞书后的消息 id。只在**确实发出卡片**时写;回调超时、应用内批准、
    #: 过期时用它把原卡换成结果态,而不是留一张还能点的旧卡。
    feishu_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    permission: Mapped[str] = mapped_column(String(40), nullable=False)
    #: 卡上那句话。**存的是渲染好的默认语言**,而真正的事实是下面那两列 ——
    #: 出口(ConfirmationOut)按读的人的语言重新渲染,与 JobOut 同构。老卡没有 key,
    #: 那时这一列就是它自己的原话,原样返回。
    summary: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    summary_key: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    summary_params: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(120), nullable=False, default="external-agent")
    #: 这张卡是**怎么**过的:manual(人点的)/ session-allow(工具白名单)/ auto / bypass /
    #: no-card(这一次本就不用问人,如智能体跑画板上一格的一项只读能力,见 ConfirmableTool.needs_card)/
    #: grant(同一轮里他批过的一张卡仍覆盖这一次,见 ConfirmableTool.grant)/
    #: host(外部应用替他确认的,见 confirmations.approve_via_host;是哪个应用记在 `decided_via`)。
    #: 自动放行必须留痕,而且要能一眼看出是哪一档放的 —— 事后能查是 bypass 唯一可接受的前提。
    decision_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="manual", server_default="manual")
    #: 记在谁头上。自动放行也有人 —— 那次 turn 是以他的身份跑的,授权闸也是按他校验的。
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: 经哪个外部应用确认的(`agent_apps.id`,ADR 0125 决定 3);人在 Mosael 里点的、自动放行的都为空。
    #: 不设外键:应用吊销后行还在(见 AgentApp),留痕要一直查得到。
    decided_via: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: 判定依据:档位、计数快照、规则命中、判断者的输入与裁决。
    #: 判定是 (工具, 参数, 准则) 的纯函数,把输入记下来,事后就能复算"当时为什么放行"。
    decision_detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    #: 在这之前先别打扰用户 —— 隔离判断者正在看这张卡(见 domain/agent/autopilot)。
    #: 用**会自己到期的时间**而不是一个"判定中"状态:状态要有人去回收,期限不用 —— 进程崩在判断
    #: 中间,期限自己过去,卡自己回到待办。与 AuthSession 的过期同一种做法。
    hold_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CommandAllowance(Base):
    """命令前缀授权(ADR 0125 决定 6,修订 ADR 0106):一行 = 「本会话允许 `<前缀>` 在 `<信任目录>` 里运行」。

    由人在一张 `host_run_command` 卡上勾选、批准时记下(见 domain/agent/command_allowances)。它是 `external` 档里**唯一**
    能「本会话允许」的口子，三条同时满足才放行一张后来的卡:命令 + 参数以这个前缀开头、工作目录在这个信任目录下、
    仍在这次对话里 —— 外加「是批它的那个人在跑」(和模式、始终允许同一条规矩)。

    单独一张表而不是 `agent_sessions` 上的一列 JSON:两张卡几乎同时批时，各自插一行就不会互相盖掉(JSON 列要读出整份、
    加一条、写回去);撤销一条就是删一行。对话删了，它跟着没。
    """

    __tablename__ = "agent_command_allowances"
    __table_args__ = (Index("idx_agent_command_allowances_session", "session_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    session_id: Mapped[str] = mapped_column(ForeignKey("agent_sessions.id", ondelete="CASCADE"), nullable=False)
    #: 这一条放行哪个工具的卡。今天只有 `host_run_command`;写在行上，读的人不必去猜。
    tool: Mapped[str] = mapped_column(String(64), nullable=False)
    #: 命令名和它后面至少一段参数，例如 `["pnpm", "test"]`(规则见 domain/host_command_prefixes)。
    prefix: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    #: 信任目录的真实路径。工作目录必须在它下面;放行那一刻还要它仍是这个人的信任目录。
    root: Mapped[str] = mapped_column(String(4096), nullable=False)
    #: 谁批的。别人在同一个对话里跑同一条命令，不沾这一条的光。
    granted_by: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    #: 在哪张卡上勾的(留痕;卡被清理了就空着)。
    confirmation_id: Mapped[str | None] = mapped_column(
        ForeignKey("tool_confirmations.id", ondelete="SET NULL"), nullable=True,
    )
    granted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=now)


class AgentHook(Base):
    """一条 hook(ADR 0126 决定 4):工作区的一条规矩 —— 到了一轮里的某个**时刻**、满足**条件**,就自动做一件**事**。

    - 时刻:`turn_start` / `before_tool` / `after_tool` / `turn_end`(见 domain/agent/hooks/catalog);
    - 条件:工具名的通配(只对两个工具时刻有意义)和对话的出处(ADR 0044 的地方种类);空 = 不限;
    - 动作:一条**本机命令**(在某个信任目录里跑,输入是这一时刻的 JSON)或一个**工作流**。

    **动作建好就不改。** 本机命令这一行是人在设置里亲手批过的(那一步就是这张 `external` 档的「卡」),批过之后每次跑
    不再问 —— 所以命令、目录、工作流一经保存就固定;要改就新建一行、重新批。能改的只有「开 / 关」。
    """

    __tablename__ = "agent_hooks"
    __table_args__ = (Index("idx_agent_hooks_workspace_moment", "workspace_id", "moment"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    #: 给人认的名字,时间线那一行写的就是它。
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    moment: Mapped[str] = mapped_column(String(16), nullable=False)
    #: 工具名的通配(`host_edit_file`、`plugin__*`);空串 = 任何工具。只对 `before_tool` / `after_tool` 存。
    tool_pattern: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    #: 对话的出处(`studio`、`project`…,见 domain/agent/places);空列表 = 哪里开的对话都算。
    places: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    #: command | workflow
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    #: 本机命令那一整行(按 shell 的引号规则切成 argv,但**不经 shell**);工作流动作是空串。
    command: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: 命令在哪个目录里跑(批的那一刻的真实路径,必须在信任目录里);工作流动作是空串。
    cwd: Mapped[str] = mapped_column(String(4096), nullable=False, default="")
    workflow_id: Mapped[str | None] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: 谁批的。命令按他的信任目录跑、工作流用他的连接和额度跑。
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=now)
