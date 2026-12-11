import assert from "node:assert/strict";
import test from "node:test";

import { runToolCall } from "@earendil-works/pi-agent-core";

const tool = (name) => ({
  name,
  description: name,
  parameters: { type: "object", properties: {} },
  execute: async () => ({ content: [] }),
});

test("unknown tool回包列出本轮可用工具,并明确再猜无用", async () => {
  const tools = [tool("edit_timeline"), tool("inspect_sequence")];
  const outcome = await runToolCall(
    { id: "call-1", name: "add_audio_to_timeline", arguments: {} },
    { tools, assistantMessage: { content: [] }, context: { tools } },
  );

  assert.equal(outcome.isError, true);
  const text = outcome.result.content.map((part) => part.text ?? "").join("\n");
  assert.match(text, /Tool add_audio_to_timeline not found/);
  assert.match(text, /Use one of: edit_timeline, inspect_sequence/);
  assert.match(text, /Calling it again fails the same way/);
});
