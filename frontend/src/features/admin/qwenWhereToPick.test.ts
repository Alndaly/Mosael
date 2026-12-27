import { describe, expect, it } from "vitest";

import { messages } from "@/app/messages";

/** Qwen3-TTS Base 属于克隆组，CustomVoice 在配音和创作页作为独立引擎选择。 */
describe("声音克隆那一节说清 Qwen3-TTS 去哪选", () => {
  it("中文区分 Base 与 CustomVoice 的用途并标明入口", () => {
    const desc = messages["zh-CN"].voiceCloneDesc;
    expect(desc).toContain("Qwen3-TTS Base");
    expect(desc).toContain("Qwen3-TTS CustomVoice");
    expect(desc).toMatch(/CustomVoice[^。]+不克隆/);
    // 真正的入口:剪辑台的「配音」或创作页「语音」。
    expect(desc).toContain("配音");
    expect(desc).toContain("语音");
    // 那个下拉装的是克隆引擎,不是"所有引擎"。
    expect(desc).toContain("克隆引擎");
  });

  it("英文:同一件事,不能只改中文", () => {
    const desc = messages["en-US"].voiceCloneDesc;
    expect(desc).toContain("Qwen3-TTS Base");
    expect(desc).toContain("Qwen3-TTS CustomVoice");
    expect(desc).toMatch(/CustomVoice[^.]+doesn't clone/);
    expect(desc).toContain("Dubbing");
    expect(desc).toContain("Speech");
    expect(desc).toContain("clone engine");
  });

  it("下拉的名字自己就说明是克隆引擎 —— 叫「引擎」会让人以为所有引擎都在这儿切", () => {
    expect(messages["zh-CN"].voiceCloneEngine).toContain("克隆");
    expect(messages["en-US"].voiceCloneEngine).toContain("clone");
  });
});
