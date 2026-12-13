"""命令行(app/cli,ADR 0125 决定 5)说给终端那一侧的人的话。语言跟着终端走(`LANG`)。"""

from __future__ import annotations

MESSAGES: dict[str, dict[str, str]] = {
    # ---------- 连接与钥匙(app/cli/connection) ----------
    "cliErr_noToken": {
        "zh": "没有钥匙。在 Mosael 的「设置 → 外部应用」里建一个应用,把令牌放进环境变量 {env}。",
        "en": "No token. Create an app in Mosael under Settings → External apps and put its token in {env}.",
    },
    "cliErr_tokenRefused": {
        "zh": "钥匙不认:{env} 里的令牌无效、过期,或应用已被吊销。",
        "en": "Token refused: the token in {env} is invalid, expired, or its app was revoked.",
    },
    "cliErr_unreachable": {
        "zh": "连不上 Mosael({url}):{error}。Mosael 开着吗?",
        "en": "Can't reach Mosael ({url}): {error}. Is Mosael running?",
    },
    "cliErr_noAgentScope": {
        "zh": "这个应用没有「交给智能体办事」的权限。在「设置 → 外部应用」里编辑它,勾上这一项。",
        "en": "This app isn't allowed to hand tasks to the agent. Edit it in Settings → External apps and tick that.",
    },
    # ---------- mosael agent run(app/cli/agent_run) ----------
    "cliAgent_title": {"zh": "{app}:{task}", "en": "{app}: {task}"},
    "cliAgent_session": {"zh": "对话 {id}", "en": "Conversation {id}"},
    "cliAgent_stopping": {"zh": "正在停下这一轮……", "en": "Stopping this turn…"},
    "cliAgent_done": {"zh": "✓ 做完了。", "en": "✓ Done."},
    "cliAgent_failed": {"zh": "✗ 这一轮失败了:{error}", "en": "✗ The turn failed: {error}"},
    "cliAgent_stopped": {"zh": "■ 这一轮被停下了。", "en": "■ The turn was stopped."},
    "cliAgent_cardsLeft": {
        "zh": "… 有 {count} 张确认卡没人拍板,对应的步骤没有执行。",
        "en": "… {count} confirmation card(s) were never decided; those steps didn't run.",
    },
    "cliAgent_where": {
        "zh": "在 Mosael 的 AI Studio 里接着看;要接着说:mosael agent run --session {id} \"…\"",
        "en": "Continue in Mosael's AI Studio, or reply with: mosael agent run --session {id} \"…\"",
    },
    "cliCard_opened": {"zh": "  ? 要确认:{summary}", "en": "  ? Needs confirming: {summary}"},
    "cliCard_ask": {"zh": "    档位:{tier}。同意吗?[y/N]", "en": "    Tier: {tier}. Approve? [y/N]"},
    "cliCard_waiting": {
        "zh": "    这张在 Mosael 里点「同意」(卡 {id});这边接着等。",
        "en": "    Approve it in Mosael (card {id}); waiting here.",
    },
    "cliCard_refused": {"zh": "    没批成:{reason}", "en": "    Couldn't approve: {reason}"},
    "cliCard_executed": {"zh": "    ✓ 已执行:{summary}", "en": "    ✓ Done: {summary}"},
    "cliCard_failed": {"zh": "    ✗ 批了,执行失败:{summary}", "en": "    ✗ Approved but failed: {summary}"},
    "cliCard_rejected": {"zh": "    ✗ 已拒绝:{summary}", "en": "    ✗ Declined: {summary}"},
    "cliCard_approved": {"zh": "    ✓ 已同意:{summary}", "en": "    ✓ Approved: {summary}"},
    "cliCard_expired": {"zh": "    ○ 已作废:{summary}", "en": "    ○ Expired: {summary}"},
}
