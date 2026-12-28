/** 仅为有官方入口的 API Key 字段显示外链。端点可由用户自定义，不能从端点推算密钥页。 */
const keyPages = new Map([
  ["alibaba", "https://bailian.console.aliyun.com/?tab=model#/api-key"],
  ["anthropic", "https://platform.claude.com/keys/api-keys"],
  ["baidu", "https://console.bce.baidu.com/qianfan/ais/console/apiKey"],
  ["bfl", "https://dashboard.bfl.ai/keys"],
  ["bytedance", "https://ark.volcengine.com/region:cn-beijing/apiKey"],
  ["cloudflare", "https://dash.cloudflare.com/profile/api-tokens"],
  ["cohere", "https://dashboard.cohere.com/api-keys"],
  ["deepinfra", "https://deepinfra.com/dash/keys"],
  ["deepseek", "https://platform.deepseek.com/api_keys"],
  ["elevenlabs", "https://elevenlabs.io/app/developers/api-keys"],
  ["evolink", "https://evolink.ai/dashboard/keys"],
  ["fal", "https://fal.ai/dashboard/keys"],
  ["fireworks", "https://app.fireworks.ai/settings/users/api-keys"],
  ["google", "https://aistudio.google.com/app/apikey"],
  ["google-vertex", "https://console.cloud.google.com/agent-platform/api-keys"],
  ["groq", "https://console.groq.com/keys"],
  ["hedra", "https://www.hedra.com/develop/api-keys"],
  ["huggingface", "https://huggingface.co/settings/tokens"],
  ["hunyuan", "https://console.cloud.tencent.com/tokenhub/apikey?regionId=1"],
  ["minimax", "https://platform.minimax.cn/console/keys"],
  ["mistral", "https://console.mistral.ai/api-keys"],
  ["modelscope", "https://modelscope.cn/my/myaccesstoken"],
  ["moonshot", "https://platform.moonshot.cn/console/api-keys"],
  ["nebius", "https://tokenfactory.nebius.com/settings/api-keys"],
  ["nvidia", "https://build.nvidia.com/settings/api-keys"],
  ["openai", "https://platform.openai.com/api-keys"],
  ["openrouter", "https://openrouter.ai/settings/keys"],
  ["replicate", "https://replicate.com/account/api-tokens"],
  ["sambanova", "https://cloud.sambanova.ai/apis"],
  ["siliconflow", "https://cloud.siliconflow.cn/account/ak"],
  ["stability", "https://platform.stability.ai/account/keys"],
  ["stepfun", "https://platform.stepfun.com/interface-key"],
  ["together", "https://api.together.ai/settings/projects/~current/api-keys"],
  ["vercel", "https://vercel.com/d?title=AI+Gateway+API+Keys&to=%2F%5Bteam%5D%2F~%2Fai-gateway%2Fapi-keys"],
  ["zai", "https://z.ai/manage-apikey/apikey-list"],
  ["zhipu", "https://bigmodel.cn/usercenter/proj-mgmt/apikeys"],
]);

// 需要先选择资源、项目或服务的入口只标为控制台。
const consoles = new Map([
  ["amazon-bedrock", "https://console.aws.amazon.com/bedrock"],
  ["azure-openai", "https://portal.azure.com/"],
  ["baichuan", "https://platform.baichuan-ai.com/"],
  ["cerebras", "https://cloud.cerebras.ai/platform"],
  ["heygen", "https://app.heygen.com/developers"],
  ["iflytek", "https://console.xfyun.cn/services/cbm"],
  ["kuaishou", "https://klingai.com/"],
  ["volcano", "https://console.volcengine.com/speech/service"],
  ["volcano-podcast", "https://console.volcengine.com/speech/service"],
  ["xai", "https://console.x.ai/"],
]);

export function providerKeyLink(vendor: string) {
  const keyPage = keyPages.get(vendor);
  if (keyPage) return { url: keyPage, label: "providerGetKey" as const };
  const consoleUrl = consoles.get(vendor);
  return consoleUrl ? { url: consoleUrl, label: "providerOpenConsole" as const } : null;
}
