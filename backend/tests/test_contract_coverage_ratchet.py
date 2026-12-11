"""结构性约束:**每份跨运行时契约都登记了两侧实现、跑手与语料规模,而且只增不减。**

`contracts/coverage.json` 是唯一登记处。新增一份契约、新增一个跑契约的 parity 测试,或者从
语料里删掉一条语义,这里会红 —— 不靠有人记得。`contracts/README.md` 的「覆盖棘轮」一节
说明了这套登记怎么维护。

它挡不住什么:一份**谁也没承认是双实现**的新逻辑,既没有契约也没有 parity 测试时,这里
看不见它。那半边由 `test_cross_runtime_claims_name_a_contract.py` 的措辞扫描兜。
"""

from __future__ import annotations

# 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
RATCHET = True

import json
import pathlib

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
CONTRACTS = REPO / "contracts"
MANIFEST = CONTRACTS / "coverage.json"

#: 契约文件里 `implementations` 用的 runtime 名 → coverage.json 的 runtime 名。
RUNTIME_ALIASES = {
    "python": "backend",
    "python-plugin": "plugin",
    "agent-sidecar": "sidecar",
}

#: 名字里带 parity、但不跑 `contracts/` 的测试。加一条必须写清为什么它不需要契约,并同步
#: 抬高下面的上限 —— 这张名单只能靠 review 长大,不能悄悄长大。
NON_CONTRACT_PARITY_TESTS = {
    "backend/tests/test_agent_workflow_parity.py": "工作流节点与智能体工具的能力对齐,两侧都在后端,没有跨语言语料",
    "frontend/src/components/markdown/inlineSyntax.parity.test.ts": "官网与应用的 Markdown 解析源码逐字相同,直接比两份源码",
    "frontend/src/features/editor/dubDefaults.parity.test.ts": "前端常量对着 openapi.json 的默认值,事实源是 OpenAPI 快照",
}
NON_CONTRACT_PARITY_LIMIT = 3


def _entries() -> dict[str, dict]:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    version = data.get("version")
    assert version == 1, f"{MANIFEST.name} 的 version 应是 1,实际是 {version!r}"
    contracts = data.get("contracts")
    assert isinstance(contracts, dict) and contracts, f"{MANIFEST.name} 里没有 contracts"
    return contracts


ENTRY_NAMES = sorted(_entries())


def test_every_contract_file_is_registered() -> None:
    entries = _entries()
    registered = [entry["file"] for entry in entries.values()]
    duplicates = sorted({name for name in registered if registered.count(name) > 1})
    on_disk = {path.name for path in CONTRACTS.glob("*.json")} - {MANIFEST.name}
    missing = sorted(on_disk - set(registered))
    stale = sorted(set(registered) - on_disk)
    assert not duplicates and not missing and not stale, (
        "contracts/coverage.json 与 contracts/ 不一致。"
        f"重复登记: {duplicates};"
        f"有契约没登记: {missing};"
        f"登记了但文件不在: {stale}"
    )


@pytest.mark.parametrize("name", ENTRY_NAMES)
def test_entry_matches_its_contract_file(name: str) -> None:
    entry = _entries()[name]
    path = CONTRACTS / entry["file"]
    assert path.is_file(), f"{name}: 登记的契约文件不存在: {entry['file']}"
    data = json.loads(path.read_text(encoding="utf-8"))
    declared = data.get("contract", path.stem)
    assert declared == name, (
        f"{entry['file']} 里的 contract 是 {declared!r},coverage.json 的键是 {name!r};"
        "两边必须用同一个名字。"
    )


@pytest.mark.parametrize("name", ENTRY_NAMES)
def test_entry_registers_two_runtimes_with_real_paths(name: str) -> None:
    entry = _entries()[name]
    sides = entry.get("sides") or []
    runtimes = [side.get("runtime") for side in sides]
    assert len(sides) >= 2, f"{name}: 至少要有两个运行时,实际 {runtimes}"
    assert len(set(runtimes)) == len(runtimes), f"{name}: 同一个运行时登记了两遍: {runtimes}"

    for side in sides:
        runtime = side["runtime"]
        implementations = side.get("implementations") or []
        tests = side.get("tests") or []
        assert implementations, f"{name} 的 {runtime} 没有登记实现文件"
        assert tests, f"{name} 的 {runtime} 没有登记跑手"

        for rel in implementations:
            assert (REPO / rel).is_file(), f"{name} 的 {runtime} 实现不存在: {rel}"

        for rel in tests:
            test_path = REPO / rel
            assert test_path.is_file(), f"{name} 的 {runtime} 跑手不存在: {rel}"
            assert "test" in test_path.name.lower(), f"{name} 的跑手看起来不是测试: {rel}"
            source = test_path.read_text(encoding="utf-8")
            assert entry["file"] in source, (
                f"{rel} 没有读到 {entry['file']} —— 登记了跑手,但它跑的不是这份语料。"
            )


def _count_at(data: dict, path: str, file_name: str) -> int:
    current: object = data
    for part in path.split("."):
        assert isinstance(current, dict), f"{file_name}: {path} 的上层不是对象"
        assert part in current, f"{file_name}: 找不到语料路径 {path}"
        current = current[part]
    if isinstance(current, (list, dict)):
        return len(current)
    return 1


@pytest.mark.parametrize("name", ENTRY_NAMES)
def test_corpus_unit_counts_are_exact(name: str) -> None:
    entry = _entries()[name]
    data = json.loads((CONTRACTS / entry["file"]).read_text(encoding="utf-8"))
    units = entry.get("units")
    assert isinstance(units, dict) and units, f"{name}: units 不能为空"
    actual = {path: _count_at(data, path, entry["file"]) for path in units}
    assert actual == units, (
        f"{entry['file']} 的语料规模变了。\n"
        f"  登记: {units}\n"
        f"  实际: {actual}\n"
        "加用例就同步抬高 contracts/coverage.json 里的数字;"
        "删用例必须在同一份改动里说明为什么。"
    )


def _parity_tests() -> set[str]:
    roots = [
        REPO / "backend" / "tests",
        REPO / "cloud" / "tests",
        REPO / "frontend" / "src",
        REPO / "electron",
        REPO / "agent-sidecar" / "test",
    ]
    found: set[str] = set()
    for root in roots:
        for path in root.rglob("*"):
            if not path.is_file() or "node_modules" in path.parts:
                continue
            name = path.name.lower()
            if "parity" not in name:
                continue
            if not (name.endswith(".py") or ".test." in name):
                continue
            found.add(path.relative_to(REPO).as_posix())
    return found


def test_every_parity_test_is_registered() -> None:
    registered = {
        test
        for entry in _entries().values()
        for side in entry["sides"]
        for test in side["tests"]
    }
    scanned = _parity_tests()
    unknown = sorted(scanned - registered - set(NON_CONTRACT_PARITY_TESTS))
    overlap = sorted(registered & set(NON_CONTRACT_PARITY_TESTS))
    assert not unknown, (
        "这些 parity 测试没有登记到 contracts/coverage.json,也没进 NON_CONTRACT_PARITY_TESTS:\n  "
        + "\n  ".join(unknown)
    )
    assert not overlap, f"这些测试同时被登记成契约跑手和「不跑契约」豁免: {overlap}"


def test_non_contract_parity_exemptions_are_real_and_short() -> None:
    assert len(NON_CONTRACT_PARITY_TESTS) <= NON_CONTRACT_PARITY_LIMIT, (
        f"「不跑契约的 parity 测试」名单在变长: {sorted(NON_CONTRACT_PARITY_TESTS)}"
    )
    scanned = _parity_tests()
    for rel, why in NON_CONTRACT_PARITY_TESTS.items():
        assert rel in scanned, f"{rel} 已经不是 parity 测试了,把它从豁免名单删掉({why})"
        source = (REPO / rel).read_text(encoding="utf-8")
        assert "contracts/" not in source, (
            f"{rel} 现在提到了 contracts/ —— 它应该登记到 coverage.json,而不是留在豁免名单里"
        )


def _implementation_claims(value: object) -> list[dict]:
    """契约里任何写着 runtime + location 的对象,都算一条实现声明。"""
    claims: list[dict] = []
    if isinstance(value, dict):
        if "runtime" in value and "location" in value:
            claims.append(value)
        for child in value.values():
            claims.extend(_implementation_claims(child))
    elif isinstance(value, list):
        for child in value:
            claims.extend(_implementation_claims(child))
    return claims


def test_contract_metadata_and_coverage_agree() -> None:
    problems: list[str] = []
    for entry in _entries().values():
        data = json.loads((CONTRACTS / entry["file"]).read_text(encoding="utf-8"))
        sides = {side["runtime"]: side for side in entry["sides"]}
        for claim in _implementation_claims(data):
            location = claim.get("location")
            if not location:
                problems.append(f"{entry['file']}: 有一条实现声明没有 location")
                continue
            if not (REPO / location).is_file():
                problems.append(f"{entry['file']}: 契约点名的实现不存在: {location}")

            declared_runtime = claim.get("runtime")
            runtime = RUNTIME_ALIASES.get(declared_runtime, declared_runtime)
            if runtime not in sides:
                problems.append(
                    f"{entry['file']}: 契约里有 {declared_runtime} 的实现({location}),"
                    f"但 coverage.json 没有登记 {runtime} 这一侧"
                )
                continue

            test = claim.get("test")
            if test:
                if not (REPO / test).is_file():
                    problems.append(f"{entry['file']}: 契约点名的跑手不存在: {test}")
                elif test not in sides[runtime]["tests"]:
                    problems.append(
                        f"{entry['file']}: 契约把 {test} 记在 {declared_runtime} 这一侧,"
                        f"coverage.json 的 {runtime} 侧没有它"
                    )

    assert not problems, "契约自己的实现声明与 coverage.json 对不上:\n  " + "\n  ".join(problems)


def test_the_registered_surface_does_not_shrink_below_its_floor() -> None:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    floor = data.get("minimum_units")
    assert isinstance(floor, int) and floor > 0, f"{MANIFEST.name} 缺一个正整数 minimum_units"
    total = sum(sum(entry["units"].values()) for entry in _entries().values())
    assert total >= floor, (
        f"登记在册的语义单位总数从 {floor} 掉到了 {total}。"
        "删契约或删语料都必须在同一份改动里改小这个下限,并说明为什么。"
    )
