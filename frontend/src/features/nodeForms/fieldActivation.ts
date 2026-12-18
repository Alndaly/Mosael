/**
 * 配置字段是否参与当前节点。
 *
 * 条件来自后端节点注册表。表单、就绪检查和动态选项请求都读同一条声明，避免每种节点在
 * 前端各写一段 `if (node.type === ...)`。值没填(缺失、null、空串)时读取父字段声明的 default。两端语义由
 * `contracts/workflow-field-activation.json` 共同校验。
 */
export interface ActivatableFieldSpec {
  default?: unknown;
  active_when?: Record<string, unknown | unknown[]>;
  required_when?: Record<string, unknown | unknown[]>;
  /** 同组的字段恰好填一个(值是组名,后端 NODE_TYPES 的 `one_of`)。 */
  one_of?: string;
  /** 这一组没有「引用在前、兜底在后」:执行器两样都给就报错、不按顺序取(浏览器上传的素材 / 路径)。 */
  one_of_strict?: boolean;
}

export function isWorkflowFieldActive(
  spec: ActivatableFieldSpec | null | undefined,
  config: Record<string, unknown>,
  specs: Record<string, ActivatableFieldSpec | null | undefined>,
): boolean {
  const conditions = spec?.active_when;
  if (!conditions) return true;
  return Object.entries(conditions).every(([key, expected]) => {
    // 「没填」= 键不在、null、空串 —— 和后端、执行体同一个意思(执行体按 `值 or 缺省` 读)。
    const saved = config[key];
    const actual = saved === undefined || saved === null || saved === "" ? specs[key]?.default : saved;
    if (typeof actual === "string" && actual.includes("{{")) return true;
    return Array.isArray(expected) ? expected.includes(actual) : actual === expected;
  });
}

/** 字段在当前节点配置下是否必填；`required_when` 覆盖静态 `required`。 */
export function isWorkflowFieldRequired(
  spec: (ActivatableFieldSpec & { required?: boolean }) | null | undefined,
  config: Record<string, unknown>,
  specs: Record<string, ActivatableFieldSpec | null | undefined>,
): boolean {
  if (!isWorkflowFieldActive(spec, config, specs)) return false;
  if (spec?.required_when) return isWorkflowFieldActive({ active_when: spec.required_when }, config, specs);
  return Boolean(spec?.required);
}

/** 声明了 `one_of` 的字段按组名归拢,顺序是声明的顺序。 */
export function oneOfGroups(specs: Record<string, ActivatableFieldSpec | null | undefined>): string[][] {
  const groups = new Map<string, string[]>();
  for (const [key, spec] of Object.entries(specs)) {
    if (spec?.one_of) groups.set(spec.one_of, [...(groups.get(spec.one_of) ?? []), key]);
  }
  return [...groups.values()];
}

/** 这一组是不是 strict(组里有一格声明了 `one_of_strict`,和后端 graph_rules.one_of_errors 同一个判法)。 */
export function isStrictOneOf(group: readonly string[], specs: Record<string, ActivatableFieldSpec | null | undefined>): boolean {
  return group.some((key) => Boolean(specs[key]?.one_of_strict));
}

/** 整格就是一条引用(`{{上游.输出}}`),没有别的字:运行时它的值全看上游,可能是空的。 */
export function isPureReference(value: unknown): boolean {
  return typeof value === "string" && /^\s*\{\{\s*[\w.-]+\s*\}\}\s*$/.test(value);
}

/**
 * 同组(`one_of`)填了的那几格(按声明顺序)算不算「填了不止一个」。
 *
 * 运行时按声明顺序取**第一个非空值**(与后端 graph_rules.one_of_errors 同一条)。所以前面填了的
 * 都只是一条引用、或接了数据边时,它们在运行时可能是空的 —— 最后那格是兜底,不是冲突:点击节点的
 * 选择器接上游、文字写死一个按钮名,上游没给选择器就按文字点。前面有一格是字面量(或引用里夹着别的字)
 * 才是真的两个都填了,运行时后面那格永远用不上。
 *
 * `strict` 组(isStrictOneOf)不放宽:执行器两样都给就报错,填了两格就是两格。
 */
export function oneOfOverfilled(
  filled: readonly string[],
  config: Record<string, unknown>,
  isBound: (key: string) => boolean = () => false,
  strict = false,
): boolean {
  if (filled.length < 2) return false;
  if (strict) return true;
  return !filled.slice(0, -1).every((key) => isBound(key) || isPureReference(config[key]));
}

/** 同组里排在 `key` 前面、已经填了的那几格(声明顺序)。接了上游(`isBound`)也算填了。 */
function filledBefore(
  key: string,
  specs: Record<string, ActivatableFieldSpec | null | undefined>,
  config: Record<string, unknown>,
  isBound: (key: string) => boolean,
): { group: string[]; strict: boolean; filled: (one: string) => boolean; before: string[] } | null {
  const group = oneOfGroups(specs).find((keys) => keys.includes(key));
  if (!group) return null;
  const filled = (one: string) => isBound(one) || String(config[one] ?? "").trim() !== "";
  return { group, strict: isStrictOneOf(group, specs), filled, before: group.slice(0, group.indexOf(key)).filter(filled) };
}

/**
 * 同组(`one_of`)里**排在前面**的一格已经填了字面量、这一格还空着:表单把它收起来,从源头上填不出两个。
 *
 * 只看前面、只看字面量,和就绪检查同一条规矩(oneOfOverfilled):运行时按声明顺序取第一个非空值,
 * 前面那格只是一条引用或接了上游时,它的值全看上游、可能是空的 —— 后面这格是兜底,得能填。后面那格
 * 填了字面量也不收前面这格:前面这格还可以接上游,把后面那格当兜底。
 *
 * 这一格自己已经填了就**留着** —— 藏起来的话人既看不见也清不掉;真冲突了就绪检查会报。
 *
 * `strict` 组没有兜底:同组别的格(前后、引用还是上游都算)填了,这一格就收起。
 */
export function isTakenByOneOfPeer(
  key: string,
  specs: Record<string, ActivatableFieldSpec | null | undefined>,
  config: Record<string, unknown>,
  isBound: (key: string) => boolean = () => false,
): boolean {
  const found = filledBefore(key, specs, config, isBound);
  if (!found || found.filled(key)) return false;
  if (found.strict) return found.group.some((one) => one !== key && found.filled(one));
  return found.before.some((one) => !isBound(one) && !isPureReference(config[one]));
}

/**
 * 这一格是同组的兜底:前面已经填了几格,而且都只是引用或接了上游 —— 上游给了值就用前面的,
 * 为空时才轮到这一格。表单在这格下面说一句,免得人以为两格会一起生效。
 */
export function isOneOfFallback(
  key: string,
  specs: Record<string, ActivatableFieldSpec | null | undefined>,
  config: Record<string, unknown>,
  isBound: (key: string) => boolean = () => false,
): boolean {
  const found = filledBefore(key, specs, config, isBound);
  if (!found || found.strict || found.before.length === 0) return false;
  return found.before.every((one) => isBound(one) || isPureReference(config[one]));
}
