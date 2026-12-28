// 走 pi 的真实 Provider。Google 在 fetch 层取证，Bedrock 的 SDK 使用自己的 HTTP/2，请求在 send 边界截下。
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";
import { build } from "esbuild";

const outfile = path.join(import.meta.dirname, "..", "dist", "pi.native-cloud-wire.mjs");
await build({
  entryPoints: [path.join(import.meta.dirname, "..", "src", "pi.ts")],
  outfile, format: "esm", platform: "node", bundle: true, packages: "external", ignoreAnnotations: true,
});
const { buildApiKeyModels, buildSubscriptionModels, runGatewayCompletion } = await import(pathToFileURL(outfile).href);
const aws = createRequire(import.meta.resolve("@earendil-works/pi-ai"))("@aws-sdk/client-bedrock-runtime");
const vertex = { piProvider: "google-vertex", baseUrl: "https://aiplatform.googleapis.com", apiKey: "vertex-express-key" };
const bedrock = {
  piProvider: "amazon-bedrock", baseUrl: "https://bedrock-runtime.us-west-2.amazonaws.com", apiKey: "bedrock-bearer",
};
function gateway(provider, model) {
  return runGatewayCompletion({
    systemPrompt: "Only reply with the title", prompt: "Name this clip", provider, model,
    apiBase: "http://127.0.0.1:1", token: "", options: { maxTokens: 256 },
  });
}

test("Bedrock 按连接的区域、模型和 Bearer Key 发出 ConverseStream", async (t) => {
  let request;
  t.mock.method(aws.BedrockRuntimeClient.prototype, "send", async function (command) {
    assert.ok(command instanceof aws.ConverseStreamCommand);
    request = { input: command.input, token: await this.config.token(), region: await this.config.region() };
    return {
      $metadata: { httpStatusCode: 200 },
      stream: [
        { messageStart: { role: "assistant" } },
        { contentBlockDelta: { contentBlockIndex: 0, delta: { text: "Sunrise" } } },
        { contentBlockStop: { contentBlockIndex: 0 } },
        { messageStop: { stopReason: "end_turn" } },
      ],
    };
  });
  const model = "us.anthropic.claude-sonnet-4-6";
  const answer = await gateway(bedrock, model);
  assert.equal(answer.text, "Sunrise", answer.errorMessage);
  assert.equal(request.token.token, bedrock.apiKey);
  assert.equal(request.region, "us-west-2");
  assert.equal(request.input.modelId, model);
  assert.equal(request.input.messages[0].content[0].text, "Name this clip");
  assert.equal(request.input.inferenceConfig.maxTokens, 256);
});

test("Vertex Express 走全局 Gemini 流式接口并透传个人密钥", async (t) => {
  let request;
  t.mock.method(globalThis, "fetch", async (url, init) => {
    request = new Request(url, init);
    const message = { candidates: [{ content: { role: "model", parts: [{ text: "Sunset" }] }, finishReason: "STOP" }] };
    return new Response("data: " + JSON.stringify(message) + "\n\n", { headers: { "Content-Type": "text/event-stream" } });
  });
  const answer = await gateway(vertex, "gemini-2.5-pro");
  assert.equal(answer.text, "Sunset", answer.errorMessage);
  const url = new URL(request.url);
  assert.equal(url.origin, vertex.baseUrl);
  assert.match(url.pathname, /^\/v1(?:beta1)?\/publishers\/google\/models\/gemini-2\.5-pro:streamGenerateContent$/);
  assert.equal(request.headers.get("x-goog-api-key"), vertex.apiKey);
  assert.equal(request.headers.get("authorization"), null);
  const body = await request.json();
  assert.equal(body.contents[0].parts[0].text, "Name this clip");
  assert.equal(body.generationConfig.thinkingConfig, undefined);
});

test("拒绝回退至系统凭证、跨区域 ARN 及替换官方服务地址", async () => {
  for (const profile of [vertex, bedrock]) {
    await assert.rejects(buildSubscriptionModels(profile.piProvider, "m", undefined), /API Key/);
    for (const apiKey of [" ", "gcp-vertex-credentials", "<placeholder>"]) {
      await assert.rejects(buildApiKeyModels(profile.piProvider, "m", { ...profile, apiKey }), /API Key/);
    }
    await assert.rejects(buildApiKeyModels(profile.piProvider, "m", { ...profile, baseUrl: "https://other.invalid" }));
  }
  const arn = "arn:aws:bedrock:us-east-1:111111111111:inference-profile/test";
  await assert.rejects(buildApiKeyModels(bedrock.piProvider, arn, bedrock), /区域/);
});
