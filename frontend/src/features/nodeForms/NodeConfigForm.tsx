import React from "react";
import { useQueries } from "@tanstack/react-query";
import { Link2, PenLine, Unlink } from "lucide-react";

import { fetchWorkflowFieldOptions, type AssetCard } from "@/api/client";
import { useI18n } from "@/app/preferences";
import type { MessageKey } from "@/app/messages";
import { CodeEditor } from "@/components/app/code-editor";
import { AssetGridField, assetGridMax, assetGridRoles, type AssetGridModel, type AutoImageRef } from "@/features/nodeForms/AssetGridField";
import { AssetListField } from "@/features/nodeForms/AssetListField";
import { PublishOptionsField } from "@/features/nodeForms/PublishOptionsField";
import { AssetPickerField } from "@/components/app/AssetPickerField";
import { InlineMarkdown } from "@/components/markdown/InlineMarkdown";
import { toPlainText } from "@/components/markdown/inlineSyntax";
import { Input } from "@/components/ui/input";
import { OptionPicker } from "@/components/ui/option-picker";
import { Hint } from "@/components/ui/tooltip";
import { NoteReferenceField } from "@/components/app/NotePickerDialog";
import { canTakeUpstream, fieldDataType } from "@/features/nodeForms/fieldTypes";
import { isOneOfFallback, isTakenByOneOfPeer, isWorkflowFieldActive } from "@/features/nodeForms/fieldActivation";
import { ItemsField, itemsFromValue } from "@/features/nodeForms/ItemsField";
import { JsonField } from "@/features/nodeForms/JsonField";
import { ListField } from "@/features/nodeForms/ListField";
import { MapField } from "@/features/nodeForms/MapField";
import { RefCombobox } from "@/features/nodeForms/RefCombobox";
import { RefEditor } from "@/features/nodeForms/RefEditor";
import { hasReference } from "@/features/nodeForms/refDoc";
import { ScenePropsField, parseIds } from "@/features/nodeForms/ScenePropsField";
import { StartParamsField } from "@/features/nodeForms/StartParamsField";
import { isStageEditor, renderStageEditor } from "@/features/nodeForms/stageEditors";
import { useAllAssetCards } from "@/lib/assetQueries";
import { entryNamedOptions } from "@/lib/entryNames";
import { readSourceAssets, writeSourceAssets } from "@/lib/sourceAssetLines";

import { cn } from "@/lib/utils";

/**
 * **一份节点声明 → 一张表单。** 工作流的节点检查器用它;创意画板上「跑一个工具」的格子也要用它。
 *
 * 字段怎么渲染、下拉从哪来、哪些收进「高级」、哪些此刻不参与,全由后端的字段声明说了算
 * (`type` / `options_from` + `depends_on` / `allow_custom` / `editor` / `advanced` / `active_when` / `one_of`,
 * 见 backend/app/domain/workflows)。**这里不认识任何具体节点**(棘轮 nodeInspectorIsNodeAgnostic):
 * 插件节点是运行时才有的类型,按节点类型写的特例永远覆盖不到它。
 *
 * 宿主相关的两件事由调用方给:字段怎么「接上游」(`binding` —— 工作流里是数据边),以及它自己
 * 认得的特殊字段(`renderOwnField` —— 工作流的循环体概览)。
 */

export interface ConfigSpec {
  /** template(可插 `{{上游.输出}}` 的一段字)/ text(就是一段字,画板上的模板字段)/ string / number /
   *  object / code / asset_list … */
  type?: string;
  description?: string;
  required?: boolean;
  options?: string[];
  /** 清单之外还能不能手填(模型名那种:新模型上线往往早于目录更新)。 */
  allow_custom?: boolean;
  /** 选项的显示名(后端按语言翻好;值照旧是英文的,存进 config 的是它)。 */
  option_labels?: Record<string, string>;
  /** 后端声明的默认值,拿来做占位提示(告诉用户"留空会用什么")。 */
  default?: unknown;
  /** 留空也能跑的专业旋钮 —— 收进折叠的「高级选项」,不在第一眼糊到用户脸上。 */
  advanced?: boolean;
  /** 这个字段的值跟着谁走(后端 NODE_TYPES 声明)。父字段一换,这里的旧值就失效了。 */
  depends_on?: string;
  /** 选项要现查:来源名(后端 field_options)。清单跟着 depends_on 那个字段的值变。 */
  options_from?: string;
  /** 满足这些父字段取值时，本字段才参与表单、选项请求和校验。 */
  active_when?: Record<string, unknown | unknown[]>;
  /** 按所选发布账号的平台能力决定显隐/必填(由宿主解析平台 content_limits)。 */
  active_when_account_capability?: {
    field: string;
    path: string;
    not_in?: unknown[];
    equals?: unknown;
    required_when?: unknown[];
  };
  /** 同组的字段恰好填一个(值是组名)。一格填了,同组其余的就不出现。 */
  one_of?: string;
  /** 素材字段只收哪几种素材(image / video / audio;一种是字符串,几种是列表)—— 选择器只列那几种。 */
  media?: string | string[];
  /** 模板字段要写一段话(提示词):给高一点的编辑框。 */
  multiline?: boolean;
  /** 留空 = 清单里只有一项时就用它(运行时同一条规矩)。表单把那一项显示成当前值,不替人写进配置。 */
  sole_option_default?: boolean;
  /** 界面上叫什么(后端按语言翻好)。 */
  label?: string;
  /** 专用控件(后端 config_editor / 插件的 _config_from_schema 点名):map / json / items / fields / note_ref …… */
  editor?: string;
  /** 一串结构里每一项、一个对象里有哪几格(`editor: "items"` / `"fields"`,见 ItemsField)。 */
  fields?: Record<string, ConfigSpec>;
  /** 一串最少 / 最多几项(插件数组的 minItems / maxItems)。 */
  min_items?: number;
  max_items?: number;
  /** 这一格的控件顺带编辑的另一格:存「哪几行必填」的那一格(开始节点的参数,`editor: "start_params"`)。 */
  required_list?: string;
  /** 同上,存「哪几行只能从几项里选、选项是什么」的那一格(开始节点的 param_options)。 */
  options_map?: string;
  /** 这一格不单独出现:它由那一格的控件一起编辑(开始节点的 required_params 跟着参数的每一行走)。 */
  edited_by?: string;
  /** 这几格(`prompt` / `system`)里 `{{…}}` **引用到的**素材自动并进这一格 ——「引用即发送」
   *  (后端 NODE_TYPES 的 `ref_assets_from`,推导见 binding.with_referenced_assets)。检查器据此在这一格
   *  下面列出自动来的那几处引用(见 workflows/referencedImages),那一格的控件负责摆出来。 */
  ref_assets_from?: string[];
  /** 自动并进这一格时**以什么角色**发(后端 NODE_TYPES 的 `ref_assets_role`)。只有一行一项的素材字段
   *  (`source_assets`,每行 `素材:角色`)声明它;没有它的那一格并进来的就是素材本身(大模型节点那一格)。
   *  用户改过的角色记在 `<这一格>_roles` 里(见 workflows/nodeInspectorGenerate)。 */
  ref_assets_role?: string;
  /** 自动并进这一格之前要过的**能力闸**(后端 NODE_TYPES 的 `ref_assets_gate`):模型不收这个角色就不并。
   *  闸的判据由宿主按所选模型算(见 `assetGridModels`),这一格只说明「有这么一道闸」。 */
  ref_assets_gate?: string;
  /** 值是**行的列表**(生成节点的输入素材,每行 `素材:角色`)。画布上每一行是一个输入口(见 workflows/portNames)。 */
  lines?: boolean;
  /** 这一格里每一项(对象的键、列表的一行)叫什么从哪里取:`generation_parameters` / `source_roles`(见 workflows/portNames)。 */
  entry_labels?: string;
}

// Nested controls (such as MapField rows) own their dimensions and field styling.
export const FIELD_BOX =
  "grid gap-2 [&>span]:flex [&>span]:items-center [&>span]:gap-1 [&>span]:text-ui-sm [&>span]:font-medium [&>span]:text-foreground " +
  "[&_small]:text-ui-xs [&_small]:leading-[1.5] [&_small]:text-muted-foreground " +
  "[&>input]:h-10 [&>input]:w-full [&>input]:rounded-md [&>input]:border [&>input]:border-border [&>input]:bg-field [&>input]:px-2.5 [&>input]:text-ui-sm [&>input]:text-foreground " +
  "[&>textarea]:w-full [&>textarea]:resize-y [&>textarea]:rounded-md [&>textarea]:border [&>textarea]:border-border [&>textarea]:bg-field [&>textarea]:px-2.5 [&>textarea]:py-2 [&>textarea]:text-ui-sm [&>textarea]:text-foreground " +
  "[&>input:focus-visible]:border-primary [&>input:focus-visible]:outline-none " +
  "[&>textarea:focus-visible]:border-primary [&>textarea:focus-visible]:outline-none";

/**
 * 紧凑的一行一项(`compact`):标签在左、控件在右,标签小而淡,说明收进标签的悬停 —— 和生成面板
 * 「参数」弹层里那几行(components/generation/parameterPanel 的 ParameterRow)同一个样子。画板上一格的能力的「参数」
 * 弹层用它:同一份字段渲染,不是工作流检查器那一列带大标签的表单。
 */
export const COMPACT_FIELD_BOX =
  "grid min-w-0 grid-cols-[112px_minmax(0,1fr)] items-center gap-x-3 gap-y-1 " +
  "[&>span]:flex [&>span]:min-w-0 [&>span]:items-center [&>span]:gap-1 [&>span]:text-ui-xs [&>span]:text-muted-foreground " +
  "[&>textarea]:w-full [&>textarea]:resize-y [&>textarea]:rounded-md [&>textarea]:border [&>textarea]:border-border [&>textarea]:bg-field [&>textarea]:px-2.5 [&>textarea]:py-1.5 [&>textarea]:text-ui-sm [&>textarea]:text-foreground " +
  "[&>textarea:focus-visible]:border-primary [&>textarea:focus-visible]:outline-none";

/** 一个现查的清单是空的时候,占位里怎么说(还在查 / 先填哪一格 / 那一格接的是上游 / 真的没有)。 */
export function emptyOptionsHint(t: (key: MessageKey) => string, why: EmptyOptions): string {
  if (why.kind === "pending") return t("wfOptionsLoading");
  if (why.kind === "parent") return t("wfPickParentFirst").replace("{field}", why.parent);
  if (why.kind === "upstream") return t("wfParentFromUpstream").replace("{field}", why.parent);
  return t("wfNoOptions");
}

/** 一串 id 存在配置里的两种形状:真列表(`type: "list"` 的声明,如排除清单),或逗号分隔的一串。 */
function storedIds(value: unknown): string[] {
  return Array.isArray(value) ? value.map(String).filter(Boolean) : parseIds(String(value ?? ""));
}

/** code 字段保持纯编辑器；上游变量不再作为整片提示标签铺在表单下面。 */
function CodeField({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return <CodeEditor value={value} language="python" minHeight={140} onChange={onChange} />;
}

/** 这个节点**此刻**要渲染的字段,分「基础 / 高级」两档,顺序就是后端声明的顺序。

    不参与的字段(`active_when` 不满足)两档都不出现;同组(`one_of`)已经有一格填了的,其余几格也不出现;
    `hidden` 是调用方自己的专区接管的字段;`isBound` 说哪些字段接了上游(那也算填了)。
    分级:留空也能跑的专业旋钮收进「高级」(由后端的 advanced 声明),第一眼只留下决定「这个节点
    在做什么」的字段 —— 十几个采样参数一上来就糊到脸上,新手根本无从下手。 */
export function nodeConfigTiers(
  specs: Record<string, ConfigSpec>,
  config: Record<string, unknown>,
  hidden: (key: string) => boolean = () => false,
  isBound: (key: string) => boolean = () => false,
): { basic: Array<[string, ConfigSpec]>; advanced: Array<[string, ConfigSpec]> } {
  const visible = Object.entries(specs)
    //: 由别的格子的控件一起编辑的(声明 edited_by),不单独出一格 —— 否则同一件事在面板上有两处可改。
    .filter(([, spec]) => !spec?.edited_by)
    .filter(([, spec]) => isWorkflowFieldActive(spec, config, specs))
    .filter(([key]) => !isTakenByOneOfPeer(key, specs, config, isBound))
    .filter(([key]) => !hidden(key));
  return {
    basic: visible.filter(([, spec]) => !spec?.advanced),
    advanced: visible.filter(([, spec]) => Boolean(spec?.advanced)),
  };
}

/** 一个现查的清单**为什么是空的** —— 空下拉要说得出原因,而不是点开一片空白。 */
export type EmptyOptions =
  | { kind: "pending" }
  /** 它跟着的那个字段(`depends_on`)还没填。 */
  | { kind: "parent"; parent: string }
  /** 它跟着的那个字段接的是上游(或是一段 `{{…}}` 引用):清单要到运行时才知道。 */
  | { kind: "upstream"; parent: string }
  | { kind: "none" };

/** 一个现查清单里的选项。除 `value` / `label` 外,来源可以**多带几格**(见 optionBotWrite 的 `bot_id`)。 */
export type DynamicOption = { value: string; label: string; bot_id?: string };

export interface NodeFieldOptions {
  /** 一个字段的下拉选项;返回 null 表示它不是下拉。 */
  dynamicOptions: (key: string, spec?: ConfigSpec) => DynamicOption[] | null;
  /** 现查的清单是空的时候,为什么。 */
  whyEmpty: (key: string) => EmptyOptions;
  /**
   * 存着的值不在清单里时,给这一格一句**更具体的原因**(比如插件工具没在插件页勾选、
   * 连接停用)。不给就退回通用的「记着的那一项不在清单里了」。
   */
  missingText?: (key: string) => string | null;
  /** 素材库里的素材(有素材字段、或宿主说它要时才拉,见 hostNeeds)。 */
  assets: AssetCard[];
}

/**
 * 字段的现查选项。每个声明了 `options_from` 的字段一份查询,父字段(`depends_on`)一换就重查;
 * 素材型字段给工作区素材。`nodeType` / `workflowId` 只是**转给后端**的上下文(插件节点的包名在
 * 类型里、可调用工作流要排掉自己),这里不据此分支。
 */
const NO_HOST_NEEDS: { assets?: boolean } = {};

/**
 * 选项里**自带的伴随几格**:选了某一项时,除了这一格,节点上还有哪一格要跟着一起写。
 *
 * 现在只有一处:飞书「收件人」。它的值是**某个应用眼里**的 open_id / chat_id(open_id 按飞书应用隔离,
 * 同一个人的两串 id 互不通用),而清单本来就是按机器人列出来的(后端 field_options 的
 * `_feishu_bound_users` / `_feishu_chats`)—— 所以"这一项属于哪台"只有**清单**知道:选了 B 的人却让
 * 运行拿 A 去发,飞书直接拒。
 *
 * 落到节点上哪一格:`bot_id` → `bot`(后端 node_types 里那两个会发飞书的节点都声明了这一格,而
 * `feishu_targets` 只有它们用)。表单这一层拿不到整份声明(`fields` 只是当前这一档),所以这条约定写在
 * 这里一处;来源将来多一个时,该由**后端的字段声明**说"哪一格从哪一格来",这张表就该删掉。
 *
 * **清单里没带这一格就什么都不写** —— 按 label 里的机器人名反推是猜,猜错就是发不出去。
 */
function optionBotWrite(options: readonly DynamicOption[], value: string): Record<string, string> | null {
  const bot = String(options.find((option) => option.value === value)?.bot_id ?? "").trim();
  return bot ? { bot } : null;
}

/** 没有自动来的引用时那个空清单:引用不变,控件里的 memo 才不会每次渲染都重算一遍。 */
const NO_REFS: readonly AutoImageRef[] = [];

export function useNodeFieldOptions({
  specs,
  config,
  workspaceId,
  nodeType,
  workflowId = "",
  boundValues = {},
  hostNeeds = NO_HOST_NEEDS,
}: {
  specs: Record<string, ConfigSpec>;
  config: Record<string, unknown>;
  workspaceId: string;
  nodeType: string;
  workflowId?: string;
  /**
   * 宿主**自己渲染**、不走字段声明的控件要的清单。字段声明驱动的那部分(asset 型字段要素材、
   * `options_from` 要现查)这里自己认得出来;宿主另画的专区认不出 —— 生成节点「输入素材」那几格
   * 读的是 `assets`,而这个节点没有一个 asset 型字段,此前于是永远不拉、下拉永远是空的。
   * 由宿主按它此刻**真画着**哪些控件来说,不是一个「总是拉」的开关。
   */
  hostNeeds?: { assets?: boolean };
  /** 接了上游的字段 → 那个上游**此刻**给出的值(画板上场景格给场景 id);说不出(工作流里上游的
   *  输出要运行时才有)就是空串。依赖它的字段按这个值查清单 —— 值在绑定里,不在 config 里。 */
  boundValues?: Record<string, string>;
}): NodeFieldOptions {
  const optionSpecs = Object.entries(specs).filter(([, spec]) =>
    Boolean(spec?.options_from) && isWorkflowFieldActive(spec, config, specs),
  );
  /** 它跟着的那个字段现在是什么值;`upstream` = 值要到运行时才知道(接的上游、或是一段引用)。 */
  const parentOf = (spec?: ConfigSpec): { key: string; value: string; upstream: boolean } => {
    const key = spec?.depends_on ?? "";
    if (!key) return { key, value: "", upstream: false };
    if (key in boundValues) return { key, value: boundValues[key] ?? "", upstream: !boundValues[key] };
    const value = String(config[key] ?? specs[key]?.default ?? "");
    return { key, value, upstream: hasReference(value) };
  };
  const dynamicOptionResults = useQueries({
    queries: optionSpecs.map(([key, spec]) => {
      const parent = parentOf(spec);
      return {
        queryKey: ["workflow-field-options", spec?.options_from, workspaceId, parent.value, nodeType, workflowId, key],
        queryFn: () =>
          fetchWorkflowFieldOptions(String(spec?.options_from), workspaceId, parent.value, {
            nodeType,
            workflowId,
          }),
        // 父字段的值要到运行时才知道:问了也是空清单。
        // 有依赖的清单必须等父字段有值再问。否则后端若把空 parent 当“不过滤”，会先展示一份
        // 看似可选、实际和随后选中的父项不匹配的子清单；也白做一次必然作废的请求。
        enabled: !parent.upstream && (!parent.key || Boolean(parent.value)),
        staleTime: 30_000,
      };
    }),
  });
  //: 按生成选项列的那几项(资产「补全多角度」、说话、对口型)摆成两层名字(ADR 0045);别的选项原样
  const t = useI18n();
  const fetchedOptions = new Map(
    optionSpecs.map(([key], index) => [key, entryNamedOptions(dynamicOptionResults[index]?.data ?? [], t)]),
  );
  const pendingOptions = new Set(
    optionSpecs.filter((_, index) => dynamicOptionResults[index]?.isLoading).map(([key]) => key),
  );
  // 强类型 asset 字段(如 素材转写.asset_id)手动模式下,给工作区素材下拉,免手填 UUID;宿主自己画的素材
  // 挑选(hostNeeds.assets)用的也是这一份。
  const hasAssetField = Object.values(specs).some((spec) => fieldDataType(spec) === "asset");
  //: 下拉在浏览器里按字筛,要的是素材库的完整清单(见 useAllAssetCards):表单里真有素材格时才取。
  const assets = useAllAssetCards({ workspace_id: workspaceId }, { enabled: hasAssetField || Boolean(hostNeeds.assets) });

  /** 一个字段的下拉选项;返回 null 表示它不是下拉。

      **不认识任何具体节点。** 选项从哪来由声明说了算:`options_from` 的去问后端那一个接口
      (清单、依赖谁、怎么过滤都在后端 field_options),asset 型字段给工作区素材。此前这里按
      节点类型写着一串 if —— 插件的包和工具、发布账号、可调用工作流、对话连接与模型各一条,
      而插件节点是**运行时**才有的类型,前端那张表永远覆盖不到它。 */
  const dynamicOptions = (
    key: string,
    spec?: { options_from?: string },
  ): DynamicOption[] | null => {
    if (spec?.options_from) {
      return fetchedOptions.get(key) ?? [];
    }
    // asset 型字段:工作区素材下拉(label 用素材名,回退原始文件名)。按**数据类型**给,
    // 不按节点 —— 任何声明成 asset 的字段都该能挑素材。
    if (fieldDataType(spec as ConfigSpec | undefined) === "asset") {
      // 声明了素材种类的只列那几种:转 GIF 只收视频,转写只收音频和视频(一种是字符串,几种是列表)
      const declared = (spec as ConfigSpec | undefined)?.media;
      const media = declared === undefined ? [] : Array.isArray(declared) ? declared : [declared];
      return assets.items
        .filter((asset) => media.length === 0 || media.includes(asset.kind))
        .map((asset) => ({
          value: asset.id,
          label: asset.name || asset.original_filename,
        }));
    }
    return null;
  };

  const whyEmpty = (key: string): EmptyOptions => {
    const spec = specs[key];
    const parent = parentOf(spec);
    const parentName = parent.key ? String(specs[parent.key]?.label || parent.key) : "";
    if (parent.upstream) return { kind: "upstream", parent: parentName };
    if (pendingOptions.has(key) || (fieldDataType(spec) === "asset" && !assets.complete && !assets.isError)) return { kind: "pending" };
    if (parent.key && !parent.value) return { kind: "parent", parent: parentName };
    return { kind: "none" };
  };

  return { dynamicOptions, whyEmpty, assets: assets.items };
}

/** 字段「接上游」的那一半,由宿主给。工作流里上游是图里别的节点的输出,连法是数据边;
 *  画板上是连进来的那几格(便签、文档、图片……),见 boards/ActionComposer。 */
export interface FieldBinding {
  /** 这个字段能不能接上游。不给 = 除对象字段外都能(工作流);画板上只有上游里有接得上的才能。 */
  canBind?: (key: string) => boolean;
  isBound: (key: string) => boolean;
  setBound: (key: string, bound: boolean) => void;
  /** 接上之后,这一格显示什么(挑哪个上游)。 */
  renderBound: (key: string) => React.ReactNode;
}

/** 素材 id → 名字(取自同一份下拉清单);认不出就显示 id 本身。 */
function labelOfAsset(assetId: string, options: DynamicOption[] | null): string {
  if (!assetId) return "";
  return options?.find((one) => one.value === assetId)?.label ?? assetId;
}

export function NodeConfigForm({
  fields,
  config,
  workspaceId,
  variables,
  fieldVariables,
  fieldOptions,
  onSetConfig,
  onTypeConfig,
  onPatchConfig,
  binding,
  renderOwnField,
  autoImages = {},
  refName,
  assetGridModels = {},
  references = false,
  compact = false,
}: {
  /** 要渲染的字段(nodeConfigTiers 的一档)。 */
  fields: Array<[string, ConfigSpec]>;
  config: Record<string, unknown>;
  workspaceId: string;
  /** 模板 / 映射字段里能插的变量(`{{上游.输出}}`)。 */
  variables: string[];
  /** 个别字段看得见的变量跟整个节点不一样时,按字段给:容器的 output / condition 读的是体内那份上下文。 */
  fieldVariables?: Partial<Record<string, string[]>>;
  fieldOptions: NodeFieldOptions;
  /** 离散的一步(换下拉、挑素材)。 */
  onSetConfig: (key: string, value: unknown) => void;
  /** 打字(一串连发):宿主可以把它在撤销历史里塌成一条。 */
  onTypeConfig: (key: string, value: unknown) => void;
  /** 一个控件一次改好几格(开始节点的参数连同必填清单):一次交给宿主,撤销一步退回。`typing` 同 onTypeConfig,
   *  连发的那一串按 `owner`(那个控件所在的字段)塌成一条。 */
  onPatchConfig: (owner: string, patch: Record<string, unknown>, typing: boolean) => void;
  binding?: FieldBinding;
  /** 宿主自己认得的字段;返回 null 就按声明渲染。 */
  renderOwnField?: (key: string, spec: ConfigSpec) => React.ReactNode | null;
  /** 「引用即发送」自动来的那几处引用,按字段给(见 workflows/referencedImages)。只有宿主认识这张图,
   *  所以由它算好交下来;这一层只管把它摆到对应那一格的控件上。 */
  autoImages?: Record<string, readonly AutoImageRef[]>;
  /** 素材格里一处上游引用叫什么,用的是宿主的引用目录。 */
  refName?: (reference: string) => string;
  /** 「一次挑一组素材」那一格(声明 `editor: "asset_grid"`)按**所选模型**算出来的角色事实:
   *  哪几种角色收得下(声明里的 `ref_assets_gate`)、每个角色最多几份、槽位叫什么。控件不认识模型,
   *  所以由宿主算好交下来 —— 和 `autoImages` 同一种交法。没给 = 认不出模型(角色一律不下结论)。 */
  assetGridModels?: Record<string, AssetGridModel>;
  /** 这个宿主里值能不能是一段 `{{上游.输出}}` 引用。工作流能(引擎对每个值都插值,循环体里的
   *  `{{loop.item.…}}` 也只能这么写);画板、插件的「试一下」不能 —— 那里的值就是字面量。
   *  能的话,挑东西的下拉在清单之外也收引用,并把上游的输出列在清单后面。 */
  references?: boolean;
  /** 一行一项的紧凑排法(见 COMPACT_FIELD_BOX):画板的「参数」弹层。缺省是检查器那一列。 */
  compact?: boolean;
}) {
  const t = useI18n();
  //: 紧凑排法里控件用 sm 档 —— 和生成面板「参数」弹层里的下拉同高。
  const size = compact ? "sm" : undefined;
  const setConfig = onSetConfig;
  const typeConfig = (key: string) => (value: unknown) => onTypeConfig(key, value);

  /** 哪些动态下拉允许手填值。

      素材/账号/音色这类**资源**是闭集:填一个不存在的 id 只会在运行时报错,所以下拉即全集。
      模型名不是:供应商上新模型往往早于我们的目录更新,只给下拉等于把人堵在「列表里没有、
      于是填不进去」的死角里。 */
  //: 清单之外还能不能手填,由**声明**说了算(后端 allow_custom)——此前是按字段名猜 key === "model"。
  const allowsCustomValue = (spec?: ConfigSpec) => Boolean(spec?.allow_custom);

  /** 现查的清单是空的:占位里说为什么(还在查 / 先填哪一格 / 那一格接的是上游 / 真的没有)。 */
  const emptyHint = (key: string): string => emptyOptionsHint(t, fieldOptions.whyEmpty(key));

  //: 同组(one_of)的兜底那一格要认出来:按这一档要渲染的字段找同组。前面那格只是引用 / 接了上游时它才露出来,
  //: 而露出来的同组格和它在同一份声明里。
  const fieldSpecs = Object.fromEntries(fields);

  /**
   * **一次挑一组素材的那一格** —— 全仓只有这一个控件(后端的字段声明点名 `editor: "asset_grid"`,
   * 见 nodeForms/AssetGridField 与后端 tests/test_asset_group_fields_use_the_shared_grid.py)。
   *
   * 这一层只做「声明 → 控件参数」的翻译,不认任何节点:
   * - **值编码**:`lines` 声明了就是一行一条 `素材id:角色`(写回**行的列表**),否则是逗号分隔的素材 id 串;
   * - **角色**:`entry_labels: "source_roles"` 的格子才有,词表从那一份声明取(lib/sourceFrames);模型收
   *   哪几种由宿主按声明里的 `ref_assets_gate` 算好交下来(`assetGridModels`);
   * - **媒介**:`media` 声明哪几类就只收哪几类(没声明 = 都收,带角色的格子按那个角色要的那一类);
   * - **两份记账**:`<字段>_excluded`(点名不要的自动引用)和 `<字段>_roles`(改过角色的自动引用)
   *   —— 和值那一格同一份行编码,一起交给宿主(一次改两格,撤销一步退回)。
   */
  const assetGridField = (key: string, spec: ConfigSpec, value: unknown, insertable: string[]) => {
    //: 宿主交下来的模型事实**只在声明了能力闸的格子上作数**(`ref_assets_gate`):没声明闸的格子不按模型
    //: 收窄 —— 它并进来的东西本来就不经闸(大模型节点那一格只是多带一张图)。
    const model = spec.ref_assets_gate ? assetGridModels[key] : undefined;
    const roles = assetGridRoles(spec.entry_labels, model, t);
    const defaultRole = String(spec.ref_assets_role ?? "").trim();
    //: 用户把哪一处自动来的引用改成了什么角色(一条一个 `引用路径:角色`)。
    const overrides = Object.fromEntries(
      readSourceAssets(config[`${key}_roles`])
        .filter((one) => one.role)
        .map((one) => [one.value, one.role]),
    );
    const writeOverrides = (next: Record<string, string>) =>
      onPatchConfig(
        key,
        { [`${key}_roles`]: writeSourceAssets(Object.entries(next).map(([value, role]) => ({ value, role }))) },
        false,
      );
    return (
      <AssetGridField
        value={value}
        workspaceId={workspaceId}
        lines={Boolean(spec.lines)}
        roles={roles}
        media={spec.media === undefined ? null : Array.isArray(spec.media) ? spec.media : [spec.media]}
        defaultRole={defaultRole}
        max={assetGridMax(roles)}
        refs={autoImages[key] ?? NO_REFS}
        refName={refName}
        excluded={storedIds(config[`${key}_excluded`])}
        onExcludedChange={(next) => onPatchConfig(key, { [`${key}_excluded`]: next }, false)}
        roleOverrides={overrides}
        onRoleOverrideChange={
          defaultRole
            ? (path, role) => {
                const next = { ...overrides };
                //: 改回声明里的默认角色 = 不留这一条 —— 「没记在这里的就是默认」这句话要一直是真的。
                if (role === defaultRole) delete next[path];
                else next[path] = role;
                writeOverrides(next);
              }
            : undefined
        }
        //: 一行一项的格子还能**手填一处上游输出**:工作流里这一格常常接的是上游那一刻给的素材。
        variables={spec.lines && references ? insertable : []}
        onChange={(next) => setConfig(key, next)}
      />
    );
  };

  /** 一个配置字段的渲染。 */
  const renderField = ([key, spec]: [string, ConfigSpec]) => {
          // 调用方自己渲染的字段(工作流的循环体 / 子图概览):表单不认识它们是什么。
          const own = renderOwnField?.(key, spec);
          if (own !== null && own !== undefined) return <React.Fragment key={key}>{own}</React.Fragment>;
          const value = config[key];
          const insertable = fieldVariables?.[key] ?? variables;
          const isObject = spec?.type === "object";
          const isAssetList = spec?.type === "asset_list";
          const options = spec?.options
            ? spec.options.map((option) => ({ value: option, label: spec.option_labels?.[option] ?? option }))
            : fieldOptions.dynamicOptions(key, spec);
          // 标签由节点声明提供(后端内置节点和运行时插件走同一份接口),最后才退到裸键名。
          const declaredLabel = String((spec as { label?: unknown } | undefined)?.label ?? "").trim();
          // ComfyUI 式:非 object 字段都可切到"连接"(值从上游来,而不是手填)。上游是什么、怎么挑,
          // 由调用方的 binding 说 —— 工作流里是数据边。哪些字段能接见 canTakeUpstream(画布画输入口判的是同一条)。
          //: 代码字段不接上游:上游的值会整段变成代码(后端校验同样拦),上游的值接到节点的 input。
          const canConnect = Boolean(binding) && canTakeUpstream(spec) && (binding?.canBind?.(key) ?? true);
          const connected = canConnect && Boolean(binding?.isBound(key));
          //: 代码字段**已经**接上了(智能体改的、旧图):后端运行前拒(wfErr_codeFieldBound)。开关是收着的,
          //: 不给个断开的入口的话,这一格就再也解不开 —— 就绪清单指过来,人在这里却无事可做。
          const codeBound = spec?.type === "code" && Boolean(binding?.isBound(key));
          return (
            <div
              className={compact ? COMPACT_FIELD_BOX : FIELD_BOX}
              key={key}
              data-field-key={key}
              role="group"
              aria-label={declaredLabel || key}
              aria-required={spec?.required || undefined}
            >
              <span>
                {/* 紧凑版不摆字段说明,悬停名字时给;说明只挂在名字上,不罩住右边的切换钮。 */}
                <Hint label={compact && spec?.description ? toPlainText(spec.description) : undefined}>
                  <span>{declaredLabel || key}</span>
                </Hint>
                {spec?.required ? <em className="font-bold not-italic text-destructive">*</em> : null}
                {canConnect && (
                  <Hint label={t("wfInputModeHint")}>
                  <button
                    type="button"
                    data-input-mode=""
                    className={cn(
                      "ml-auto inline-flex cursor-pointer items-center gap-1 rounded-full border border-border bg-transparent px-1.5 py-px text-ui-2xs font-medium text-muted-foreground transition-[border-color,color,background] duration-100 hover:border-border-strong hover:text-foreground",
                      connected && "border-[color-mix(in_srgb,var(--primary)_45%,transparent)] bg-[color-mix(in_srgb,var(--primary)_10%,transparent)] text-primary hover:text-primary",
                    )}
                    aria-pressed={connected}
                    onClick={(event) => {
                      event.preventDefault();
                      binding?.setBound(key, !connected);
                    }}
                  >
                    {connected ? <Link2 size={11} /> : <PenLine size={11} />}
                    {connected ? t("wfInputRef") : t("wfInputManual")}
                  </button>
                  </Hint>
                )}
              </span>
              {connected ? (
                <div className="relative pl-3 before:absolute before:left-0 before:top-1/2 before:h-[7px] before:w-[7px] before:-translate-y-1/2 before:rounded-full before:bg-primary before:content-[''] [&_:where(button,[role=combobox])]:w-full">
                  {binding?.renderBound(key)}
                </div>
              ) : spec?.editor === "start_params" && spec.required_list ? (
                // 开始节点的启动参数:一行一个(名字、默认值、必填)。必填、选项存在声明点名的那几格里,和这一格一起交出去 ——
                // 改名、删行时跟着那一行走。值那格只是默认值(声明了选项的是下拉):开始节点是入口,没有上游可接。
                <StartParamsField
                  params={value}
                  required={config[spec.required_list]}
                  options={spec.options_map ? config[spec.options_map] : undefined}
                  workspaceId={workspaceId}
                  onChange={(next, typing) =>
                    onPatchConfig(
                      key,
                      {
                        [key]: next.params,
                        [String(spec.required_list)]: next.required,
                        //: 选项那一格没声明过、这次也没有的,不凭空写一个空对象进去。
                        ...(spec.options_map && (spec.options_map in config || Object.keys(next.options).length > 0)
                          ? { [spec.options_map]: next.options }
                          : {}),
                      },
                      typing,
                    )
                  }
                />
              ) : isStageEditor(spec?.editor) ? (
                // 主控件类的编辑器(打光的方向球、裁切框、重绘的蒙版):一个控件改好几格(那几格都 `edited_by` 这一格),见 stageEditors。
                // 底图是 `asset_id` 那一格填的素材;接的是上游(`{{…}}`)时没有,控件照样能用。
                renderStageEditor(spec?.editor, config, (values) => onPatchConfig(key, values, false), {
                  workspaceId,
                  imageAssetId: plainAssetId(config.asset_id),
                })
              ) : spec?.editor === "asset_grid" ? (
                // 一次挑一组素材:紧凑的格子(挑、拖排序、直接传、自动引用单独一行),由**后端的字段声明**
                // 点名(editor: "asset_grid"),不是一个手填引用的文本框。值是逗号分隔的素材 id 串、还是
                // 一行一条 `素材id:角色`,由声明决定(见上面那个 assetGridField);接上游(`{{上游}}`)的那
                // 一半由外面裹的绑定钮管,一行一项的格子还多一条「再加一份」的手填入口。
                assetGridField(key, spec, value, insertable)
              ) : String((spec as { editor?: unknown } | undefined)?.editor ?? "") === "asset_picker" ? (
                // 一份成片:**和发布页「成片素材」同一个控件** —— 一颗按钮点开挑素材的弹窗。
                // 由后端的字段声明点名(editor: "asset_picker"),这里不认节点类型。
                <AssetPickerField
                  workspaceId={workspaceId}
                  value={String(value ?? "")}
                  label={labelOfAsset(String(value ?? ""), options)}
                  placeholder={t("publishPickAsset")}
                  onChange={(assetId) => setConfig(key, assetId)}
                />
              ) : String((spec as { editor?: unknown } | undefined)?.editor ?? "") === "publish_options" ? (
                // 发布节点的**平台选项**:跟着同一节点上选的账号走(由后端的字段声明点名,不在这里认节点类型)。
                <PublishOptionsField
                  workspaceId={workspaceId}
                  accountId={String(config.account_id ?? "")}
                  value={value}
                  onChange={(next) => setConfig(key, next)}
                />
              ) : String((spec as { editor?: unknown } | undefined)?.editor ?? "") === "note_ref" ? (
                // 和下面的 scene_models 同一条:挑笔记这个控件由**后端的字段声明**点名。
                <NoteReferenceField workspaceId={workspaceId} value={String(value ?? "")} onChange={next => setConfig(key, next)} />
              ) : String((spec as { editor?: unknown } | undefined)?.editor ?? "") === "scene_models" ? (
                // 专用控件由**后端的字段声明**点名(editor: "scene_models"),不是这里按
                // 节点类型 + 字段名认出来的 —— 后者是这份注册表一直在消灭的那种手抄表。
                <ScenePropsField workspaceId={workspaceId} value={String(value ?? "")} onChange={next => setConfig(key, next)} />
              ) : String((spec as { editor?: unknown } | undefined)?.editor ?? "") === "id_list" ? (
                // 挑几个(生成节点点名资产库里的人物 / 场景 / 道具):和一串素材同一个控件,选项来自 options_from。
                // 存的是一串 id;手写的逗号分隔也认(值可能来自上游插值)。
                <AssetListField
                  value={Array.isArray(value) ? value : parseIds(String(value ?? ""))}
                  options={options ?? []}
                  onChange={(next) => setConfig(key, next)}
                />
              ) : isAssetList ? (
                // 一串素材:挑出来的一排标签 + 再加一份,不是一个写着 `[]` 的 JSON 框
                <AssetListField value={value} options={options ?? []} onChange={(next) => setConfig(key, next)} />
              ) : spec?.type === "list" && spec.options && options ? (
                // 一串、每一项只能是这几个值之一(插件数组的 items.enum):多选 —— 挑出来的一排,同一个控件
                <AssetListField
                  value={value}
                  options={options}
                  addLabel={t("wfListPickMore")}
                  onChange={(next) => setConfig(key, next)}
                />
              ) : spec?.options && options ? (
                // 固定选项:闭集给纯下拉;声明了 allow_custom 的(逐镜决定的 source_group / render ——
                // 值常是上游的 `{{…}}`)走「值或上游输出」那一版,否则引用在纯下拉里显示成空白,也填不回去。
                !allowsCustomValue(spec) ? (
                  <OptionPicker
                    value={String(value ?? spec.default ?? "")}
                    onChange={(next) => setConfig(key, next)}
                    options={options}
                    placeholder={t("wfPickOption")}
                    size={size}
                  />
                ) : (
                  <RefCombobox
                    value={String(value ?? spec.default ?? "")}
                    options={options}
                    variables={references ? insertable : []}
                    placeholder={t("wfPickOption")}
                    size={size}
                    onValueChange={(next) => setConfig(key, next)}
                  />
                )
              ) : options ? (
                // 现查的清单(场景、镜头、项目、时间线、账号、音色、素材……):**挑一个**,不是抄一串 id。
                (() => {
                  const current = String(value ?? spec?.default ?? "");
                  //: 留空 = 唯一的那一项(sole_option_default):显示成当前值,不写进配置 —— 运行时同一条规矩。
                  const shown =
                    !current && spec?.sole_option_default && options.length === 1 ? options[0].value : current;
                  const placeholder = options.length > 0 ? t("wfPickOption") : emptyHint(key);
                  // 清单之外还收什么:声明了 allow_custom 的(模型名)什么都收;能写引用的宿主里收引用 ——
                  // 上游的输出列在清单后面,挑现成的是常态(见 RefCombobox)。
                  if (allowsCustomValue(spec) || references) {
                    return (
                      <RefCombobox
                        value={shown}
                        options={options}
                        variables={references ? insertable : []}
                        literal={allowsCustomValue(spec)}
                        //: 清单是值的唯一来源时,存下来的值不在清单里要说得出来(见 RefCombobox 的 missingText)
                        //: —— 但不能在清单还没到的时候说:加载中 / 素材库还在翻页都还不知道有没有它。
                        missingText={
                          fieldOptions.whyEmpty(key).kind === "pending"
                            ? null
                            : (fieldOptions.missingText?.(key) ?? t("wfValueNotInList"))
                        }
                        placeholder={placeholder}
                        size={size}
                        onValueChange={(next) => {
                          //: 选项里带着"这是哪台机器人"时(Target 那一格),连同节点上 `bot` 一起写 ——
                          //: 一次交给宿主,撤销一步退回(见 optionBotWrite)。
                          const companion = optionBotWrite(options, next);
                          if (companion) onPatchConfig(key, { [key]: next, ...companion }, false);
                          else setConfig(key, next);
                        }}
                      />
                    );
                  }
                  // 画板、插件的「试一下」:值只能是清单里的一项 —— 标准下拉,项多了自动换成能搜的那一版。
                  return (
                    <OptionPicker
                      value={shown}
                      onChange={(next) => setConfig(key, next)}
                      options={options}
                      placeholder={placeholder}
                      disabled={options.length === 0}
                      size={size}
                    />
                  );
                })()
              ) : isObject ? (
                // 「名字 → 值」的映射给一行一对的编辑器,值那格能从上游输出里挑;
                // 真正自由结构的(json_schema)才留原始 JSON。哪种由声明说了算,见后端 config_editor。
                String((spec as { editor?: unknown } | undefined)?.editor ?? "") === "json" ? (
                  <JsonField value={value} onChange={(parsed) => setConfig(key, parsed)} />
                ) : (
                  <MapField
                    value={value}
                    variables={insertable}
                    onChange={typeConfig(key)}
                  />
                )
              ) : spec?.type === "list" ? (
                // 一串值(插件的数组入参):每一项一行,能挑上游输出;每一项是一块结构的,一项一张卡、按声明的几格填;
                // 说不清每一项有哪几格的才给写数组的 JSON 框。哪种由后端的声明说(editor),见 plugins.nodes 的
                // _config_from_schema。整格是一段 `{{…}}` 引用的(智能体写的、手填的)照旧显示那段引用 —— 卡片摆不出它。
                (spec.editor === "items" || spec.editor === "json") && typeof value === "string" && hasReference(value) ? (
                  <RefEditor rows={1} value={value} onChange={typeConfig(key)} variables={insertable} label={declaredLabel || key} />
                ) : spec.editor === "items" && spec.fields && itemsFromValue(value) ? (
                  <ItemsField
                    value={value}
                    fields={spec.fields}
                    minItems={spec.min_items}
                    maxItems={spec.max_items}
                    variables={insertable}
                    onChange={(next) => setConfig(key, next)}
                  />
                ) : spec.editor === "items" || spec.editor === "json" ? (
                  // 存着的不是「一串对象」(形状写错了):原样摆进 JSON 框改,不在卡片里把它丢掉
                  <JsonField value={value} empty={[]} onChange={(parsed) => setConfig(key, parsed)} />
                ) : (
                  <ListField
                    value={value}
                    variables={insertable}
                    maxItems={spec.max_items}
                    onChange={(next) => setConfig(key, next)}
                  />
                )
              ) : spec?.type === "code" ? (
                <>
                  {codeBound && (
                    <button
                      type="button"
                      data-code-bound=""
                      className="inline-flex cursor-pointer items-center gap-1 self-start rounded-md border border-destructive/40 bg-destructive/10 px-1.5 py-0.5 text-left text-ui-2xs text-destructive transition-colors hover:bg-destructive/15"
                      onClick={() => binding?.setBound(key, false)}
                    >
                      <Unlink size={11} className="shrink-0" />
                      {t("wfCodeFieldBoundUnbind")}
                    </button>
                  )}
                  <CodeField value={String(value ?? "")} onChange={typeConfig(key)} />
                </>
              ) : spec?.type === "text" ? (
                // 一段字,没有引用:创意画板上的模板字段就是这一种(后端 boards.transforms.board_config_view)——
                // 画板上没有「上游的输出」可引用,上游是连进来的格子,`{{…}}` 不该出现在创作者面前。
                <textarea
                  rows={spec?.multiline ? 4 : 2}
                  value={String(value ?? "")}
                  placeholder={spec?.default ? String(spec.default) : ""}
                  onChange={(event) => typeConfig(key)(event.target.value)}
                />
              ) : spec?.type === "template" ? (
                // 模板字段:多行,而且里面的 `{{上游.输出}}` 显示成**可整体删除的标签** ——
                // 纯文本时退格会把它咬成 `{{llm-1.tex`,而半截引用在运行前看不出错。
                <RefEditor
                  rows={spec?.multiline ? 4 : 2}
                  value={String(value ?? "")}
                  onChange={typeConfig(key)}
                  variables={insertable}
                  placeholder={spec?.description ? undefined : t("wfRefEditorHint")}
                  label={declaredLabel || key}
                />
              ) : (
                // string / number 是单行值,以前也铺成可拖拽的多行文本域 —— 于是同一个面板里
                // 并排出现三种控件(Select / Combobox / 带拖拽手柄的文本域),看着像没做完。
                // 控件跟着字段声明的类型走。
                <Input
                  // 数字字段也是 text:引擎对每个字段都插值,`{{source_video.width}}` 在这里合法
                  // (官方模板就这么写)。type="number" 会把它当非法值显示成空,看着像没填,
                  // 顺手填个数就把引用覆盖了。inputMode 仍然给触控键盘弹数字键盘。
                  type="text"
                  size={size}
                  inputMode={spec?.type === "number" ? "decimal" : undefined}
                  value={String(value ?? "")}
                  placeholder={spec?.default ? String(spec.default) : ""}
                  onChange={(event) => typeConfig(key)(event.target.value)}
                />
              )}
              {/* 一行一项的素材格:声明里那段说的是手填时的行格式,这里挑素材用不上。 */}
              {spec?.description && !compact && !(spec.editor === "asset_grid" && spec.lines) && (
                <small>
                  <InlineMarkdown text={spec.description} />
                </small>
              )}
              {isOneOfFallback(key, fieldSpecs, config, (one) => Boolean(binding?.isBound(one))) && (
                //: 运行时同组按顺序取第一个非空值:前面那格接的是上游,这一格只在上游为空时生效。
                //: 不说的话,人会以为两格一起起作用(先按选择器、再按文字)。
                <small data-one-of-fallback="">{t("wfOneOfFallbackHint")}</small>
              )}
            </div>
          );
  };

  return <>{fields.map(renderField)}</>;
}

/** 一格里填的是一份素材的 id(不是接上游的 `{{…}}` 模板、也不是空的)就交回它。 */
function plainAssetId(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() && !value.includes("{{") ? value.trim() : undefined;
}
