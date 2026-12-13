/**
 * 契约的**字段层**:`protocol.ts` 里每一帧(以及帧里每个对象字段的子字段)的字段集合,
 * 必须和 `contracts/sidecar-protocol.json` 的 `frames` / `nested_frames` 完全相等(名字与顺序都算)。
 *
 * 只守名字是不够的:名字对齐之后负载照样会漂 —— `aborted` 曾经只回一个 turnId,`error` 少了
 * compaction,而这两种帧的名字一直都对。嵌套字段同理:`provider.vendor` 藏在对象里,
 * 顶层的名字 `provider` 一直有人读,它自己是死字段却没人看得出来。
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const HERE = dirname(fileURLToPath(import.meta.url));
const CONTRACT = JSON.parse(readFileSync(join(HERE, "..", "..", "contracts", "sidecar-protocol.json"), "utf8"));

/** 注释不参与结构切分(Event 联合里夹着 `//:` 行注释与 `/** … *\/` 块注释)。 */
const SOURCE = readFileSync(join(HERE, "..", "src", "protocol.ts"), "utf8")
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/^\s*\/\/.*$/gm, "");

const PI = readFileSync(join(HERE, "..", "src", "pi.ts"), "utf8");

/** TS 里不是对象、也没有子字段可列的类型。 */
const SCALARS = new Set([
  "string", "number", "boolean", "unknown", "any", "never", "object", "void", "null", "undefined", "true", "false", "bigint", "symbol",
]);

/** 按分隔符切,但只在最外层切 —— 内层是嵌套对象 / 字符串联合。 */
function splitTopLevel(text, separator) {
  const parts = [];
  let depth = 0;
  let start = 0;
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if ("{[(".includes(char)) depth += 1;
    else if ("}])".includes(char)) depth -= 1;
    else if (depth === 0 && text.startsWith(separator, index)) {
      parts.push(text.slice(start, index));
      start = index + separator.length;
      index += separator.length - 1;
    }
  }
  parts.push(text.slice(start));
  return parts;
}

/** 一个对象字面量 / interface 体里的**这一层**字段:[名字, 声明的类型文本],按声明顺序。 */
function objectFieldEntries(body) {
  return splitTopLevel(body, ";")
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => {
      const match = part.match(/^([A-Za-z_$][\w$]*)\??\s*:\s*([\s\S]*)$/);
      assert.ok(match, `解析不出字段(protocol.ts 的形状变了?): ${part.slice(0, 80)}`);
      return [match[1], match[2].trim()];
    });
}

function interfaceBody(name) {
  const start = SOURCE.indexOf(`export interface ${name}`);
  assert.ok(start >= 0, `protocol.ts 里没有 interface ${name} 了?`);
  const open = SOURCE.indexOf("{", start);
  let depth = 0;
  for (let index = open; index < SOURCE.length; index += 1) {
    if (SOURCE[index] === "{") depth += 1;
    else if (SOURCE[index] === "}") {
      depth -= 1;
      if (depth === 0) {
        const header = SOURCE.slice(start, open);
        const extendsMatch = header.match(/\bextends\s+([A-Za-z_$][\w$]*)/);
        return { body: SOURCE.slice(open + 1, index), extends: extendsMatch?.[1] };
      }
    }
  }
  throw new Error(`interface ${name} 没有闭合`);
}

/** interface 的字段:自己的 + 继承的,按声明顺序,去重(子类型可以把可选字段收窄成必填)。 */
function interfaceFieldEntries(name, seen = new Set()) {
  assert.ok(!seen.has(name), `interface ${name} 继承成环了`);
  seen.add(name);
  const { body, extends: parent } = interfaceBody(name);
  const entries = [...objectFieldEntries(body)];
  if (parent) entries.push(...interfaceFieldEntries(parent, seen));
  const seenFields = new Set();
  return entries.filter(([field]) => (seenFields.has(field) ? false : seenFields.add(field)));
}

function interfaceFields(name) {
  return interfaceFieldEntries(name).map(([field]) => field);
}

function declaredType(block) {
  return block.match(/type:\s*"([a-z_]+)"/)?.[1];
}

/** Event 联合里的每一个成员 → 字段表([名字, 类型])。 */
function eventFrameEntries() {
  const start = SOURCE.indexOf("export type Event =");
  assert.ok(start >= 0, "protocol.ts 里没有 Event 联合了?");
  const end = SOURCE.indexOf("\nexport ", start + 1);
  const union = SOURCE.slice(start + "export type Event =".length, end);
  const frames = new Map();
  for (const raw of splitTopLevel(union, "|")) {
    // 联合体以「=」开头,第一个 `|` 之前是一段空白。
    if (!raw.trim()) continue;
    let member = raw.trim().replace(/;\s*$/, "");
    while (member.startsWith("(") && member.endsWith(")")) member = member.slice(1, -1).trim();
    const type = declaredType(member);
    assert.ok(type, `Event 联合里有一段认不出 type: ${member.slice(0, 80)}`);
    const entries = [];
    for (const part of splitTopLevel(member, "&").map((one) => one.trim())) {
      if (part.startsWith("{")) {
        assert.ok(part.endsWith("}"), `认不出这段交集: ${part.slice(0, 80)}`);
        entries.push(...objectFieldEntries(part.slice(1, -1)));
        continue;
      }
      assert.match(part, /^[A-Za-z_$][\w$]*$/, `认不出这段交集: ${part.slice(0, 80)}`);
      entries.push(...interfaceFieldEntries(part));
    }
    const seen = new Set();
    frames.set(type, entries.filter(([field]) => (seen.has(field) ? false : seen.add(field))));
  }
  return frames;
}

/** 请求帧:每个 `export interface *Request`。 */
function requestFrameEntries() {
  const frames = new Map();
  for (const match of SOURCE.matchAll(/export interface (\w+Request)\s*\{/g)) {
    const name = match[1];
    const type = declaredType(SOURCE.slice(match.index, SOURCE.indexOf("}", match.index)));
    assert.ok(type, `${name} 没有 type 字面量`);
    frames.set(type, interfaceFieldEntries(name));
  }
  return frames;
}

function frameFields(entries) {
  return entries.map(([field]) => field);
}

/**
 * 一个字段声明的类型是**对象**吗?是就返回它的子字段表(或 `open` / `external` 标记)。
 *
 * 只往下一层:`Array<{…}>` / `T[]` / `readonly {…}[]` 都算这一层的对象,数组里那层再往里就不再展开
 * (见 contracts/README.md)。
 */
function nestedShape(typeText) {
  const union = splitTopLevel(typeText, "|")
    .map((part) => part.trim())
    .filter(Boolean)
    .filter((part) => part !== "null" && part !== "undefined");
  if (union.length !== 1) return null;
  let text = union[0].replace(/^readonly\s+/, "").trim();
  for (;;) {
    if (/^NonNullable<[\s\S]*>$/.test(text)) {
      text = text.slice("NonNullable<".length, -1).trim();
      continue;
    }
    if (text.endsWith("[]")) {
      text = text.slice(0, -2).trim();
      continue;
    }
    if (/^Array<[\s\S]*>$/.test(text)) {
      text = text.slice("Array<".length, -1).trim();
      continue;
    }
    break;
  }
  if (text.startsWith("{")) return { fields: objectFieldEntries(text.slice(1, -1)).map(([field]) => field) };
  if (/^Record</.test(text)) return { open: true };
  if (/^[A-Za-z_$][\w$]*$/.test(text)) {
    if (SCALARS.has(text)) return null;
    // `export type ThinkingLevel = "off" | "low" | …`:只由字符串字面量组成的别名就是一个标量,不是对象。
    if (new RegExp(`export type ${text}\\s*=\\s*"[^;{]*;`).test(SOURCE)) return null;
    if (new RegExp(`export interface ${text}\\s*(\\{|extends)`).test(SOURCE)) {
      return { fields: interfaceFields(text) };
    }
    // `Credential` 这种来自 pi-ai 的类型:协议列不出它的子字段,表里只能声明它是外部类型。
    return { external: text };
  }
  return null;
}

test("protocol.ts request/event names match contracts/sidecar-protocol.json", () => {
  assert.deepEqual([...requestFrameEntries().keys()].sort(), [...CONTRACT.requests].sort());
  assert.deepEqual([...eventFrameEntries().keys()].sort(), [...CONTRACT.events].sort());
});

test("逐帧字段表:每一帧的字段与契约完全一致(顺序也要一致)", () => {
  const frames = new Map();
  for (const [type, entries] of requestFrameEntries()) {
    frames.set(type, { direction: "request", fields: frameFields(entries) });
  }
  for (const [type, entries] of eventFrameEntries()) {
    frames.set(type, { direction: "event", fields: frameFields(entries) });
  }
  assert.deepEqual(
    [...frames.keys()].sort(),
    Object.keys(CONTRACT.frames).sort(),
    "契约的 frames 必须正好是 protocol.ts 里的每一帧 —— 多一帧或漏一帧都要改",
  );
  for (const [name, expected] of Object.entries(CONTRACT.frames)) {
    const actual = frames.get(name);
    assert.equal(expected.direction, actual.direction, `${name} 的 direction 写错了`);
    assert.deepEqual(actual.fields, expected.fields, `${name} 的字段与契约不一致(字段顺序按接口)`);
    for (const [field, reason] of Object.entries(expected.not_read ?? {})) {
      assert.ok(expected.fields.includes(field), `${name}.not_read 里的 ${field} 不是这一帧的字段`);
      assert.ok(String(reason).trim().length > 10, `${name}.${field} 的 not_read 没写清理由`);
    }
  }
});

test("嵌套字段表:帧里每个对象字段一张小表,子字段与 protocol.ts 完全一致", () => {
  const structured = new Map();
  for (const [frame, entries] of [...requestFrameEntries(), ...eventFrameEntries()]) {
    for (const [field, typeText] of entries) {
      const shape = nestedShape(typeText);
      if (shape) structured.set(`${frame}.${field}`, shape);
    }
  }
  const expected = CONTRACT.nested_frames ?? {};
  assert.deepEqual(
    [...structured.keys()].sort(),
    Object.keys(expected).sort(),
    "nested_frames 必须正好覆盖帧里的每个对象字段 —— 名字对不上的那张/漏掉的那张都要改",
  );
  for (const [path, shape] of structured) {
    const entry = expected[path];
    if (shape.open) {
      assert.equal(entry.open, true, `${path} 是开放字典(Record<…>),小表只能写 open`);
      assert.equal(entry.fields, undefined, `${path} 是开放字典,没有固定子字段可列`);
      continue;
    }
    if (shape.external) {
      assert.equal(entry.external, shape.external, `${path} 的类型来自外部包(${shape.external}),小表要写 external`);
      assert.equal(entry.fields, undefined, `${path} 是外部类型,协议列不出它的子字段`);
      continue;
    }
    assert.deepEqual(entry.fields, shape.fields, `${path} 的子字段与 protocol.ts 不一致(顺序按接口)`);
    for (const [field, reason] of Object.entries(entry.not_read ?? {})) {
      assert.ok(entry.fields.includes(field), `${path}.not_read 里的 ${field} 不是它的子字段`);
      assert.ok(String(reason).trim().length > 10, `${path}.${field} 的 not_read 没写清理由`);
    }
  }
});

/** 一段 `"a" | "b" | …` 字符串联合里的成员。 */
function unionMembers(text) {
  return [...text.matchAll(/"([a-z_]+)"/g)].map((match) => match[1]).sort();
}

test("终态负载:protocol.ts 的 TurnPayload 字段 == 契约里的 turn_result_fields", () => {
  assert.ok(interfaceBody("TurnPayload"), "protocol.ts 没有 TurnPayload 了?");
  assert.deepEqual(interfaceFields("TurnPayload").sort(), [...CONTRACT.turn_result_fields].sort());
});

test("aborted 带的是同一份 TurnPayload —— 停止那一轮不能只回一个 turnId", () => {
  const member = SOURCE.match(/type: "aborted";[^\n]*/)?.[0];
  assert.ok(member, "protocol.ts 里没有 aborted 事件了?");
  assert.match(member, /&\s*TurnPayload/, "aborted 不再带 TurnPayload:用户按停止后模型会忘掉自己刚做的事");
});

test("error 和 turn_done / aborted 交同一份终态负载 —— 失败也要带 compaction", () => {
  const members = [...SOURCE.matchAll(/type: "error";/g)];
  assert.equal(members.length, 1, "protocol.ts 里没有 error 事件了?");
  const tail = SOURCE.slice(members[0].index, SOURCE.indexOf("// ── 登录流程", members[0].index));
  assert.match(tail, /&\s*TerminalPayload/, "error 不再复用 TerminalPayload:失败的一轮会把压缩/记忆/用量吞掉");
  for (const field of ["sessionState", "usage", "context", "compaction"]) {
    assert.ok(interfaceFields("TerminalPayload").includes(field), `TerminalPayload 少了 ${field}`);
  }
});

test("error 事件的 code 与 pi.ts 的 StallCode 都是契约里那组 error_codes", () => {
  const start = SOURCE.indexOf('type: "error";');
  const code = SOURCE.slice(start).match(/code\?:\s*([^;]+);/);
  assert.ok(code, "protocol.ts 的 error 事件没有 code 字段了?");
  assert.deepEqual(unionMembers(code[1]), [...CONTRACT.error_codes].sort());
  const stall = PI.match(/export type StallCode =([^;]+);/);
  assert.ok(stall, "pi.ts 没有 StallCode 了?");
  assert.deepEqual(unionMembers(stall[1]), [...CONTRACT.error_codes].sort());
});
