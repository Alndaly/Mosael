import type { Entity, EntityFocus } from "@/api/client";

/**
 * 引用资产时「这次用它的哪一套」(ADR 0058 §4):设定卡上同名的几张是一套(造型「冬装」、表情「微笑」、氛围「黄昏」),
 * 生成时点名哪一套,后端就先挂那几张、把名字写进描述;没点名的用途整组不挂(entities.mentions)。
 */

/** 一个资产这次点名的那几套:`{用途: 名字}`。 */
export type EntityFocusPick = Record<string, string>;

/** 一个资产某种用途下有名字的那几套(同名只列一次),按设定卡上的先后。没起名的图不算一套。 */
export function focusChoices(entity: Pick<Entity, "references">, role: string): string[] {
  return [...new Set(entity.references.filter((one) => one.role === role && one.label).map((one) => one.label))];
}

/** 随生成请求发出的 `entity_focus`:只发还引用着、确实点了名的那几个 —— 移掉的资产留下的点名不发。 */
export function focusForRequest(mentioned: readonly Pick<Entity, "id">[], focus: EntityFocus): EntityFocus {
  return Object.fromEntries(
    mentioned.flatMap((one) => (Object.keys(focus[one.id] ?? {}).length ? [[one.id, focus[one.id]]] : [])),
  );
}
