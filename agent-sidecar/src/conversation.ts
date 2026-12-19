/**
 * 消息列表里哪些是**对话**,哪些是系统提示和工具表。
 *
 * pi 把这一轮的系统提示和工具表放在消息列表开头的 `system` 消息里(`content` 是提示,`toolsAdded` 是工具),轮中工具有增减
 * 再追加一条。它们属于**这一次运行**:后端每轮重新生成,记忆、技能、项目信息都在里面。所以有两条规矩:
 *   - 存进会话记忆的只有对话(`conversationOf`)。带着旧的那条存下来,下一轮 pi 看到开头已有 `system` 消息就不放新的,
 *     模型读到的永远是第一轮那份;
 *   - 裁早先的消息时它们一条都不能裁(见 compaction.ts 的 `dropOlder`)。裁掉的话,模型突然没有规则,也没有一个工具。
 */
export function isSystemMessage(message: { role?: string }): boolean {
  return message.role === "system";
}

export function conversationOf<T extends { role?: string }>(messages: readonly T[]): T[] {
  return messages.filter((message) => !isSystemMessage(message));
}

/** 调用方交来的会话记忆(JSON 里来的,形状不可信)里的对话;不是数组就是还没有对话。 */
export function storedConversation<T extends { role?: string }>(sessionState: unknown): T[] {
  return Array.isArray(sessionState) ? conversationOf(sessionState as T[]) : [];
}
