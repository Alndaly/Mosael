/** 工具前后的 hooks(ADR 0126 决定 4):没有就不发请求;before_tool 能拦;after_tool 只报不改;转手的报真名;后端出岔子不拦。 */
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

import { build } from "esbuild";

const outdir = path.join(import.meta.dirname, "..", "dist");
mkdirSync(outdir, { recursive: true });
const outfile = path.join(outdir, "tool-hooks.test.mjs");
await build({
  entryPoints: [path.join(import.meta.dirname, "..", "src", "hooks.ts")],
  outfile, format: "esm", bundle: true, platform: "node", packages: "external",
});
const { HOOK_RESULT_CHARS, calledTool, withToolHooks } = await import(pathToFileURL(outfile).href);

const textResult = (text) => ({ content: [{ type: "text", text }], details: {} });
const tool = (name, execute = async () => textResult("done")) => ({ name, label: name, description: name, parameters: {}, execute });
const recorder = (verdict = { blocked: false }) => {
  const calls = [];
  const fire = async (body) => {
    calls.push(body);
    return typeof verdict === "function" ? verdict(body) : verdict;
  };
  return { calls, fire };
};

test("这一轮没有工具时刻的 hook:原样返回,一个请求都不发", async () => {
  const { calls, fire } = recorder();
  const tools = [tool("host_edit_file")];
  assert.equal(withToolHooks(tools, new Set(), fire), tools);
  assert.equal(calls.length, 0);
});

test("before_tool 拦下:工具不执行,这次调用以后端给的那句话报错", async () => {
  let ran = false;
  const { fire } = recorder({ blocked: true, reason: "The hook “lint” blocked this tool call: no edits to main" });
  const [wrapped] = withToolHooks([tool("host_edit_file", async () => { ran = true; return textResult("x"); })], new Set(["before_tool"]), fire);
  await assert.rejects(wrapped.execute("call-1", { path: "a.py" }), /no edits to main/);
  assert.equal(ran, false);
});

test("before_tool 放行、after_tool 报原样结果,结果本身不改", async () => {
  const { calls, fire } = recorder();
  const [wrapped] = withToolHooks([tool("host_edit_file")], new Set(["before_tool", "after_tool"]), fire);
  const result = await wrapped.execute("call-2", { path: "a.py" });
  assert.deepEqual(result, textResult("done"));
  assert.deepEqual(calls.map((call) => call.moment), ["before_tool", "after_tool"]);
  assert.deepEqual(calls[0], { moment: "before_tool", tool_name: "host_edit_file", tool_call_id: "call-2", tool_input: { path: "a.py" } });
  assert.equal(calls[1].tool_response, "done");
});

test("工具失败时 after_tool 照样报(tool_failed),错误原样抛回", async () => {
  const { calls, fire } = recorder();
  const [wrapped] = withToolHooks([tool("host_run_command", async () => { throw new Error("boom"); })], new Set(["after_tool"]), fire);
  await assert.rejects(wrapped.execute("call-3", {}), /boom/);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].tool_failed, true);
  assert.match(calls[0].tool_response, /boom/);
});

test("经 run_capability 转手:报的是真正被调的工具名和它的参数", async () => {
  assert.deepEqual(calledTool("run_capability", { name: "plugin__x__y", arguments: { a: 1 } }), { name: "plugin__x__y", input: { a: 1 } });
  assert.deepEqual(calledTool("host_grep", { pattern: "x" }), { name: "host_grep", input: { pattern: "x" } });
  const { calls, fire } = recorder();
  const [wrapped] = withToolHooks([tool("run_capability")], new Set(["before_tool"]), fire);
  await wrapped.execute("call-4", { name: "plugin__x__y", arguments: { a: 1 } });
  assert.equal(calls[0].tool_name, "plugin__x__y");
  assert.deepEqual(calls[0].tool_input, { a: 1 });
});

test("问后端失败不拦:工具照常执行", async () => {
  const fire = async () => { throw new Error("backend restarting"); };
  const [wrapped] = withToolHooks([tool("host_edit_file")], new Set(["before_tool", "after_tool"]), fire);
  assert.deepEqual(await wrapped.execute("call-5", {}), textResult("done"));
});

test("交给 after_tool 的结果有上限", async () => {
  const { calls, fire } = recorder();
  const long = "x".repeat(HOOK_RESULT_CHARS + 50);
  const [wrapped] = withToolHooks([tool("host_read_file", async () => textResult(long))], new Set(["after_tool"]), fire);
  await wrapped.execute("call-6", {});
  assert.ok(calls[0].tool_response.length <= HOOK_RESULT_CHARS + 2);
});
