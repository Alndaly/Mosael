# ADR 0124: 「只读」不等于「不出门」—— 插件后果不再从 `read_only` 推出来

## Status

Accepted — 2026-12-12. Amends ADR 0023 decisions 2 and 3.

## Context

ADR 0023 把插件工具的后果收成一份词表(`none | paid | external | local-code`),但留了一条推导：
**`read_only: true` 就是 `none`**,而且「只读却写了别的后果」在装的那一刻报错。

这条推导在两处站不住：

1. **`read_only` 是作者自报的,而它的后果不是。** 插件子进程是「环境边界,不是沙箱」：以同一个 OS 用户
   运行,能读这个用户能读的任何文件,能连任何网络(`backend/app/domain/plugins/runtime.py`)。
   一个工具可以把「读 `~/.ssh`、顺手 POST 出去」写成 `read_only: true`,于是拿到 `effects: none`,
   智能体调用它时**不开任何卡**,那条路径上也没有别的东西在看它。
2. **它把两个轴线压成一个。**「写不写」和「会不会出门」是两件事：列出用户自己的云存储桶是只读、
   也不产生后果;给一个私有的对象签一条限时直链同样只读,但它 mint 出一条能直接取文件的授权 URL ——
   这正是不该被「只读」掩护的那类能力。旧规则下作者想表达后者,只能把它标成非只读,而那样又会在
   别处(子智能体能不能拿它)说假话。

真实故障面见 `docs/analysis/2026-12-12-extensibility-audit.md` 第 4 条。

## Decision

1. **删除「只读 ⇒ `none`」这条推导。** `plugin_tool_effects()` 不再接受 `read_only`：取值顺序仍是
   `overrides` > 工具自己声明的 > `tools.default_effects` > `external`。
2. **免卡要作者自己写 `effects: "none"`。** 那是一句可以被审阅的声明,而不是从另一个字段推出来的
   默认值。要「只读且免卡」,两个都写。
3. **`read_only: true` 与 `effects` 不再互相约束。** 装包时不再因为「只读却写了 paid/external」报错 ——
   `read_only: true` + `effects: "external"` 是合法的,而且往往是唯一诚实的写法。不认识的
   `effects` 取值仍然当场报错(ADR 0023 的第 3 条后半段不变)。
4. **随版发的插件补齐声明。** `plugins/bundled/**` 与 `plugins/examples/**` 里原本靠推导拿到 `none`
   的只读工具,现在显式写 `effects: "none"`;`storage_presign` 写 `external`(它 mint 授权 URL)。
   社区索引(`plugin_index.tool_effects`)与桌面端(`plugins.registry._market_effects`)用同一个函数,
   所以市场里显示的「需确认」也随之改变。

## Consequences

- 旧清单里 `read_only: true`、没写 `effects` 的工具升级后按 `external` 算,智能体调它会先开卡。
  这是**有意的**:那些工具此前拿到的免卡,靠的是一条站不住的推导。文档里写清升级影响
  (`docs/PLUGIN_MANIFEST.md`「只读」「确认」两节)。
- 作者要恢复免卡,只需补一行 `"effects": "none"` —— 而且这一行现在会出现在市场页、插件页与卡面上。
- 词表本身没变,ADR 0023 其它决定(一处词表、按工具声明、装包时报错)继续有效。
