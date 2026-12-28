/**
 * 模型库和工作流库互相跳的那一下(见 ConnectionLibraries):跳过去停到哪一项。`at` 是这一下发生的时刻 —— 同一项再点
 * 一次也要重新停过去(用户可能已经在那个库里走开了)。
 */

/** 模型中心只提供搜索词。工作流可指向文件详情，或为缺失文件提供下载信息。
 *
 * `hash` / `hashType` 是工作流自己声明的 SHA256(有才带):下载时交给插件,下完再算一遍对一对 ——
 * 只有「确认是同一个文件」的来源才该带它。 */
export type ModelFocus =
  | { search: string; model?: never; download?: never }
  | { model: { folder: string; name: string }; download?: never; search?: never }
  | { download: { folder: string; name: string; url?: string; hash?: string; hashType?: string }; model?: never; search?: never };

/** 跳到工作流库:停到这一张(相对 workflows/ 的路径)。 */
export type WorkflowFocus = { path: string };

export type Focused<T> = T & { at: number };
