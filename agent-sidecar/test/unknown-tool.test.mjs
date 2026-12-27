import assert from "node:assert/strict";
import test from "node:test";

import { runToolCall } from "@earendil-works/pi-agent-core";

import { missingToolErrorFor } from "../src/capabilityCalls.ts";

const tool = (name) => ({
  name,
  description: name,
  parameters: { type: "object", properties: {} },
  execute: async () => ({ content: [] }),
});

async function missingToolResult(names) {
  const tools = names.map(tool);
  const outcome = await runToolCall(
    { id: "call-1", name: "add_audio_to_timeline", arguments: {} },
    { tools, assistantMessage: { content: [] }, context: { tools }, missingToolError: missingToolErrorFor(tools) },
  );
  assert.equal(outcome.isError, true);
  return outcome.result.content.map((part) => part.text ?? "").join("\n");
}

test("unknown tool 回包列出本轮可用工具，并明确再猜无用", async () => {
  const text = await missingToolResult(["edit_timeline", "inspect_sequence"]);
  assert.match(text, /Tool add_audio_to_timeline not found/);
  assert.match(text, /Use one of: edit_timeline, inspect_sequence/);
  assert.match(text, /Calling it again fails the same way/);
});

test("没有工具时不推荐其他轮次的工具", async () => {
  const text = await missingToolResult([]);
  assert.match(text, /No tools are available in this turn/);
  assert.doesNotMatch(text, /edit_timeline|capability_search/);
});

test("长工具清单截断，仅当本轮可搜索时才提示搜索能力", async () => {
  const names = Array.from({ length: 81 }, (_, i) => `inspect_${i}`);
  const limited = await missingToolResult(names);
  assert.match(limited, /inspect_79, … \(1 more\)/);
  assert.doesNotMatch(limited, /inspect_80|capability_search/);
  const full = await missingToolResult([...names, "capability_search"]);
  assert.match(full, /2 more; call capability_search/);
});
