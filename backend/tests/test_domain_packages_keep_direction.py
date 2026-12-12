"""域内两个枢纽的依赖方向:`jobs` 是底座,`agent` 是顶层。

跨包零环(`test_import_layering`)只说「不能互相引」,不说「谁该认识谁」。于是两个枢纽会慢慢长成什么都能引:

- `app.domain.jobs` 是任务总线,**所有人都引它**。它一旦反过来认识领域包,底座就压在了上层身上;
- `app.domain.agent` 是编排层,它认识业务流程是对的;业务流程反过来认识它,方向就颠倒了(数据/身份层要
  起一个模型回合才能删自己的东西)。

现在两边都收紧成**清单**:要加一条,必须在这里写下理由,评审时看得见。清单只减不增 —— 依赖没了却没删,
说明这条声明已经没人验证,留着只会让人以为它还成立。

**为什么不直接按「层号」排序 48 个包**:那套表要一次给所有包定性,而真实边界是逐条长出来的;先把两个
最容易被随手反向引的枢纽钉住,收益比一张画在纸上的层表大。
"""

from __future__ import annotations

import ast
from pathlib import Path

RATCHET = True

BACKEND = Path(__file__).resolve().parents[1]
DOMAIN = BACKEND / "app" / "domain"

#: 谁可以引 `app.domain.agent`,为什么。键是领域包的顶层名字。
AGENT_IMPORTERS: dict[str, str] = {
    "workbench": "工作台定义确认卡工具,要注册进智能体的确认卡登记表",
    "remote_access": "远程端要读同一份工具登记,才能给手机端渲染确认卡",
    "workspaces": "删除/切换工作区要先停掉那一处的模型回合",
    "members": "成员权限变化要让该成员正在跑的回合作废",
    "restart": "重启收尾:上一个进程留下的进行中回合要按会话收尾",
    "server_workflows": "服务端工作流的触发要登记成本地任务的回执",
    "agent_apps": "外部应用能代批哪几档,用的是工具档位那一份词表(tools/catalog.Permission)",
}

#: 任务总线**可以认识**谁,为什么。清单之外的一律不许 —— 底座不该知道业务流程。
JOBS_DEPENDENCIES: dict[str, str] = {
    "leases": "总线的租约就是它管的;外部 worker 认领/续租都走这里",
    "collaboration": "任务落终态时把「谁动了什么」记成协作动态",
    "resources": "任务种类目录的 `affects` 用资源枚举做类型标注",
}


def _modules() -> dict[str, tuple[str, Path]]:
    """模块名 → (所属领域包, 路径)。顶层 `app/domain/*.py` 的包名就是文件自己。"""
    found: dict[str, tuple[str, Path]] = {}
    for path in sorted(DOMAIN.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        parts = list(path.relative_to(DOMAIN).parts)
        stem = parts[-1][:-3]
        dotted = ".".join(parts[:-1]) if stem == "__init__" else ".".join([*parts[:-1], stem])
        if not dotted:
            continue  # app/domain/__init__.py 本身
        found["app.domain." + dotted] = (dotted.split(".")[0], path)
    return found


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    targets: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            targets.add(node.module)
            targets.update(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            targets.update(alias.name for alias in node.names)
    return targets


def _edges() -> set[tuple[str, str]]:
    """(引用方包, 被引方包)。同包内部的引用不算依赖。"""
    modules = _modules()
    edges: set[tuple[str, str]] = set()
    for package, path in modules.values():
        for target in _imports(path):
            if not target.startswith("app.domain."):
                continue
            hit = modules.get(target)
            if hit is None:
                continue
            other = hit[0]
            if other != package:
                edges.add((package, other))
    return edges


def test_只有清单里的领域包可以引_agent() -> None:
    offenders = sorted(
        f"{package} → agent" for package, target in _edges() if target == "agent" and package not in AGENT_IMPORTERS
    )
    assert not offenders, (
        "这些领域包反过来认识了编排层 —— 方向颠倒了。要么把被用到的那个概念下沉成叶子,"
        "要么在这里写清理由:\n  " + "\n  ".join(offenders)
    )


def test_任务总线只认识清单里的包() -> None:
    offenders = sorted(f"jobs → {target}" for package, target in _edges() if package == "jobs" and target not in JOBS_DEPENDENCIES)
    assert not offenders, (
        "任务总线是底座,不该认识清单外的领域包 —— 那就成了上层反过来压着底层:\n  " + "\n  ".join(offenders)
    )


def test_两份清单都只减不增() -> None:
    """声明必须还在被验证:依赖没了就删掉,否则下一个人会以为它还成立。"""
    edges = _edges()
    agent_users = {package for package, target in edges if target == "agent"}
    jobs_deps = {target for package, target in edges if package == "jobs"}
    stale = sorted(
        [f"AGENT_IMPORTERS[{key}]" for key in AGENT_IMPORTERS if key not in agent_users]
        + [f"JOBS_DEPENDENCIES[{key}]" for key in JOBS_DEPENDENCIES if key not in jobs_deps]
    )
    assert not stale, "这些声明已经没人用了,从清单里删掉:\n  " + "\n  ".join(stale)

    for table in (AGENT_IMPORTERS, JOBS_DEPENDENCIES):
        for key, reason in table.items():
            assert reason.strip(), f"{key} 的豁免没写理由"
