# 智能体 Harness 优化验证（2026-12-17）

范围：`docs/design/2026-12-16-agent-harness-optimization.md` 的 Phase 1（系统提示瘦身）与 Phase 2（工具面收缩与契约化）；Phase 3 的视频反馈原语和媒体脚本能力已随 3.0.2 提供，因此本次基线和优化组都包含这些能力。

## 结论

- 两模型完整 15 条用例均为 **15 / 15**，没有通过率回退。
- Kimi:k3 总耗时从 713.3s 降至 594.8s（**-16.6%**）；DeepSeek 从 513.9s 降至 427.0s（**-16.9%**）。
- 确认卡：Kimi 17 → 13（**-23.5%**），DeepSeek 15 → 13（**-13.3%**）。
- 代价：为按需发现隐藏工具，工具调用数上升；DeepSeek 输入 token 显著下降（733,676 → 187,199），Kimi 输入 token 上升（58,716 → 74,539）。后续仍应优化能力发现与短说明。
- 评测发现并修复了两个真实工具契约问题：能力目录内置工具输入详情 500、媒体资产与实体库混淆；修复后受影响用例定向复测均为 0 工具失败。

## 对照数据

同一评测集：15 条创作 / 工作流 / 时间线 / 导出用例，`scripts/agent-eval.py --snapshot`，两个模型。

| 模型 | 组 | 代码 | 通过 | 墙钟(s) | 轮次 | 工具调用 | 工具失败 | 确认卡 | 输入 token | 输出 token |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Kimi:k3 | A 基线 | `0472e2b7a` | 15/15 | 713.3 | 18 | 85 | 0 | 17 | 58,716 | 13,085 |
| Kimi:k3 | B Phase 1 | `5ac299975` | 15/15 | 608.0 | 18 | 100 | 4 | 13 | 88,776 | 12,862 |
| Kimi:k3 | C Phase 2 | `b69859d32` + 修复 | 15/15 | 594.8 | 19 | 90 | 0 | 13 | 74,539 | 10,865 |
| DeepSeek | A 基线 | `0472e2b7a` | 15/15 | 513.9 | 19 | 98 | 1 | 15 | 733,676 | 15,619 |
| DeepSeek | B Phase 1 | — | — | — | — | — | — | — | — | — |
| DeepSeek | C Phase 2 | `b69859d32` + 修复 | 15/15 | 427.0 | 19 | 131 | 5 → 复测 0 | 13 | 187,199 | 17,831 |

说明：

- `C Phase 2` 的完整报告运行在 `b69859d32`；之后 `02d43921c` 和 `5b914b306` 修复了 DeepSeek 报告中的失败用例，定向复测 4 条均为 0 工具失败。Kimi 完整报告本身已为 0 工具失败。
- DeepSeek 的 5 次失败拆分为：`build-workflow` 1 次、`organize-assets` 1 次（能力目录内置工具 `/inputs` 500）；`asset-rename-and-tag` 2 次、`two-turn-tags` 1 次（模型把媒体资产当 entity 调用 `get_entity`）。修复后 4 条用例全部通过且工具失败为 0。
- Phase 1 DeepSeek 没有单独跑全量报告；C 组与最终修复后的定向复测均覆盖了 DeepSeek。

## 评测发现的失败样例

1. `capability_search(name="list_workflow_node_types", input="translate")`
   - 现象：`GET /api/agent/capabilities/{name}/inputs` 返回 500。
   - 根因：输入详情接口只走插件工具查找，内置工具走到 `PluginLookupError` 且路由未捕获。
   - 修复：`capability_inputs` 支持内置工具；路由把缺输入映射为 422、找不到能力映射为 404；sidecar 说明明确 `input` 是参数名而不是值。
   - 复测：`build-workflow`、`organize-assets` 均通过且 0 工具失败。

2. `get_entity(asset_id=...)`
   - 现象：模型在素材打标签任务里调用 `get_entity`，被丢弃未知参数或报“没有这个资产”。
   - 根因：`get_entity` 描述把实体库条目称为 asset；`list_assets` 不返回 `tags`，而 `update_asset_tags` 又要求先读当前 tags。
   - 修复：`list_assets` 返回 `tags`；实体库与媒体资产描述互相明确拒绝误用；`update_asset` / `update_asset_tags` 指向正确工具。
   - 复测：`asset-rename-and-tag`、`two-turn-tags` 均通过且 0 工具失败。

## 配套验证

- 提示长度预算：系统提示模板 890 字符（目标 ≤1,200）；记忆仍有独立上限与截断提示。
- 工具面预算：AI Studio 每轮 28 个常驻内置工具；常驻内置工具定义总长 ≤25,000 字符；常驻内置工具说明 ≤800 字符。
- 能力发现：中文检索（含二元切分）可找到 `convert_video_to_gif`、`edit_workflow`、`host_*` 等隐藏能力。
- 确认协议：阻塞语义只在系统提示说明一次；确认门控由元数据标记；直连 MCP 的轮询协议由确认回包 `message` 说明。
- 回归测试：工具定义预算 / manifest / 确认契约 / 问题卡 / 插件按需与确认 / 文档同步等 112 passed；后续 `test_tool_definitions_budget.py` 40 passed；`ruff`、sidecar typecheck/build/bundle smoke、`scripts/dev-services.sh` 均通过。

## 报告文件

- A 基线 Kimi：`backend/evals/reports/20261216-231437-k3.md`
- A 基线 DeepSeek：`backend/evals/reports/20261216-230207-deepseek-deepseek-v4.1-flash-fast.md`
- B Phase 1 Kimi：`backend/evals/reports/20261216-235512-k3.md`
- C Phase 2 Kimi：`backend/evals/reports/20261217-002531-k3.md`
- C Phase 2 DeepSeek：`backend/evals/reports/20261217-002531-deepseek-deepseek-v4.1-flash-fast.md`
- 修复后定向复测 DeepSeek：`backend/evals/reports/20261217-003948-deepseek-deepseek-v4.1-flash-fast.md`、`backend/evals/reports/20261217-004551-deepseek-deepseek-v4.1-flash-fast.md`

## 未完成 / 风险

- 修复后没有再把两模型完整 15 条各跑一遍；当前结论基于完整 C 报告 + 受影响 4 条定向复测。
- 隐藏工具需要 `capability_search` / `run_capability`，DeepSeek 工具调用次数明显上升（98 → 131）。后续可继续优化能力目录排序、短说明和常用工具常驻策略。
- 3.1.0 已于 2026-12-17 发布，版本号、官网更新文案、打包与公证验收见 [2026-12-17-release-3.1.0.md](2026-12-17-release-3.1.0.md)。
