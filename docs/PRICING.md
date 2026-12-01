# MosaelCloud 积分与订阅定价

> 2026-12-01 调整后的运营价目。积分不是现金，不能提现；这里只定义「一个积分在各类能力上代表多少用量」。

## 结论

- **1 积分 ≈ ¥0.01 零售价值**。订阅档位按整月积分发放，年付是 10 个月价格买 12 个月额度。
- 图片按张、视频按秒、音乐按秒、文本按千 token 计费；不同模型可以使用不同积分单价。
- 以 30% 利用率、5090 满载成本约 ¥5/小时、5080 约 ¥4/小时估算，调整后的价目在最坏情况（用户把积分全部用在最贵的视频上）仍保留约 30–50% 毛利；文本和音乐毛利更高。
- 影像类不再统一 1 积分：Turbo 图 3 积分，常规图 4 积分；H3 视频 12 积分/秒；音乐 1 积分/秒。

## 旧价目的问题

调整前生产库：

| 套餐 | 月积分 | 价格 | 积分单价 |
|---|---:|---:|---:|
| Mosael Pro | 1000 | ¥39.90 | ¥0.0399 |

模型几乎全部 1 积分/单位：

| 能力 | 旧价 |
|---|---:|
| 图片 | 1 积分/张 |
| MiniMax H3 视频 | 1 积分/秒 |
| MiniMax Music 3 | 1 积分/秒 |
| DeepSeek V4.1 Flash | 2 积分/1k 输入、10 积分/1k 输出 |

问题：

1. **图片接近成本线。** 实测 Qwen Turbo / Krea2 Turbo 单张约 18–22 秒；按 5080 满载约 ¥4/小时，单张 GPU 成本约 ¥0.022–0.025。1 积分 = ¥0.0399 时毛利很薄。
2. **视频明显低于成本。** H3 5 秒成片在 5090 上按 2–4 分钟保守估算，单条 GPU 成本约 ¥0.17–0.33；旧价 5 积分 = ¥0.20，几乎不覆盖 4 分钟以上的情况。
3. **音乐和文本又明显高于成本。** Music 3 一段 8 秒音频实测约 13 秒 GPU，120 秒成曲预计 1–3 分钟，成本约 ¥0.1–0.25；旧价 120 积分 = ¥4.79。DeepSeek 官方 Flash 高峰价约 $0.30/M 输入、$1.20/M 输出（约 ¥2.1 / ¥8.6 每百万），旧价折合 ¥80 / ¥400 每百万，分别是 38 倍 / 46 倍。
4. **单位粒度不够。** 所有能力都 1 积分起，无法给文本、音乐定出便宜且不亏本的价格。

## 成本假设

不是精确财务核算，是定价下限的保守估计：

- RTX 5090 整机（硬件折旧 + 电力）按每月约 ¥1,100 固定成本，30% 利用率折合约 **¥5/GPU 小时**。
- RTX 5080 整机按每月约 ¥800，30% 利用率折合约 **¥4/GPU 小时**。
- 实测/估算单次 GPU 时间：
  - Qwen Turbo / Krea2 Turbo 单张：约 20 秒。
  - Music 3：8 秒音频约 13 秒；120 秒按 1–3 分钟估。
  - H3 5 秒 480p：按 2–4 分钟保守估；当前 5090 的本地模型读取失败，未拿到稳定基准，因此按更贵的区间定价。
- DeepSeek V4.1 Flash：官方高峰约 $0.30/M 输入、$1.20/M 输出；按 ¥7.1/$ 折合约 ¥2.1 / ¥8.6 每百万 token。

真实成本会随 GPU 利用率、电价、模型量化和并发变化；这份价目把“最贵情况不亏”放在“绝对便宜”之前。

## 新订阅

所有套餐积分按月发放；年付套餐也是每月发一次，不是一次性发全年。积分每批 60 天有效。

| Slug | 名称 | 周期 | 每月积分 | 价格 | 折合积分单价 |
|---|---|---|---:|---:|---:|
| `lite` | Mosael Lite | 月 | 1,800 | ¥19.90 | ¥0.0111 |
| `pro` | Mosael Pro | 月 | 4,000 | ¥39.90 | ¥0.0100 |
| `studio` | Mosael Studio | 月 | 11,000 | ¥99.00 | ¥0.0090 |
| `pro-year` | Mosael Pro 年付 | 年 | 4,000 | ¥399.00 | ¥0.0083 |
| `studio-year` | Mosael Studio 年付 | 年 | 11,000 | ¥999.00 | ¥0.0076 |

年付实际支付 10 个月价格，获得 12 个月额度。

## 新积分单价

| 能力 | 积分 | 折合现金（按 Pro 档） |
|---|---:|---:|
| Turbo 文生图（Qwen Turbo / Krea2 Turbo / Z-Image Turbo） | 3 / 张 | ≈ ¥0.03 |
| 常规文生图 / 图像编辑（FLUX.3、MOSS、Qwen 2.1、旧 Krea2） | 4 / 张 | ≈ ¥0.04 |
| MiniMax H3 文生视频 / 图生视频 | 12 / 秒 | 5 秒 ≈ ¥0.60 |
| MiniMax Music 3 | 1 / 秒 | 120 秒 ≈ ¥1.20 |
| DeepSeek V4.1 Flash | 1 / 1k 输入，3 / 1k 输出 | ¥10 / ¥30 每百万 token |

保留 `second` / `image` 计量单位，预占仍按任务声明的秒数或张数；结算按实际用量。

## 各档能买到多少

按 Pro 档 ¥0.00998/积分计算，单月额度的大致上限：

| 套餐 | Turbo 图 | 常规图 | H3 5 秒 | Music 120 秒 | 文本输入 | 文本输出 |
|---|---:|---:|---:|---:|---:|---:|
| Lite 1,800 | 600 | 450 | 30 | 15 | 1.8M | 0.6M |
| Pro 4,000 | 1,333 | 1,000 | 66 | 33 | 4.0M | 1.33M |
| Studio 11,000 | 3,666 | 2,750 | 183 | 91 | 11M | 3.67M |

年付套餐每月额度与对应月付相同，只是总周期为 12 个月。

## 毛利边界

按上面的保守 GPU 成本：

- 图片：3 积分 ≈ ¥0.03，单张成本约 ¥0.022–0.028，毛利约 7–27%；4 积分约 ¥0.04，毛利约 30–45%。
- H3 5 秒：60 积分 ≈ ¥0.60，成本约 ¥0.17–0.33，毛利约 45–72%。
- Music 120 秒：120 积分 ≈ ¥1.20，成本约 ¥0.1–0.25，毛利约 79–92%。
- 文本：输入 1 积分/1k ≈ ¥10/M，输出 3 积分/1k ≈ ¥30/M；相对官方价仍有约 70–80% 毛利。

图片毛利最薄，但它是最常用的入口；真正拉高毛利的是音乐、文本和视频的长尾。若后续 5080/5090 利用率长期低于 20%，应优先上调图片和视频，而不是继续加赠积分。

## 运营命令

套餐：

```bash
uv run python -m cloud.cli plan-set --slug lite --name "Mosael Lite" --period month \
  --monthly-credits 1800 --credit-ttl-days 60 --price 19.90
uv run python -m cloud.cli plan-set --slug pro --name "Mosael Pro" --period month \
  --monthly-credits 4000 --credit-ttl-days 60 --price 39.90
uv run python -m cloud.cli plan-set --slug studio --name "Mosael Studio" --period month \
  --monthly-credits 11000 --credit-ttl-days 60 --price 99.00
uv run python -m cloud.cli plan-set --slug pro-year --name "Mosael Pro 年付" --period year \
  --monthly-credits 4000 --credit-ttl-days 60 --price 399.00
uv run python -m cloud.cli plan-set --slug studio-year --name "Mosael Studio 年付" --period year \
  --monthly-credits 11000 --credit-ttl-days 60 --price 999.00
```

模型积分价走 `CloudModelPrice` / `CloudModelPriceComponent`：每次调价新增一条带 `effective_from` 的价格记录，不覆盖历史价。管理台「模型 → 价格记录」可以查历史。

## 待观察

- H3 5 秒的真实 GPU 时间还没有稳定基准（当前 5090 本地模型读取报 `hostbuf_file_reader_read failed`）；拿到基准后应重新核对 12 积分/秒。
- 如果之后增加 720p / 更长视频，按时长线性计费不够，需要按分辨率或 GPU 秒单独定价。
- 这里没有计入支付渠道费率（约 0.6%）、退款、对象存储和带宽；这些应从毛利里另扣，不能把上面的毛利当成净利。

## 本地 Command Code 网关模型

供应商 `Deepseek` 指向 Tailscale 上的 Magpie 网关 `http://100.106.108.108:3425`，使用 OpenAI 兼容接口。2026-12-01 补充的代表模型：

| 模型 | 上游 ID | 积分/1k 输入 | 积分/1k 输出 | 最大输出 |
|---|---|---:|---:|---:|
| Cheap First · 自动路由 | `group/cheap-first` | 1 | 2 | 32,768 |
| Claude Sonnet 5.5 | `commandcode/claude-sonnet-5-5` | 4 | 20 | 128,000 |
| GPT-6.2 Astra | `commandcode/gpt-6.2-astra` | 16 | 80 | 128,000 |
| Gemini 4 Neon | `commandcode/google/gemini-4-neon` | 6 | 30 | 65,536 |
| Qwen 4 Max | `commandcode/Qwen/Qwen4-Max` | 3 | 9 | 131,072 |
| Kimi K3.1 Pro | `commandcode/moonshotai/Kimi-K3.1-Pro` | 4 | 20 | 131,072 |
| DeepSeek V4.1 Flash Fast | `commandcode/deepseek/deepseek-v4.1-flash-fast` | 1 | 3 | 8,192 |

定价按网关报价折算后留约 2.8 倍零售倍率；`DeepSeek V4.1 Flash Fast` 复用现有模型，只补了本地网关通道（优先级 1，外部 Command Code 通道仍优先）。

网关 `/v1/models` 实际返回 106 个模型，这里没有全量上架：快照、路由副本和同厂多版本会让模型选择器失去可用性。需要新增时按上面的方式补模型、价格和通道。
