"""提示缓存留多久(ADR 0126 决定 2)。

一段对话每一轮都把同一大段前缀(系统提示、工具定义、此前的消息)再发一遍;供应商的提示缓存让这段前缀
按「缓存读」计价(通常是输入价的一成)。留多久是**按模型**设的一格(`ProviderModel.prompt_cache`),
和「推理模型」「看图」那几格同一个约定：留空 = 自动，跟运行时的缺省走。

取值与 pi-ai 的 `cacheRetention` 一一对应，sidecar 原样转交(见 agent-sidecar/src/pi.ts 的 `streamFnFor`):

- `short`:供应商的短档(Anthropic 五分钟、OpenAI 默认的内存缓存)。自动就是它;
- `long`:长档(Anthropic 一小时、OpenAI `24h`),写入另收费，适合隔很久才回来接着聊的长对话;
- `none`:不缓存，也不带会话路由键 —— 给不认缓存参数、一带就报错的自建端点留的出口。

对不认这些参数的协议，pi 不发，设了也不报错。
"""

from __future__ import annotations

from typing import Literal

PromptCache = Literal["short", "long", "none"]
