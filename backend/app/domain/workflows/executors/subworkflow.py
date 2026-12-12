"""组合/嵌套:输出节点(工作流的输出契约)与「调用工作流」节点(工作流即工具)。

call_workflow 把另一个已保存的工作流当子流程,走**完整主引擎**跑(作为子 job,复用 jobs 的父子
收纳 + 级联取消),拿它「输出」节点声明的结果。防递归(沿父 job 链判环)+ 防过深。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Job, Workflow
from app.domain.jobs import current_parent_job_id
from app.domain.jobs.constants import CANCELLED
from app.domain.workflows import graph_runner, run_steps
from app.domain.workflows.errors import WorkflowDomainError
from app.domain.workflows.graph_rules import interpolate
from app.domain.jobs import current_actor
from app.domain.workflows.executors.registry import RunScope, register
from app.domain.workflows.executors.common import run_body, wait_for_job

MAX_NEST_DEPTH = 8


def call_workflow_hold_key(target_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
    """续跑时认哪张子单:目标工作流 + 入参。

    只按入参认会把「改成调用另一张工作流」认成同一张单 —— 上回那张子运行的产出会被当成新目标的
    产出。目标 id 必须一起进键。
    """
    return {"workflow_id": target_id, "inputs": inputs}


@register("output")
def output(db: Session, scope: RunScope, config: dict[str, Any]) -> dict[str, Any]:
    """声明工作流输出:config['values'] 里的引用已被引擎插值,原样作为具名输出返回。"""
    values = config.get("values")
    return {"output": dict(values) if isinstance(values, dict) else {}}


@register("subgraph")
def subgraph(db: Session, scope: RunScope, config: dict[str, Any]) -> dict[str, Any]:
    """内嵌子图(ComfyUI 式「折叠为子图」的运行时):把一组节点封装成一个可复用单元,内嵌、可任意
    嵌套。**与主引擎同一套内核**(execute_graph):并行 / 数据边 / 条件分支语义与顶层一致。

    - inputs:外层喂进来的值,已被引擎在外层作用域插值(见 binding.RAW_KEYS——inputs 不在里面),
      播种为子图作用域 {{input.名}};
    - body:子图本身(binding 里保留原文),无入边的根即入口(entry_is_root);
    - output:引用子图内部节点输出的模板(如 {{node.text}}),对**子上下文**插值;留空则输出整份
      子上下文(去掉 input 作用域)。
    """
    body = config.get("body") or {"nodes": [], "edges": []}
    inputs = config.get("inputs")
    seed = {"input": dict(inputs)} if isinstance(inputs, dict) else {"input": {}}
    context = run_body("subgraph", body, seed, workflow_id=scope.id)
    output_tpl = config.get("output")
    if output_tpl:
        return {"output": interpolate(output_tpl, context)}
    return {"output": {nid: out for nid, out in context.items() if nid != "input"}}


def _guard_recursion(db: Session, target_id: str, current_wf_id: str) -> None:
    """沿父 job 链收集祖先工作流 id;目标若已在链上 → 递归;链太深 → 过深。用父子链判环,
    规避跨线程 contextvar 传不过去的问题(子工作流在独立线程里跑)。"""
    chain: set[str] = {current_wf_id}
    job_id = current_parent_job_id()
    depth = 0
    while job_id and depth < MAX_NEST_DEPTH + 2:
        job = db.get(Job, job_id)
        if job is None:
            break
        wf_id = (job.payload or {}).get("workflow_id")
        if wf_id:
            chain.add(str(wf_id))
        job_id = job.parent_job_id
        depth += 1
    if target_id in chain:
        raise WorkflowDomainError("wfErr_recursiveCall")
    if depth >= MAX_NEST_DEPTH:
        raise WorkflowDomainError("wfErr_nestTooDeep", params={"max": MAX_NEST_DEPTH})


@register("call_workflow")
def call_workflow(db: Session, scope: RunScope, config: dict[str, Any]) -> dict[str, Any]:
    target_id = str(config.get("workflow_id") or "").strip()
    if not target_id:
        raise WorkflowDomainError("wfErr_pickWorkflow")
    target = db.get(Workflow, target_id)
    if target is None or target.workspace_id != scope.workspace_id:
        raise WorkflowDomainError("wfErr_calledWorkflowMissing")

    _guard_recursion(db, target_id, scope.id)

    inputs = config.get("inputs")
    params = dict(inputs) if isinstance(inputs, dict) else {}
    what = call_workflow_hold_key(target_id, params)
    # start_workflow_job 建的子 job 经 create_job 读 contextvar,parent = 当前工作流 job → 自动收纳。
    try:
        #: 从失败处继续:上回调起的那条子运行接着跑,它跑完的节点不再跑一遍(见 run_steps)。
        called = run_steps.held_job(db, what)
        if called is None:
            child = graph_runner.start_workflow_job(db, target, created_by=current_actor(db), params=params)
            run_steps.hold(db, what, child.id)
        elif called.status in ("failed", CANCELLED):
            child = graph_runner.continue_called_run(db, target, called)
        else:
            child = called
    except WorkflowDomainError as exc:
        #: 开跑前那一道说的是**子工作流自己**的话(「节点 start 缺少必填配置 …」),挂在这个节点上读的人会去
        #: 调用方的开始节点里找。说清是调的哪一张跑不起来。
        #: 子工作流停在「这一版要认可」(ADR 0047)时,要认可的是哪一版跟着走,外层照样给得出「认可这一版」。
        raise WorkflowDomainError(
            "wfErr_calledWorkflowCannotStart", params={"name": target.name, "reason": exc}, details=exc.details or None
        ) from exc
    final = wait_for_job(child.id, release=db)
    result = final.result or {}
    # **判有无,不判真假;而且没有退路。**
    #
    # 「输出」节点的说明写着:被 call_workflow 调用时,调用方拿的就是这个契约。一个契约不能有
    # 一条"契约给不出东西时换一种形状"的退路 —— 那等于没有契约。此前这里是
    #
    #     result.get("output") or result.get("context") or {}
    #
    # 两个毛病叠在一起:`or` 判真假,所以被调图**有**输出节点、这次恰好产出空字典时(条件分支
    # 没走到、上游返回空)会掉进整份上下文 —— 调用方拿到的是**完全不同的形状**;而那一份还是
    # **被裁剪过的**(`_trim_outputs`:顶层字符串超 2000 字截断加 `…`、列表只留 200 项、对象只留
    # 100 个字段),于是一份长文案、一段 LLM 回答、一串 id 列表经这条退路传上去会安静地少一截。
    #
    # 裁剪的本意是给**人**看的快照(事件体积有上限),而它同时被当成了给机器用的数据源 ——
    # 两个读者共用一份字段,只有一个读者需要有界。现在 `context` 只服务前者。
    if "output" not in result:
        raise WorkflowDomainError("wfErr_calledWorkflowHasNoOutput", params={"name": target.name})
    return {"output": result["output"]}
