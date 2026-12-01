import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

const ROOT = path.resolve(import.meta.dirname, "..");
const read = (relative) => fs.readFileSync(path.join(ROOT, relative), "utf8");
const consoleSource = read("src/components/admin/admin-console.tsx");
const messages = read("src/i18n/messages.ts");

/**
 * 套餐列表和表单都按元展示，提交时再转回 `price_cents`；
 * 管理员不应该在同一个页面里先看到 `¥39.90`，再被要求输入 `3990`。
 */
test("套餐列表和表单都按元输入", () => {
  assert.match(consoleSource, /cents \/ 100/, "列表价格没有把分换算成元");
  assert.match(consoleSource, /<TableHead>\{copy\.price\}<\/TableHead>/, "套餐列表表头不对");
  assert.match(consoleSource, /<Field label=\{copy\.priceYuan\}>/, "表单没有标明输入单位是元");
  assert.match(consoleSource, /Math\.round\(Number\(price\) \* 100\)/, "提交时没有把元转回分");
  assert.match(messages, /price: "价格"/, "中文缺少列表价格文案");
  assert.match(messages, /priceYuan: "价格（元）"/, "中文表单价格文案错了");
  assert.match(messages, /price: "Price"/, "英文缺少列表价格文案");
  assert.match(messages, /priceYuan: "Price \(CNY\)"/, "英文表单价格文案错了");
});
