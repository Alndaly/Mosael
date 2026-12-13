"""MCP 服务端(app/mcp,ADR 0125 决定 3 + 4)说给外部宿主那一侧的话:确认卡的表单、结局,`mosael_agent` 的答复。"""

from __future__ import annotations

MESSAGES: dict[str, dict[str, str]] = {
    "mcpErr_unauthorized": {
        "zh": "需要外部应用的令牌(Authorization: Bearer mosael_app_…)。在 Mosael 的「设置 → 外部应用」里建一个;吊销或过期的不认。",
        "en": "An external-app token is required (Authorization: Bearer mosael_app_…). Create one in Mosael under Settings → External apps; revoked or expired tokens are refused.",
    },
    # ---------- 确认卡交给宿主的人(app/mcp/approval) ----------
    "mcpCard_ask": {
        "zh": "Mosael 要做这件事:{summary}\n档位:{tier}。同意就会执行;拒绝就不做。",
        "en": "Mosael wants to do this: {summary}\nTier: {tier}. Accept to run it; decline to skip it.",
    },
    "mcpCard_waiting": {
        "zh": "这一步要在 Mosael 里确认:{summary}。{reason}",
        "en": "This step needs confirming in Mosael: {summary}. {reason}",
    },
    "mcpCard_hostCannotAsk": {
        "zh": "这边没法弹出确认框,请在 Mosael 里点「同意」;之后可以调 get_confirmation 看结果。",
        "en": "This client can't show a confirmation form; approve it in Mosael, then call get_confirmation for the outcome.",
    },
    "mcpCard_failed": {
        "zh": "确认后执行失败:{summary}。原因:{error}",
        "en": "It was approved but failed: {summary}. Reason: {error}",
    },
    "mcpCard_notApproved": {
        "zh": "没有执行:{summary}(被拒绝或已作废)。",
        "en": "Not run: {summary} (declined or expired).",
    },
    "mcpTier_edit": {"zh": "改内容(撤得回)", "en": "edit (reversible)"},
    "mcpTier_destroy": {"zh": "永久删除(撤不回)", "en": "permanent delete (irreversible)"},
    "mcpTier_render-cost": {"zh": "花渲染算力", "en": "uses render time"},
    "mcpTier_ai-cost": {"zh": "花模型调用", "en": "uses paid model calls"},
    "mcpTier_external": {"zh": "对外生效(发出去、在本机或别人的服务上改东西)", "en": "takes effect outside Mosael"},
    "mcpChoice_enable": {"zh": "建好就启用", "en": "Enable once created"},
    "mcpChoice_keep_app": {"zh": "这件事做完之前继续允许操作这个应用", "en": "Keep allowing this app until the task is done"},
    # ---------- 智能体层(app/mcp/agent) ----------
    "mcpAgent_toolDescription": {
        "zh": "把一件事交给 Mosael 自己的智能体去办(它能用 Mosael 的全部工具),等它这一轮做完,回它的答复和这一轮做过的事。"
        "要接着同一段对话说,带上上次回来的 session_id;只想继续等上次没等完的那一轮,带 session_id、task 留空。",
        "en": "Hand a task to Mosael's own agent (it can use all of Mosael's tools), wait for its turn to finish, and get its reply "
        "plus what it did. Pass the session_id you got back to continue the same conversation; pass it with an empty task "
        "to keep waiting for a turn that was still running.",
    },
    "mcpAgent_task": {"zh": "要它做的事,像对人说话一样写。", "en": "What to do, written as you'd ask a person."},
    "mcpAgent_session": {"zh": "接着哪段对话(上次回来的 session_id);留空开一段新的。", "en": "Conversation to continue (a session_id you got back); empty starts a new one."},
    "mcpAgent_needTask": {"zh": "要给它一件事(task),或者带上要继续等的 session_id。", "en": "Give it a task, or a session_id to keep waiting on."},
    "mcpAgent_stillRunning": {
        "zh": "这一轮还没做完。过一会儿带上 session_id、task 留空再调一次,接着等。",
        "en": "The turn is still running. Call again later with this session_id and an empty task to keep waiting.",
    },
    "mcpAgent_noScope": {
        "zh": "这个外部应用没有「交给智能体办事」的权限。请在「设置 → 外部应用」里重建一个勾上它的应用。",
        "en": "This app isn't allowed to hand tasks to the agent. Create an app with that permission in Settings → External apps.",
    },
    "mcpAgent_title": {"zh": "{app}:{task}", "en": "{app}: {task}"},
}
