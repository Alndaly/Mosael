/**
 * 按需工具:浏览器不进主工具表,由 capability_search 找到、run_capability 执行。
 * 这样才能把几十个定义从每轮上下文里拿出去,同时需要时又够得着。
 * Computer Use 收成三个工具之后常驻主表(ADR 0123),不再按需。
 */
import assert from "node:assert/strict";
import http from "node:http";
import path from "node:path";

import { build } from "esbuild";

const root = path.join(import.meta.dirname, "..");
const outfile = path.join(root, "dist", "on-demand-tools.test.mjs");
await build({
  entryPoints: [path.join(root, "src", "tools.ts")],
  outfile,
  bundle: true,
  platform: "node",
  format: "esm",
  external: ["@earendil-works/pi-agent-core"],
});
const { buildAllTools } = await import(new URL(`file://${outfile}`).href);

const MANIFEST = [
  { name: "list_projects", description: "列项目", parameters: { type: "object", properties: {} }, read_only: true },
  { name: "browser_open", description: "打开浏览器页面", parameters: { type: "object", properties: { url: { type: "string" } } }, read_only: true, on_demand: true },
  { name: "browser_read", description: "读浏览器页面", parameters: { type: "object", properties: {} }, read_only: true, on_demand: true },
  { name: "browser_click", description: "点击浏览器页面", parameters: { type: "object", properties: {} }, read_only: false, on_demand: true },
  { name: "computer_act", description: "在一帧上做几步", parameters: { type: "object", properties: {} }, read_only: false },
];

const bodies = {};
const server = http.createServer((req, res) => {
  const json = (body) => {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify(body));
  };
  if (req.url === "/api/agent/tools") return json(MANIFEST);
  if (req.url?.startsWith("/api/agent/capabilities")) {
    const url = new URL(req.url, "http://x");
    const detail = url.pathname.split("/").pop();
    if (detail && detail !== "capabilities") {
      const spec = MANIFEST.find((one) => one.name === detail);
      if (spec) return json(spec);
      res.writeHead(404); res.end("{}"); return;
    }
    const query = (url.searchParams.get("query") || "").toLowerCase();
    const cards = MANIFEST
      .filter((one) => one.name.startsWith("browser_"))
      .filter((one) => !query || (query === "点击" ? one.name === "browser_click" : `${one.name} ${one.description}`.toLowerCase().includes(query)))
      .map((one) => ({ name: one.name, summary: one.description, source: "builtin", exposed: false, read_only: !!one.read_only }));
    return json(cards);
  }
  if (req.method === "POST" && req.url?.startsWith("/api/agent/tools/")) {
    let raw = "";
    req.on("data", (chunk) => (raw += chunk));
    req.on("end", () => {
      const name = req.url.slice("/api/agent/tools/".length);
      bodies[name] = JSON.parse(raw);
      json({ result: { name, ok: true }, ...(name === "browser_read" ? { warning: "Ignored unsupported arguments: bogus" } : {}) });
    });
    return;
  }
  res.writeHead(404);
  res.end("{}");
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const base = `http://127.0.0.1:${server.address().port}`;

try {
  const tools = await buildAllTools(base, "t", "w1");
  const names = new Set(tools.map((one) => one.name));

  assert(names.has("list_projects"), "普通工具仍直接可见");
  assert(names.has("capability_search") && names.has("run_capability") && names.has("run_read_capability"), "按需入口必须在");
  assert(!names.has("browser_open") && !names.has("browser_click"), "按需族不该进主工具表");
  assert(names.has("computer_act"), "Computer Use 常驻主工具表(ADR 0123)");

  const search = tools.find((one) => one.name === "capability_search");
  const found = JSON.parse((await search.execute("c1", { query: "browser" })).content[0].text);
  assert.deepEqual(found.tools.map((one) => one.name), ["browser_open", "browser_read", "browser_click"]);

  const detail = JSON.parse((await search.execute("c1d", { name: "browser_open" })).content[0].text);
  assert.equal(detail.tool.parameters.properties.url.type, "string");

  const cn = JSON.parse((await search.execute("c1b", { query: "点击" })).content[0].text);
  assert(cn.tools.some((one) => one.name === "browser_click"), "中文检索词也要能找到按需工具");

  const run = tools.find((one) => one.name === "run_capability");
  const result = await run.execute("c2", { name: "browser_open", arguments: { url: "https://example.com" } });
  assert.deepEqual(JSON.parse(result.content[0].text), { name: "browser_open", ok: true });
  assert.deepEqual(bodies.browser_open.arguments, { url: "https://example.com" });
  assert.equal(bodies.browser_open.tool_call_id, "c2");

  const read = tools.find((one) => one.name === "run_read_capability");
  const readResult = await read.execute("c3", { name: "browser_read", arguments: {} });
  assert.deepEqual(JSON.parse(readResult.content[0].text), { name: "browser_read", ok: true });
  assert(readResult.content.some((block) => block.type === "text" && block.text.includes("Ignored unsupported arguments: bogus")));
  await assert.rejects(
    () => read.execute("c4", { name: "browser_click", arguments: {} }),
    /not read-only/,
  );
  console.log("on-demand-tools: ok");
} finally {
  server.close();
}
