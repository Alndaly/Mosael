/** 经能力目录转手的调用,对外报的是实际执行的那个工具和它的参数(capabilityCalls.invokedTool)。 */
import assert from "node:assert/strict";
import path from "node:path";

import { build } from "esbuild";

const root = path.join(import.meta.dirname, "..");
const outfile = path.join(root, "dist", "capability-calls.test.mjs");
await build({
  entryPoints: [path.join(root, "src", "capabilityCalls.ts")],
  outfile,
  bundle: true,
  platform: "node",
  format: "esm",
});
const { invokedTool } = await import(new URL(`file://${outfile}`).href);

// 主智能体经 run_capability、子智能体经 run_read_capability:都换成被点名的工具与它的 arguments。
assert.deepEqual(
  invokedTool("run_capability", { name: " plugin__conn__wf_portrait ", arguments: { steps: 30 } }),
  { name: "plugin__conn__wf_portrait", args: { steps: 30 } },
);
assert.deepEqual(
  invokedTool("run_read_capability", { name: "browser_snapshot", arguments: { tab: 1 } }),
  { name: "browser_snapshot", args: { tab: 1 } },
);
assert.deepEqual(invokedTool("run_capability", { name: "computer_screenshot" }), { name: "computer_screenshot", args: {} },
  "没给 arguments 时就是空参数 —— 执行时也是这么传的");

// 不是转手的调用、转手失败的调用,原样显示。
const plain = { asset_id: "a1" };
assert.deepEqual(invokedTool("analyze_asset", plain), { name: "analyze_asset", args: plain });
assert.deepEqual(invokedTool("capability_search", { name: "explainer_voice" }), { name: "capability_search", args: { name: "explainer_voice" } },
  "按名字查说明不是执行它");
for (const broken of [{}, { name: "  " }, { name: 3 }, null, [], { name: "run_capability", arguments: {} }]) {
  assert.deepEqual(invokedTool("run_capability", broken), { name: "run_capability", args: broken },
    `${JSON.stringify(broken)}:执行时会被拒,如实显示这次失败的转手`);
}

console.log("capability-calls.test.mjs ok");
