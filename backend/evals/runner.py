"""跑一条用例:准备 → 开对话 → 逐句发消息、按用例批卡、等它答完 → 导出 → 量状态 → 打分 → 收拾。

全程只走 HTTP(`httpx.Client`,带好登录凭据和 base_url):真跑时连 launch 起的那个隔离后端,
CI 里连 TestClient(它就是一个 httpx.Client),加上假的回合运行时 —— 同一份 runner,接线由测试钉住。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from fnmatch import fnmatchcase

import httpx

from evals.case import Approvals, Decision, EvalCase, Questions
from evals.http import ok, ok_text
from evals.probes import probe
from evals.scoring import Check, score
from evals.seeding import Seeded, seeded
from evals.transcript import Transcript, parse_transcript


@dataclass
class CaseResult:
    case: EvalCase
    checks: list[Check] = field(default_factory=list)
    transcript: Transcript | None = None
    wall_seconds: float = 0.0
    #: 这条用例没跑完的原因(准备失败、超时、接口报错)。有它就算没过,检查照样尽量做完 —— 超时那一刻做到哪了也有用。
    error: str | None = None

    @property
    def passed(self) -> bool:
        return self.error is None and all(check.passed for check in self.checks)


@dataclass(frozen=True)
class Model:
    """这一趟用哪个连接的哪个模型 —— 对话建出来就选好它,和人在对话设置里选的是同一件事。"""

    provider_profile_id: str
    name: str
    auth_type: str = "api_key"

    @property
    def subscription(self) -> bool:
        return self.auth_type == "oauth"


class Timeout(Exception):
    pass


class EvalRunner:
    def __init__(self, client: httpx.Client, model: Model, *, run_id: str, poll_seconds: float = 1.0, keep: bool = False):
        self.client = client
        self.model = model
        self.run_id = run_id
        self.poll_seconds = poll_seconds
        #: 跑完不删工作区和临时目录:要在界面里看某一条到底做了什么时用。
        self.keep = keep

    def run(self, case: EvalCase) -> CaseResult:
        result = CaseResult(case=case)
        started = time.monotonic()
        try:
            with seeded(self.client, case, run_id=self.run_id, keep=self.keep) as seed:
                session = self._open_session(case, seed)
                try:
                    deadline = started + case.limits.minutes * 60
                    for message in case.messages:
                        ok(self.client.post(f"/api/agent/sessions/{session}/messages", json={"content": seed.fill(message)}))
                        self._until_answered(session, seed.workspace_id, case.approvals, case.questions, deadline)
                except Timeout:
                    result.error = f"超过 {case.limits.minutes:g} 分钟还没答完(停在一个问题上等人回答时也是这样)"
                    self.client.post(f"/api/agent/sessions/{session}/stop")
                exported = self.client.get(f"/api/agent/sessions/{session}/export", params={"format": "jsonl"})
                result.transcript = parse_transcript(ok_text(exported))
                state = [probe(self.client, seed, check) for check in case.expect.state]
                result.checks = score(case.expect, result.transcript, state)
        except Exception as exc:  # noqa: BLE001 —— 一条用例炸了不拖垮整趟,原因写进报告
            result.error = result.error or f"{type(exc).__name__}: {exc}"
        result.wall_seconds = time.monotonic() - started
        return result

    def _open_session(self, case: EvalCase, seed: Seeded) -> str:
        home = {"kind": "project", "id": seed.project_id} if case.home == "project" else {"kind": "studio"}
        session = ok(self.client.post("/api/agent/sessions", json={
            "workspace_id": seed.workspace_id,
            "home": home,
            "title": case.title,
            "provider_profile_id": self.model.provider_profile_id,
            "model": self.model.name,
            #: 卡一张张都到 runner 手上,由用例的 approvals 决定 —— 不让自动放行替它拍板。
            "permission_mode": "manual",
        }))
        return session["id"]

    def _until_answered(
        self, session: str, workspace: str, approvals: Approvals, questions: Questions, deadline: float
    ) -> None:
        """等这句话答完:会话**连着两次**看到空闲、也没有等着拍板/作答的卡才算。"""
        quiet = 0
        while quiet < 2:
            if time.monotonic() > deadline:
                raise Timeout
            pending = ok(self.client.get("/api/confirmations", params={
                "workspace_id": workspace, "session_id": session, "status": "pending",
            }))
            for card in pending:
                verb = "approve" if decide(approvals, card["tool"]) == "approve" else "reject"
                self.client.post(f"/api/confirmations/{card['id']}/{verb}")
            asked = settle_questions(self.client, session, questions)
            status = ok(self.client.get(f"/api/agent/sessions/{session}"))["status"]
            jobs = ok(self.client.get("/api/jobs", params={"workspace_id": workspace}))
            active_job = any(job.get("status") in ("pending", "queued", "running") for job in jobs)
            quiet = quiet + 1 if status == "idle" and not pending and not asked and not active_job else 0
            time.sleep(self.poll_seconds)


def settle_questions(client: httpx.Client, session: str, policy: Questions) -> bool:
    """把这一轮挂起的 ask_user 询问处理掉；返回本轮是否处理过询问（用于重置空闲计数）。"""
    pending = ok(client.get("/api/agent/questions", params={"session_id": session}))
    for row in pending:
        picks = _question_picks(row, policy)
        if picks is None:
            ok(client.post(f"/api/agent/questions/{row['id']}/dismiss"))
        else:
            ok(client.post(f"/api/agent/questions/{row['id']}/answer", json={"answers": picks}))
    return bool(pending)


def _question_picks(row: dict, policy: Questions) -> dict[str, list[str]] | None:
    picks: dict[str, list[str]] = {}
    for question in row.get("questions") or []:
        text = str(question.get("question") or "")
        header = str(question.get("header") or "")
        matched = next(
            (value for key, value in policy.answers.items() if key in text or key == header),
            None,
        )
        if matched == "skip":
            return None
        if matched is not None:
            picks[text] = [matched]
            continue
        labels = [str(option.get("label") or "") for option in question.get("options") or []]
        if policy.default == "skip" or not labels:
            return None
        picks[text] = [labels[0] if policy.default == "first" else labels[-1]]
    return picks or None


def decide(approvals: Approvals, tool: str) -> Decision:
    for pattern, decision in approvals.tools.items():
        if fnmatchcase(tool, pattern):
            return decision
    return approvals.default
