import type { WorkflowGraph } from "@/api/client";

import {
  isStrictOneOf,
  isWorkflowFieldActive,
  isWorkflowFieldRequired,
  oneOfGroups,
  oneOfOverfilled,
} from "@/features/nodeForms/fieldActivation";
import { fieldDataType, normalizeDataType, type DataType } from "@/features/nodeForms/fieldTypes";
import type { PromptMode } from "@/lib/generationCapabilities";
import { inputPortPath, outputPortName } from "@/features/workflows/portNames";
import { bodyKey, declaredFieldNames, type ScopePath } from "@/features/workflows/scope";
import { readSourceAssets } from "@/lib/sourceAssetLines";

/**
 * 工作流"就绪度"分析:纯函数,单一事实来源,同时喂给画布告警角标、
 * 运行前 checklist、以及节点属性面板的失效引用标红。无 React、无 i18n —
 * 只产出结构化 issue,文案由调用方按 code 翻译(见 messages.ts wfIssue*)。
 */

export type IssueSeverity = "error" | "warn";

export type IssueCode =
  | "missing-start" // 工作流没有开始节点
  | "required-missing" // 必填字段为空
  | "start-param-ask-at-run" // 开始节点勾了必填的参数没有默认值:点运行时会问(RunParamsDialog),只是提醒
  | "one-of-both" // 同组(one_of)的字段填了不止一个
  | "one-of-missing" // 同组(one_of)的字段一个都没填
  | "disconnected" // 一定不会被执行(没接进流程),也没有会跑的节点引用它 —— 只是提醒
  | "unwired-referenced" // 一定不会被执行,却被会跑的节点引用(`{{…}}` 或数据边):后端运行前拒(wfErr_referencesNeverRunNode)
  | "stale-var" // 配置里引用了已删除的节点
  | "start-param-missing" // 引到开始节点的参数({{start.x}} 或从它拉出的数据边),开始节点没声明
  | "start-param-not-an-option" // 开始节点的选项参数(param_options),值不在选项里:后端运行前拒(wfErr_startParamNotAnOption)
  | "no-providers" // LLM 节点但一个供应商都没配
  | "provider-missing" // LLM 绑定的供应商配置已被删
  | "gen-provider-unconfigured" // AI 生成选的服务商下没有可用的生成模型
  | "gen-model-missing" // AI 生成选的那个模型现在不在生成选项里(连接删了停了,工作流改名、表单删了、表单是旧格式……)
  | "type-mismatch" // 数据边:上游输出类型与目标输入期望类型不兼容(软提示)
  | "code-template" // 代码字段里写了 {{…}}:代码不插值,那一段不会被替换(软提示)
  | "code-field-bound" // 代码字段接了数据边:上游的值整段变成代码,后端运行前拒(wfErr_codeFieldBound)
  | "body-empty" // 循环体 / 子图里一个节点都没有(后端 validate_body_graph 拒)
  | "output-in-body" // 「输出」节点放在体里:工作流的输出只在最外层算数
  | "scope-field-missing" // 体内引用了作用域没有的字段,如 {{loop.不存在}}(作用域只提供固定几个)
  | "output-missing" // 引用的节点在,而它没有这个输出({{t.nokey}}):后端运行前拒(wfCheck_outputMissing)
  | "field-missing" // 输出声明了结构(output_schema_from),引用的子字段不在里面:后端运行前拒(wfCheck_fieldMissing)
  | "unknown-type"; // 节点类型不在目录里:提供它的插件没装 / 停用了 / 工具已不存在

export interface NodeIssue {
  /** 问题所在的那个节点 —— **在它自己那一层里**的 id(体里的 id 和主流程是两套命名空间)。 */
  nodeId: string;
  /** 这个节点住在哪一层:从主流程往里经过的容器节点 id,`[]` 是主流程(同 scope.ts 的 ScopePath)。 */
  path: ScopePath;
  /** 给人读的名字。体里的带上路径(「逐镜生成 › 合成口播」)—— 就绪清单是整张图的,得说清在哪一层。 */
  nodeName: string;
  nodeType: string;
  severity: IssueSeverity;
  code: IssueCode;
  /** issue 关联的配置字段名(必填缺失 / 失效引用 / 类型不匹配所在字段)。 */
  configKey?: string;
  /** one-of-*:那一组的全部字段名(声明顺序)。 */
  group?: string[];
  /** stale-var:失效的完整引用,如 "{{llm-1.text}}"。 */
  ref?: string;
  /** unwired-referenced:谁引用了它(节点名),拼进文案。 */
  referencedBy?: string[];
  /** unwired-referenced:引用的写法(`{{props.catalog}}`),拼进文案。 */
  refs?: string[];
  /** scope-field-missing:这个作用域实际提供的那几个(`loop.item`、`loop.index`);output-missing:被引用的节点有的输出
   *  (界面上的名字);field-missing:那一层结构里有的字段。拼进文案。 */
  available?: string[];
  /** output-missing / field-missing:被引用的那个节点叫什么(同 nodeName 的取法)。 */
  sourceName?: string;
  /** type-mismatch:期望/实际类型,拼进文案。 */
  expected?: DataType;
  actual?: DataType;
}

/** 从注册表里取某个字段的类型。有 registry 在手时用它,省得调用方自己翻两层。 */
export function inputType(registry: RegistryLike, nodeType: string, key: string): DataType {
  const config = registry.get(nodeType)?.config as Record<string, ConfigSpecLike> | undefined;
  return fieldDataType(config?.[key]);
}

/**
 * 从运行时节点注册表读取输出类型。
 *
 * 节点可以来自内置实现或运行时插件，前端不能凭节点名维护第二张映射表；未声明或未知的类型
 * 退回 `any`，保持软类型检查不误报。
 */
export function outputType(registry: RegistryLike, nodeType: string, output: string): DataType {
  return normalizeDataType(registry.get(nodeType)?.output_types?.[output]);
}

/** 软兼容:any 通配;text 槽接受一切(都能字符串化);同类型兼容;否则不兼容。 */
export function typesCompatible(source: DataType, target: DataType): boolean {
  if (target === "any" || source === "any" || target === "text") return true;
  return source === target;
}

export interface AnalyzeContext {
  /** LLM 节点能用的连接 id(见 bindingReadiness.chatProfileIds)。 */
  chatProfileIds: Set<string>;
  chatProfilesLoaded: boolean;
  /** 有可用生成模型的服务商(见 bindingReadiness.generationVendors)。 */
  generationVendors: Set<string>;
  generationModelsLoaded: boolean;
  /** 节点选的那个模型在不在生成选项里(见 readiness.generationModelOf);不给就不判。 */
  generationModelFound?: (config: Record<string, unknown>) => boolean;
  /**
   * AI 生成节点选中的那个模型对提示词的要求(描述符的 `prompt`,见 lib/generationCapabilities.promptMode)。
   * 提示词不再在节点声明里标必填 —— 放大这类模型不收提示词,标了就永远过不了检查;所以「空着算不算
   * 缺」由这里按模型说。不给(模型清单还没拉到)就按 required,和以前一样拦。
   */
  generationPromptMode?: (config: Record<string, unknown>) => PromptMode;
}

interface ConfigSpecLike {
  type?: string;
  required?: boolean;
  default?: unknown;
  active_when?: Record<string, unknown | unknown[]>;
  required_when?: Record<string, unknown | unknown[]>;
  one_of?: string;
  /** 这个字段装的是什么(素材/时间线/…)。**后端推好一起发过来**,见 domain/workflows。 */
  data_type?: string;
}

interface NodeMetaLike {
  /** 节点类型的显示名(按界面语言,后端发下来)。节点没起名时,就绪清单用它叫这个节点 —— 和后端运行前检查同一个取法。 */
  label?: string;
  /** 这种节点有哪些输出(`*字段` 按那一格配置的键展开)。**由后端声明**;没给就不判引用的输出在不在。 */
  outputs?: readonly string[];
  /** 哪个输出的结构写在哪一格配置里(那一格是 JSON Schema):引用它的子字段按 schema 核对。 */
  output_schema_from?: Record<string, string>;
  // registry 的 config 值在 OpenAPI 里是 unknown;取用时按 ConfigSpecLike 收窄。
  config?: Record<string, unknown>;
  /** 「这几个字段里至少要有一个」。**由后端声明**,不在这里按节点名写死 —— 见下面的说明。 */
  /** 每个输出承载的数据类型，由后端节点注册表统一声明。 */
  output_types?: Record<string, string>;
  /** 每个输出在人机界面上的名字(「人声」「背景音」),同样由后端声明并按语言发下来。 */
  output_labels?: Record<string, string>;
  /** 按配置逐项展开成接点的那几格(「输出」节点的具名输出):配置字段 → 输入 / 输出口的根。 */
  port_maps?: Record<string, { input?: string; output?: string }>;
  /** 内嵌子图节点(循环 / 子图)体内看得见什么:作用域名 → 字段。**由后端声明**(NODE_TYPES 的 body_scope)。 */
  body_scope?: Record<string, string[]>;
}

export interface RegistryLike {
  get(type: string): NodeMetaLike | undefined;
}

const VAR_RE = /\{\{\s*([\w.-]+)\s*\}\}/g;

/** 选一个生成模型就同时填上这三项 —— 就绪检查里当作一条。 */
const GENERATE_MODEL_KEYS = new Set(["provider", "model", "kind"]);

// 内嵌子图节点(循环体 / subgraph):body/output/condition 引用的是子作用域({{loop.*}} / {{input.*}})
// 或**内部**节点,不在顶层解析,顶层失效检查要跳过它们(与后端 NESTED_BODY_RAW_KEYS 对齐)。
const NESTED_BODY_RAW_KEYS = new Set(["body", "output", "condition"]);

/**
 * 这个节点的体内看得见哪些作用域名;不是内嵌子图节点就是空表。
 *
 * **后端说了算**:执行器给体播种的就是这几个名字,后端校验也按它判。此前这里自己写死
 * 「循环和子图一律认 loop 与 input」—— 子图体里的 `{{loop.item}}` 画布说能跑,后端却拒绝;
 * 条件循环体里的 `{{input.x}}` 两边都放行,运行时安静地变成空串。
 */
export function bodyScope(registry: RegistryLike, nodeType: string): string[] {
  return Object.keys(registry.get(nodeType)?.body_scope ?? {});
}

/** 这些字段属于内嵌图自己的作用域，父图不能拿自己的节点表去判定其中的引用。 */
export function isNestedScopeConfig(registry: RegistryLike, nodeType: string, configKey: string): boolean {
  return bodyScope(registry, nodeType).length > 0 && NESTED_BODY_RAW_KEYS.has(configKey);
}

/**
 * 这一格是不是代码(`"type": "code"`)。代码字段**不插值**(后端 graph_rules.code_fields):里面的 `{{…}}`
 * 原样留在代码里,不是引用 —— 不算依赖、不查失效,也不能接上游(上游的值要接到节点的 input)。
 */
export function isCodeConfig(registry: RegistryLike, nodeType: string, configKey: string): boolean {
  return (registry.get(nodeType)?.config?.[configKey] as ConfigSpecLike | undefined)?.type === "code";
}

/**
 * 这个生成节点是不是数字人(说话照片、对口型):挂了一段驱动音频。授权确认是它跑不跑得了的前提 ——
 * 生成漏斗没它当场拒(genErr_digitalHumanNeedsConsent)。
 *
 * 判据和后端 generation.operations.is_digital_human_request 同一条:按素材角色认,或直接给了驱动音频链接。
 * 检查器(把授权提到第一屏、标必填)和就绪清单(空着就阻断)读的都是这一个函数 —— 此前只有检查器在判,
 * 清单全绿,前面几步跑完、花了钱才在这一步被拒。
 */
export function drivesDigitalHuman(nodeType: string, config: Record<string, unknown>): boolean {
  if (nodeType !== "ai_generate") return false;
  if (readSourceAssets(config.source_assets).some((line) => line.role === "driving_audio")) return true;
  const parameters = (config.parameters ?? {}) as Record<string, unknown>;
  return Boolean(String(parameters.driving_audio_url ?? "").trim());
}

export interface LocatedReference {
  ref: string;
  sourceId: string;
  /** 这条引用落在目标节点的哪个输入口(portNames.inputPortPath):画布据此把提示线接到那一格自己的口上。 */
  targetInput: string;
}

type PathedRef = { ref: string; sourceId: string; path: readonly string[] };

/** 从任意配置值里抽出 `{{id.output}}` 引用，并保留它所在的配置路径。 */
function extractPathedRefs(value: unknown, path: readonly string[] = []): PathedRef[] {
  if (Array.isArray(value)) return value.flatMap((one, index) => extractPathedRefs(one, [...path, String(index)]));
  if (value && typeof value === "object") {
    return Object.entries(value).flatMap(([key, one]) => extractPathedRefs(one, [...path, key]));
  }
  if (typeof value !== "string" || !value.includes("{{")) return [];
  const out: PathedRef[] = [];
  for (const match of value.matchAll(VAR_RE)) {
    const inner = match[1];
    const sourceId = inner.split(".")[0];
    if (sourceId) out.push({ ref: `{{${inner}}}`, sourceId, path });
  }
  return out;
}

/** 一段配置值里的 `{{id.output}}` 引用(不管住在哪一格)。 */
export function extractRefs(value: unknown): Array<{ ref: string; sourceId: string }> {
  return extractPathedRefs(value).map(({ ref, sourceId }) => ({ ref, sourceId }));
}

/**
 * 体内引用到作用域名上、而那个字段作用域根本不提供:`{{loop.itme}}`。返回作用域实际提供的那几个(拼进文案);
 * 没问题返回 null。
 *
 * 只判字段固定的作用域(`loop` 的 item / index);字段来自配置的(`*inputs`)只有运行时那份配置知道,不判。
 * 体里恰好有个节点和作用域同名时,引用的是那个节点。与后端 graph_rules._body_refs 同一条。
 */
function missingScopeField(
  scope: Readonly<Record<string, string[]>>,
  bodyIds: ReadonlySet<string>,
  sourceId: string,
  field: string,
): string[] | null {
  const fields = scope[sourceId];
  if (!fields || fields.some((one) => one.startsWith("*")) || bodyIds.has(sourceId) || !field) return null;
  if (fields.includes(field)) return null;
  return Object.entries(scope)
    .filter(([, names]) => !names.some((one) => one.startsWith("*")))
    .flatMap(([root, names]) => names.map((name) => `${root}.${name}`));
}

/** 引用里节点后面那一段(`{{loop.item.x}}` → `item`);只有根就是空串。 */
function refField(ref: string): string {
  return ref.slice(2, -2).trim().split(".")[1] ?? "";
}

function isEmpty(value: unknown): boolean {
  if (value === null || value === undefined) return true;
  if (typeof value === "string") return value.trim() === "";
  if (typeof value === "object") return Object.keys(value as object).length === 0;
  return false;
}

type WorkflowNodeLike = WorkflowGraph["nodes"][number];
type WorkflowEdgeLike = WorkflowGraph["edges"][number];

/**
 * 就绪清单里怎么叫一个节点:它的标题;没起名就是节点类型的显示名;类型都不认识(插件没装)才是类型本身。
 * 和后端运行前检查的 node_title 同一个取法 —— 同一个问题,画布和「运行」被拒时说的是同一个名字。
 */
export function nodeDisplayName(node: Pick<WorkflowNodeLike, "name" | "type">, registry: RegistryLike): string {
  return node.name?.trim() || registry.get(node.type)?.label?.trim() || node.type;
}

/**
 * 一层图里每个节点在就绪清单里叫什么(nodeDisplayName);**同一层里撞名的**(两个都没起名的「文本模板」)后面带上 id ——
 * 「「文本模板」引用了…,可「文本模板」没接进流程」读不出说的是哪两个。和后端 node_types.layer_titles 同一条。
 */
export function layerDisplayNames(nodes: readonly WorkflowNodeLike[], registry: RegistryLike): Map<string, string> {
  const base = new Map(nodes.map((node) => [node.id, nodeDisplayName(node, registry)]));
  const counts = new Map<string, number>();
  for (const name of base.values()) counts.set(name, (counts.get(name) ?? 0) + 1);
  return new Map([...base].map(([id, name]) => [id, (counts.get(name) ?? 0) > 1 ? `${name}(${id})` : name]));
}

/**
 * 这个节点在**这一层**会插值的 `{{…}}` 引用:代码字段不插值、容器节点的 body / output / condition 属于体内,
 * 都不算 —— 和后端 graph_rules.reference_dependencies 同一口径(契约 contracts/workflow-never-run-cases.json)。
 * 引擎按它们排先后(引用即依赖),**只管先后,不会让被引用的节点运行**。
 */
export function layerReferences(node: WorkflowNodeLike, registry: RegistryLike): LocatedReference[] {
  return Object.entries(node.config ?? {})
    .filter(([key]) => !isNestedScopeConfig(registry, node.type, key) && !isCodeConfig(registry, node.type, key))
    .flatMap(([key, value]) => extractPathedRefs(value, [key]))
    .map(({ ref, sourceId, path }) => ({ ref, sourceId, targetInput: inputPortPath(registry, node.type, path) }));
}

/**
 * 这一层图里**一定不会被执行**的节点:引擎的入口规则加「该不该跑」,只是条件分支两支都算可能走。
 *
 * - 入口:开始节点永远是;`entryIsRoot`(循环体 / 子图,执行器就这么跑体)时没有入边的节点也是。
 * - 其余节点「可能跑」:决定它跑不跑的入边(有控制边只看控制边,一条都没有才看数据边)里,有一条的来源可能跑。
 * - `{{…}}` 引用不让被引用的节点跑:顶层一个只靠引用挂着的节点,引擎每次都跳过它。
 *
 * 两头有一头不在这一层的连线不算入边。和后端 graph_rules.never_run_nodes 跑同一份语料
 * contracts/workflow-never-run-cases.json —— 运行前拦不拦、画布标不标,是同一个判据。
 */
export function neverRunNodes(graph: WorkflowGraph, { entryIsRoot }: { entryIsRoot: boolean }): Set<string> {
  const ids = new Set(graph.nodes.map((node) => node.id));
  const incoming = new Map<string, WorkflowEdgeLike[]>([...ids].map((id) => [id, []]));
  for (const edge of graph.edges) {
    if (ids.has(edge.source) && ids.has(edge.target)) incoming.get(edge.target)!.push(edge);
  }
  //: 谁跑了就能让谁跑:来源 → 由它决定跑不跑的下游。
  const unlocks = new Map<string, string[]>();
  for (const [target, edges] of incoming) {
    const control = edges.filter((edge) => edge.kind !== "data");
    for (const edge of control.length > 0 ? control : edges) {
      unlocks.set(edge.source, [...(unlocks.get(edge.source) ?? []), target]);
    }
  }
  const mayRun = new Set(
    graph.nodes
      .filter((node) => node.type === "start" || (entryIsRoot && incoming.get(node.id)!.length === 0))
      .map((node) => node.id),
  );
  const frontier = [...mayRun];
  while (frontier.length > 0) {
    for (const target of unlocks.get(frontier.pop()!) ?? []) {
      if (mayRun.has(target)) continue;
      mayRun.add(target);
      frontier.push(target);
    }
  }
  return new Set([...ids].filter((id) => !mayRun.has(id)));
}

/**
 * 开始节点上**值不在选项里**的选项参数(`param_options`,按参数的顺序)。和后端 graph_rules.start_option_violations
 * 跑同一份语料 contracts/workflow-start-option-cases.json。空着的不归这条管(必填的由必填说);值按文字比 ——
 * 默认值敲 3 存成数字,和选项的值 "3" 是同一个(后端 as_text 同一个写法)。
 */
export function startOptionViolations(config: Record<string, unknown>): string[] {
  const params = (config.params && typeof config.params === "object" ? config.params : {}) as Record<string, unknown>;
  const declared = (config.param_options && typeof config.param_options === "object" ? config.param_options : {}) as Record<
    string,
    unknown
  >;
  return Object.entries(params)
    .filter(([name, value]) => {
      const options = declared[name];
      if (!Array.isArray(options) || options.length === 0 || isEmpty(value)) return false;
      if (!options.every((one) => one && typeof one === "object")) return false;
      return !options.map((one) => String((one as { value?: unknown }).value ?? "")).includes(String(value));
    })
    .map(([name]) => name);
}

/** 一个一定不会跑的节点,被哪些会跑的节点、以哪几种写法引用了。 */
export interface NeverRunReference {
  source: string;
  referencedBy: string[];
  refs: string[];
}

const byCodeUnit = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

/** 一条指不到的输出引用(见 outputReferenceProblems)。 */
export interface OutputReferenceProblem {
  /** 引用方(写了这条引用的节点;数据边算在目标节点头上)。 */
  node: string;
  /** 引用的写法(`{{t.nokey}}`)。 */
  ref: string;
  /** 被引用的那个节点。 */
  source: string;
  /** output:它没有这个输出;field:输出声明了结构(output_schema_from),那一段不在结构里。 */
  kind: "output" | "field";
  /** output:它声明的输出(按声明顺序);field:那一层结构里有的字段(按声明顺序)。 */
  available: string[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** 一格 JSON Schema 配置:对象原样,JSON 文本解析一次;别的说不清。 */
function schemaOf(value: unknown): unknown {
  if (typeof value === "string" && value.trim()) {
    try {
      return JSON.parse(value) as unknown;
    } catch {
      return null;
    }
  }
  return value;
}

/** 沿着 `path` 在 Schema 里往下走;走到某一段说「没有这个字段」就交回那一层有的字段,说不清就是 null。 */
function schemaFieldProblem(schema: unknown, path: readonly string[]): string[] | null {
  let current = schema;
  for (const part of path) {
    if (!isRecord(current)) return null;
    if (/^\d+$/.test(part) && isRecord(current.items)) {
      current = current.items;
      continue;
    }
    const properties = current.properties;
    if (!isRecord(properties)) return null;
    if (Object.hasOwn(properties, part)) {
      current = properties[part];
      continue;
    }
    const extra = current.additionalProperties;
    const patterns = current.patternProperties;
    if (extra === true || isRecord(extra) || (isRecord(patterns) && Object.keys(patterns).length > 0)) return null;
    return Object.keys(properties);
  }
  return null;
}

/**
 * 一条引用(按点号拆开,根是 `node`)指得到吗。指不到交回 kind 和可选的;说不清的是 null:类型不认识(插件没装)或
 * 目录没说它有哪些输出、开始节点(它的输出就是参数,由 start-param-missing 按参数判)、动态输出底下的路径(代码、HTTP
 * 返回、子工作流、插件的整份返回……)。和后端 graph_rules.output_problem 同一条。
 */
export function outputProblem(
  parts: readonly string[],
  node: WorkflowNodeLike,
  registry: RegistryLike,
): { kind: "output" | "field"; available: string[] } | null {
  const meta = registry.get(node.type);
  if (!meta?.outputs || node.type === "start" || parts.length < 2) return null;
  const config = (node.config ?? {}) as Record<string, unknown>;
  const outputs = declaredFieldNames(meta.outputs ?? [], config);
  if (!outputs.includes(parts[1])) return { kind: "output", available: outputs };
  const schemaField = meta.output_schema_from?.[parts[1]];
  if (!schemaField || parts.length < 3) return null;
  const available = schemaFieldProblem(schemaOf(config[schemaField]), parts.slice(2));
  return available ? { kind: "field", available } : null;
}

/**
 * 这一层里**指不到的输出引用**:节点在,而它没有这个输出(或者输出声明了结构、那个字段不在里面)。运行时这种引用
 * 插值成空串,下游拿着空值照样跑。和后端 graph_rules.output_reference_problems 跑同一份语料
 * contracts/workflow-output-reference-cases.json。引用 = layerReferences + 数据边的 source_output(算在目标节点头上)。
 */
export function outputReferenceProblems(graph: WorkflowGraph, registry: RegistryLike): OutputReferenceProblem[] {
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  const found = new Map<string, OutputReferenceProblem>();
  const note = (target: string, parts: string[]) => {
    const source = byId.get(parts[0]);
    if (!source) return;
    const problem = outputProblem(parts, source, registry);
    if (!problem) return;
    const ref = `{{${parts.join(".")}}}`;
    const key = JSON.stringify([target, ref]);
    if (!found.has(key)) found.set(key, { node: target, ref, source: parts[0], ...problem });
  };
  for (const node of graph.nodes) {
    for (const { ref } of layerReferences(node, registry)) note(node.id, ref.slice(2, -2).trim().split("."));
  }
  for (const edge of graph.edges) {
    if (edge.kind === "data" && edge.source_output && byId.has(edge.target)) {
      note(edge.target, [edge.source, ...edge.source_output.split(".")]);
    }
  }
  return [...found.values()].sort((a, b) => byCodeUnit(a.node, b.node) || byCodeUnit(a.ref, b.ref));
}


/**
 * **会跑的节点引用了一定不会跑的节点** —— 那个引用跑起来只会是空串,而工作流照样报成功。后端运行前拦
 * (wfErr_referencesNeverRunNode),画布在被引用的节点上标 error(unwired-referenced)、把那条引用画成错误色的虚线。
 *
 * 引用 = 这一层会插值的 `{{节点.…}}`(layerReferences)+ 数据边 —— 规范化把整格一条的引用升级成的就是数据边。
 * 被引用的节点在条件分支里(可能跑可能不跑)不算,引用方自己也不会跑的不算。按被引用的节点归拢,都排好序。
 * 和后端 graph_rules.never_run_references 跑同一份语料 contracts/workflow-never-run-cases.json。
 */
export function neverRunReferences(
  graph: WorkflowGraph,
  registry: RegistryLike,
  { entryIsRoot }: { entryIsRoot: boolean },
): NeverRunReference[] {
  const never = neverRunNodes(graph, { entryIsRoot });
  if (never.size === 0) return [];
  const found = new Map<string, { referencedBy: Set<string>; refs: Set<string> }>();
  const note = (source: string, target: string, ref: string) => {
    const one = found.get(source) ?? { referencedBy: new Set<string>(), refs: new Set<string>() };
    one.referencedBy.add(target);
    one.refs.add(ref);
    found.set(source, one);
  };
  const ids = new Set(graph.nodes.map((node) => node.id));
  for (const node of graph.nodes) {
    if (never.has(node.id)) continue;
    for (const { ref, sourceId } of layerReferences(node, registry)) {
      if (never.has(sourceId) && sourceId !== node.id) note(sourceId, node.id, ref);
    }
  }
  for (const edge of graph.edges) {
    if (edge.kind !== "data" || !never.has(edge.source) || !ids.has(edge.target) || never.has(edge.target)) continue;
    note(edge.source, edge.target, `{{${edge.source_output ? `${edge.source}.${edge.source_output}` : edge.source}}}`);
  }
  return [...found.entries()]
    .sort(([a], [b]) => byCodeUnit(a, b))
    .map(([source, one]) => ({
      source,
      referencedBy: [...one.referencedBy].sort(byCodeUnit),
      refs: [...one.refs].sort(byCodeUnit),
    }));
}

export interface Analysis {
  /** 整张图(含所有循环体 / 子图)里的问题。画布上某一层怎么挂角标见 issuesAtLayer。 */
  issues: NodeIssue[];
  errorCount: number;
  warnCount: number;
  /** 有 error 时禁止运行。 */
  runnable: boolean;
}

/**
 * 收集一层图里的问题。
 *
 * **循环体和子图要一起收。** 此前只走顶层,于是 `loop_foreach` / `subgraph` 体里的节点
 * 从没被检查过 —— 而最贵的那几步恰恰住在里面(示范模板的整个"逐镜生成"都在循环体里)。
 * 表现是画布全绿、点了运行、前面几步跑完花了钱,才在循环里第一镜上失败。
 *
 * `scope` 是这一层**注入的变量**(容器声明的 body_scope:作用域名 → 字段):体内的 `{{loop.item.x}}`
 * 和 `{{input.y}}` 引用的不是节点,是作用域给的东西。不把它们算进来的话,递归下去会把每一条正常
 * 引用都报成失效;多算一个的话,引用了一个运行时根本不存在的名字也会被放行。所以只认节点声明的那几个;
 * 字段固定的作用域(`loop`)连字段也核对。
 *
 * 每条问题记的是**它真正所在的那一层和那个节点**(`path` + `nodeId`)。画布在哪一层,就由
 * issuesAtLayer 把问题折到那一层看得见的节点上:体里的问题在主流程上挂在容器头上,钻进去
 * 就挂在出问题的那个节点上。此前问题一律改记到外层容器名下,于是钻进循环体一个角标都看不到,
 * 点清单也只会被弹回主流程、停在容器上。
 */
function collect(
  graph: WorkflowGraph,
  registry: RegistryLike,
  ctx: AnalyzeContext,
  issues: NodeIssue[],
  scope: Readonly<Record<string, string[]>> = {},
  path: ScopePath = [],
  insideName = "",
): void {
  const layerIds = new Set(graph.nodes.map((n) => n.id));
  const nodeIds = new Set([...layerIds, ...Object.keys(scope)]);
  // 「没有开始节点」只对顶层成立 —— 循环体本来就没有 start,它由外层驱动。
  const hasStart = graph.nodes.some((n) => n.type === "start");
  // 一定不会被执行的节点(没接进流程):没人引用只是一句提醒;被会跑的节点引用了,那个引用跑起来只会是空串 ——
  // 后端运行前拒,这里同一个判据、同一级(neverRunNodes / neverRunReferences)。循环体 / 子图按体的入口规则
  // (无入边的根也是入口);顶层没有开始节点时什么都不会跑,「缺少开始节点」已经说了这一件。
  const entryIsRoot = path.length > 0;
  const judgesRuns = entryIsRoot || hasStart;
  const neverRun = judgesRuns ? neverRunNodes(graph, { entryIsRoot }) : new Set<string>();
  const unwired = new Map(
    (judgesRuns ? neverRunReferences(graph, registry, { entryIsRoot }) : []).map((one) => [one.source, one]),
  );
  const layerNames = layerDisplayNames(graph.nodes, registry);
  if (!hasStart && path.length === 0) {
    issues.push({
      nodeId: "__workflow__",
      path,
      nodeName: "Workflow",
      nodeType: "workflow",
      severity: "error",
      code: "missing-start",
    });
  }
  // 开始节点有哪些参数:声明在它 params 里的那几个(`*params`,同它的输出声明)。编辑器里的运行不带参数
  // (runWorkflow 只给 id),所以没声明的运行时就是空串 —— 与后端 _unresolved_reference_errors 同一条。
  // 体里没有开始节点,体内引到外层的另由失效引用报。
  const startParams = new Map(
    graph.nodes
      .filter((n) => n.type === "start")
      .map((n) => [n.id, new Set(declaredFieldNames(["*params"], n.config as Record<string, unknown> | undefined))]),
  );
  const startParamMissing = (sourceId: string, field: string) => {
    const params = startParams.get(sourceId);
    return Boolean(params && field && !params.has(field));
  };
  // 被数据边喂的输入,即便字面量为空也算已满足(与后端 validate_graph 同源)。
  const dataBound = new Set(
    graph.edges
      .filter((edge) => edge.kind === "data" && edge.target_input)
      .map((edge) => `${edge.target}:${edge.target_input}`),
  );

  for (const node of graph.nodes) {
    const nodeName = layerNames.get(node.id) ?? nodeDisplayName(node, registry);
    const meta = registry.get(node.type);
    const config = (node.config ?? {}) as Record<string, unknown>;
    const push = (severity: IssueSeverity, code: IssueCode, extra?: Partial<NodeIssue>) =>
      issues.push({
        nodeId: node.id,
        path,
        nodeName: insideName ? `${insideName} › ${nodeName}` : nodeName,
        nodeType: node.type,
        severity,
        code,
        ...extra,
      });
    // 「输出」节点声明的是整条工作流交给调用方的东西,只在最外层算数:放在体里照样跑,产出却没人收。
    if (path.length > 0 && node.type === "output") push("error", "output-in-body");
    // 节点类型不在目录里(目录由后端按已装、已启用的插件给)。后端跑到它直接报「未知的节点类型」——
    // 先在清单里说,别等前面几步跑完、花了钱才知道;画布上它也只剩一个裸的 `plugin.包.工具`。
    if (!meta) push("error", "unknown-type");

    // 容器节点自己的 output / condition 在**体内**作用域里解析:看得见的是体里的节点和声明的作用域名。
    const bodyField = bodyKey(registry, node.type);
    const innerGraph = bodyField ? config[bodyField] : undefined;
    const innerIds = new Set(
      innerGraph && typeof innerGraph === "object" && Array.isArray((innerGraph as WorkflowGraph).nodes)
        ? (innerGraph as WorkflowGraph).nodes.map((inner) => inner.id)
        : [],
    );
    const innerScope = meta?.body_scope ?? {};
    const innerNames = new Set([...innerIds, ...bodyScope(registry, node.type)]);
    const innerNodes =
      innerGraph && typeof innerGraph === "object" && Array.isArray((innerGraph as WorkflowGraph).nodes)
        ? (innerGraph as WorkflowGraph).nodes
        : [];
    const innerById = new Map(innerNodes.map((inner) => [inner.id, inner]));
    const innerDisplay = layerDisplayNames(innerNodes, registry);
    // 体是空的(还没建、或一个节点都没有):后端运行前拒。刚拖出来的循环节点就是这样。
    if (bodyField && innerIds.size === 0) push("error", "body-empty", { configKey: bodyField });

    // 必填字段 + 失效引用(逐字段)
    const fieldSpecs = (meta?.config ?? {}) as Record<string, ConfigSpecLike>;
    for (const [key, rawSpec] of Object.entries(fieldSpecs)) {
      const spec = (rawSpec ?? {}) as ConfigSpecLike;
      if (!isWorkflowFieldActive(spec, config, fieldSpecs)) continue;
      if (isWorkflowFieldRequired(spec, config, fieldSpecs) && isEmpty(config[key]) && !dataBound.has(`${node.id}:${key}`)) {
        // AI 生成节点的 provider/model/kind 是**一次选择**的三个产物(选一个生成模型即全部填上),
        // 分开报会变成三条待办、指向三个界面上根本不存在的字段名。归成一条,指向那个选择器。
        if (node.type === "ai_generate" && GENERATE_MODEL_KEYS.has(key)) {
          if (key === "model") push("error", "required-missing", { configKey: "model" });
        } else {
          push("error", "required-missing", { configKey: key });
        }
      }
      // 子图/循环体的 body/output/condition 引用子作用域或内部节点,不拿这一层的节点表判(否则误报)。
      // 但 output / condition 也不是不判:按体内节点 + 声明的作用域名判(与后端 validate_body_graph 的
      // container 同一条)。此前直接跳过,条件循环的条件写错一个节点名,运行时是空串,循环只跑一轮。
      if (isNestedScopeConfig(registry, node.type, key)) {
        if (key === bodyField) continue;
        for (const { ref, sourceId } of extractRefs(config[key])) {
          if (!innerNames.has(sourceId)) push("error", "stale-var", { configKey: key, ref });
          const available = missingScopeField(innerScope, innerIds, sourceId, refField(ref));
          if (available) push("error", "scope-field-missing", { configKey: key, ref, available });
          // 引用体里节点的输出:输出得在、声明的结构里得有那个字段(和后端 _container_output_errors 同一条)。
          const inner = innerById.get(sourceId);
          const problem = inner ? outputProblem(ref.slice(2, -2).trim().split("."), inner, registry) : null;
          if (inner && problem) {
            push("error", problem.kind === "output" ? "output-missing" : "field-missing", {
              configKey: key,
              ref,
              sourceName: innerDisplay.get(inner.id),
              available: outputAvailable(problem, inner, registry),
            });
          }
        }
        continue;
      }
      // 代码字段里的 {{…}} 不是引用:不查失效,只提醒一句它不会被替换(上游的值请接到 input)。
      // 接了数据边就不只是提醒:上游的值整段当成代码跑,后端运行前拒(wfErr_codeFieldBound),这里同一条。
      if (spec.type === "code") {
        if (dataBound.has(`${node.id}:${key}`)) push("error", "code-field-bound", { configKey: key });
        if (extractRefs(config[key]).length > 0) push("warn", "code-template", { configKey: key });
        continue;
      }
      for (const { ref, sourceId } of extractRefs(config[key])) {
        // start 的 *params 通配前缀不算节点 id;引用不存在的节点即失效。
        if (!nodeIds.has(sourceId)) push("error", "stale-var", { configKey: key, ref });
        else if (startParamMissing(sourceId, refField(ref))) push("error", "start-param-missing", { configKey: key, ref });
        const available = missingScopeField(scope, layerIds, sourceId, refField(ref));
        if (available) push("error", "scope-field-missing", { configKey: key, ref, available });
      }
    }

    // 开始节点勾了「必填」的参数(required_params)没有默认值:**不拦运行** —— 点运行时会问(RunParamsDialog),填好的
    // 只带给这一次;后端拿合并了这次参数之后的值按 _start_param_errors 判。此前这里是阻断错误,运行键灰着,
    // 而那一格写的是「运行时填」—— 写着的事做不到。这里只留一句提醒。
    if (node.type === "start") {
      const params = (config.params ?? {}) as Record<string, unknown>;
      const required = Array.isArray(config.required_params) ? config.required_params : [];
      for (const name of required) {
        if (typeof name === "string" && isEmpty(params[name])) push("warn", "start-param-ask-at-run", { configKey: name });
      }
      // 只能从几项里选的参数(param_options),值不在选项里 —— 后端运行前拒(wfErr_startParamNotAnOption)。
      for (const name of startOptionViolations(config)) {
        const options = (config.param_options as Record<string, Array<{ value?: unknown }>>)[name];
        push("error", "start-param-not-an-option", { configKey: name, available: options.map((one) => String(one?.value ?? "")) });
      }
    }

    // 同组(one_of)恰好填一个 —— 与后端 graph_rules.one_of_errors 同一条规矩。前面填的都只是
    // 引用 / 数据边、最后一格作兜底的,不算两个(见 oneOfOverfilled);strict 组(one_of_strict)不放宽。
    for (const group of oneOfGroups(fieldSpecs)) {
      const bound = (key: string) => dataBound.has(`${node.id}:${key}`);
      const filled = group.filter((key) => !isEmpty(config[key]) || bound(key));
      if (oneOfOverfilled(filled, config, bound, isStrictOneOf(group, fieldSpecs))) push("error", "one-of-both", { configKey: filled[0], group });
      if (filled.length === 0) push("error", "one-of-missing", { configKey: group[0], group });
    }

    // 往里走一层。体里的节点和外面一样会缺必填、会引用不存在的东西 —— 只是此前没人看。
    // 体存在哪个字段由声明说(scope.bodyKey),和画布钻进去的是同一个字段,路径因此对得上。
    const key = bodyKey(registry, node.type);
    const body = key ? config[key] : undefined;
    if (body && typeof body === "object" && Array.isArray((body as WorkflowGraph).nodes)) {
      collect(
        body as WorkflowGraph,
        registry,
        ctx,
        issues,
        innerScope,
        [...path, node.id],
        insideName ? `${insideName} › ${nodeName}` : nodeName,
      );
    }

    // 绑定校验(与属性面板 bindingNotice 同源)
    if (node.type === "llm") {
      if (ctx.chatProfilesLoaded && ctx.chatProfileIds.size === 0) push("warn", "no-providers");
      const pid = config.profile_id;
      if (typeof pid === "string" && pid && ctx.chatProfilesLoaded && !ctx.chatProfileIds.has(pid))
        push("error", "provider-missing", { configKey: "profile_id" });
    }
    if (node.type === "ai_generate") {
      const mode = ctx.generationPromptMode?.(config) ?? "required";
      if (mode === "required" && isEmpty(config.prompt) && !dataBound.has(`${node.id}:prompt`)) {
        push("error", "required-missing", { configKey: "prompt" });
      }
      if (drivesDigitalHuman(node.type, config) && isEmpty(config.consent) && !dataBound.has(`${node.id}:consent`)) {
        push("error", "required-missing", { configKey: "consent" });
      }
      const provider = config.provider;
      if (
        typeof provider === "string" &&
        provider &&
        ctx.generationModelsLoaded &&
        !ctx.generationVendors.has(provider)
      )
        push("error", "gen-provider-unconfigured", { configKey: "provider" });
      //: 选的那个模型现在用不了:不能跑(后端照样拒,说为什么);原因、出路在检查器里(ADR 0045 修订之一)
      else if (
        typeof provider === "string" && provider && typeof config.model === "string" && config.model.trim() &&
        !config.model.includes("{{") && !dataBound.has(`${node.id}:model`) &&
        ctx.generationModelsLoaded && ctx.generationModelFound?.(config) === false
      )
        push("error", "gen-model-missing", { configKey: "model" });
    }

    // 一定不会被执行:被会跑的节点引用了就是阻断(和后端运行前那一道对齐),没人引用只是提醒。
    if (neverRun.has(node.id)) {
      const referenced = unwired.get(node.id);
      if (referenced) {
        push("error", "unwired-referenced", {
          referencedBy: referenced.referencedBy.map((id) => layerNames.get(id) ?? id),
          refs: referenced.refs,
        });
      } else {
        push("warn", "disconnected");
      }
    }
  }

  // 节点在、输出不在(`{{t.nokey}}`),或者输出声明了结构、那个字段不在里面 —— 运行时插值成空串。后端运行前拒,这里同一个判据
  // (outputReferenceProblems,契约 contracts/workflow-output-reference-cases.json)。挂在引用方身上。
  const nodeById = new Map(graph.nodes.map((node) => [node.id, node]));
  for (const problem of outputReferenceProblems(graph, registry)) {
    const target = nodeById.get(problem.node)!;
    const source = nodeById.get(problem.source)!;
    const ownName = layerNames.get(target.id) ?? nodeDisplayName(target, registry);
    const located = layerReferences(target, registry).find((one) => one.ref === problem.ref);
    const edge = graph.edges.find(
      (one) => one.kind === "data" && one.target === target.id && `{{${one.source}.${one.source_output}}}` === problem.ref,
    );
    issues.push({
      nodeId: target.id,
      path,
      nodeName: insideName ? `${insideName} › ${ownName}` : ownName,
      nodeType: target.type,
      severity: "error",
      code: problem.kind === "output" ? "output-missing" : "field-missing",
      configKey: located?.targetInput.split(".")[0] ?? edge?.target_input ?? undefined,
      ref: problem.ref,
      sourceName: layerNames.get(source.id),
      available: outputAvailable(problem, source, registry),
    });
  }

  // 数据边:软类型校验(不阻断)。目标输入是强类型槽、上游输出类型又对不上时给提醒。
  for (const edge of graph.edges) {
    if (edge.kind !== "data" || !edge.source_output || !edge.target_input) continue;
    const source = nodeById.get(edge.source);
    const target = nodeById.get(edge.target);
    if (!source || !target) continue;
    const ownName = layerNames.get(target.id) ?? nodeDisplayName(target, registry);
    const targetName = insideName ? `${insideName} › ${ownName}` : ownName;
    // 从开始节点拉出的数据边:`source_output` 就是参数名,同上面 {{start.x}} 那一条。
    if (startParamMissing(source.id, edge.source_output)) {
      issues.push({
        nodeId: target.id,
        path,
        nodeName: targetName,
        nodeType: target.type,
        severity: "error",
        code: "start-param-missing",
        configKey: edge.target_input,
        ref: `{{${source.id}.${edge.source_output}}}`,
      });
    }
    const actual = outputType(registry, source.type, edge.source_output);
    const expected = inputType(registry, target.type, edge.target_input);
    if (!typesCompatible(actual, expected)) {
      issues.push({
        nodeId: target.id,
        path,
        nodeName: targetName,
        nodeType: target.type,
        severity: "warn",
        code: "type-mismatch",
        configKey: edge.target_input,
        expected,
        actual,
      });
    }
  }

}

/** 提示里列的可选项:输出按接点的名字(portNames.outputPortName),结构里的字段按原名。 */
function outputAvailable(
  problem: { kind: "output" | "field"; available: string[] },
  source: WorkflowNodeLike,
  registry: RegistryLike,
): string[] {
  if (problem.kind === "field") return problem.available;
  return problem.available.map((key) => outputPortName(registry, source, key));
}

export function analyzeWorkflow(
  graph: WorkflowGraph,
  registry: RegistryLike,
  ctx: AnalyzeContext,
): Analysis {
  const issues: NodeIssue[] = [];
  collect(graph, registry, ctx, issues);
  const errorCount = issues.filter((i) => i.severity === "error").length;
  const warnCount = issues.length - errorCount;
  return { issues, errorCount, warnCount, runnable: errorCount === 0 };
}

/** `path` 是不是 `layer` 本身或它里面的某一层。 */
function isWithin(path: ScopePath, layer: ScopePath): boolean {
  return path.length >= layer.length && layer.every((id, index) => path[index] === id);
}

/**
 * 画布停在 `layer` 这一层时,每个看得见的节点身上挂哪些问题:这一层自己的节点挂自己的,
 * 更深处的问题挂在通往它的那个容器上(主流程上看得出「循环里有东西要修」,钻进去再看是哪一个)。
 * 别的分支、更外层的问题不在这一层显示 —— 它们在就绪清单里,点一下会带人过去。
 */
export function issuesAtLayer(issues: readonly NodeIssue[], layer: ScopePath): Map<string, NodeIssue[]> {
  const out = new Map<string, NodeIssue[]>();
  for (const issue of issues) {
    if (!isWithin(issue.path, layer)) continue;
    const at = issue.path.length === layer.length ? issue.nodeId : issue.path[layer.length];
    out.set(at, [...(out.get(at) ?? []), issue]);
  }
  return out;
}

/** 一串问题里最重的那一档(角标的颜色)。 */
export function worstSeverity(issues: readonly NodeIssue[]): IssueSeverity {
  return issues.some((issue) => issue.severity === "error") ? "error" : "warn";
}
