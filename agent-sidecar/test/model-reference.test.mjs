// 后端的模型参考表(backend/app/ai/model_reference.json)由这个 sidecar 依赖的 pi 目录生成(ADR 0123)。
// 升级 @earendil-works/pi-ai 而没重跑生成脚本，这里会红:运行时与设置页对「能不能看图」的判断就会落后于目录。
import { execFileSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
execFileSync(process.execPath, [join(root, "scripts", "sync-model-reference.mjs"), "--check"], { stdio: "inherit" });
console.log("ok - model_reference.json 与 pi 目录一致");
