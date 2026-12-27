"""使用 Chat Completions 的连接。能力按已接入的协议声明，不按厂商全部产品推断。

端点及官方资料见 docs/validation/2026-12-28-provider-coverage.md。
不预填随时可能下线的模型。没有确认目录协议的服务让用户输入自己的模型或部署名。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ChatEndpoint:
    vendor: str
    label: str
    url: str
    speech: bool = False
    manual_models: bool = False
    local: bool = False
    endpoint_hint: str = ""
    model_hint: str = ""


CHAT_ENDPOINTS = (
    ChatEndpoint("siliconflow", "硅基流动 (SiliconFlow)", "https://api.siliconflow.cn/v1", speech=True),
    ChatEndpoint("zhipu", "智谱开放平台 (GLM)", "https://open.bigmodel.cn/api/paas/v4", manual_models=True),
    ChatEndpoint("zai", "Z.ai (GLM)", "https://api.z.ai/api/paas/v4", manual_models=True),
    ChatEndpoint("baidu", "百度智能云千帆 (Qianfan)", "https://qianfan.baidubce.com/v2"),
    ChatEndpoint("hunyuan", "腾讯混元 (TokenHub)", "https://tokenhub.tencentmaas.com/v1", manual_models=True),
    ChatEndpoint("stepfun", "阶跃星辰 (StepFun)", "https://api.stepfun.com/v1"),
    ChatEndpoint("modelscope", "魔搭 (ModelScope)", "https://api-inference.modelscope.cn/v1"),
    ChatEndpoint("iflytek", "讯飞星火 (Spark X2)", "https://spark-api-open.xf-yun.com/x2", manual_models=True),
    ChatEndpoint("baichuan", "百川智能 (Baichuan)", "https://api.baichuan-ai.com/v1", manual_models=True),
    ChatEndpoint("groq", "Groq", "https://api.groq.com/openai/v1"),
    ChatEndpoint("mistral", "Mistral AI", "https://api.mistral.ai/openai/v1", manual_models=True),
    ChatEndpoint("together", "Together AI", "https://api.together.ai/v1"),
    ChatEndpoint("fireworks", "Fireworks AI", "https://api.fireworks.ai/inference/v1"),
    ChatEndpoint("cerebras", "Cerebras", "https://api.cerebras.ai/v1"),
    ChatEndpoint("nvidia", "NVIDIA NIM", "https://integrate.api.nvidia.com/v1"),
    ChatEndpoint("deepinfra", "DeepInfra", "https://api.deepinfra.com/v1/openai"),
    ChatEndpoint("cohere", "Cohere", "https://api.cohere.ai/compatibility/v1", manual_models=True),
    ChatEndpoint("huggingface", "Hugging Face Inference Providers", "https://router.huggingface.co/v1"),
    ChatEndpoint("sambanova", "SambaNova", "https://api.sambanova.ai/v1"),
    ChatEndpoint("nebius", "Nebius Token Factory", "https://api.tokenfactory.nebius.com/v1"),
    ChatEndpoint("vercel", "Vercel AI Gateway", "https://ai-gateway.vercel.sh/v1"),
    ChatEndpoint(
        "azure-openai",
        "Azure OpenAI",
        "",
        manual_models=True,
        endpoint_hint="https://<resource>.openai.azure.com/openai/v1",
        model_hint="填写 Azure 部署名称。",
    ),
    ChatEndpoint(
        "cloudflare",
        "Cloudflare Workers AI",
        "",
        manual_models=True,
        endpoint_hint="https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/v1",
    ),
    ChatEndpoint("ollama", "Ollama", "http://127.0.0.1:11434/v1", local=True),
    ChatEndpoint("lmstudio", "LM Studio", "http://127.0.0.1:1234/v1", local=True),
    ChatEndpoint("vllm", "vLLM", "http://127.0.0.1:8000/v1", local=True),
)
