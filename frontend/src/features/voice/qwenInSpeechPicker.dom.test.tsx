/** @vitest-environment jsdom */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import React from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";

/** Qwen3-TTS Base 通过本地克隆选取。CustomVoice 是独立的预置音色引擎，使用内置发音人。 */

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

//: 后端 `GET /api/tts/engines` 的真实形状(2026-10-20 实际响应,只留这条测试要的字段)。
const QWEN = {
  id: "builtin:qwentts",
  label: "Qwen3-TTS CustomVoice（本机）",
  needs_key: false,
  needs_voice_id: false,
  voices: ["vivian", "serena", "uncle_fu", "dylan", "eric", "ryan", "aiden", "ono_anna", "sohee"],
  speed_control: "stretch",
  note: "本机运行,不联网、不花钱;9 个预置音色,不需要参考音频。",
  ready: true,
  clones_voices: false,
};
const CLONE = {
  id: "builtin:clone",
  label: "本地音色克隆",
  needs_key: false,
  needs_voice_id: false,
  voices: [],
  speed_control: "native",
  note: "",
  ready: true,
  clones_voices: false,
};
/** 后端按目录翻好的音色:9 个预置音色(`source: "preset"`)—— 一把克隆音色都没有。 */
const QWEN_VOICES = [
  ["vivian", "Vivian(女·明亮)"],
  ["serena", "Serena(女·温柔)"],
  ["uncle_fu", "傅叔叔(男·低沉)"],
  ["dylan", "Dylan(男·京腔)"],
  ["eric", "Eric(男·川渝)"],
  ["ryan", "Ryan(男·英文)"],
  ["aiden", "Aiden(男·美音)"],
  ["ono_anna", "音乃安娜(女·日语)"],
  ["sohee", "Sohee(女·韩语)"],
].map(([id, label]) => voiceOption(id, label, { source: "preset" }));

vi.mock("@/api/client", () => ({
  getTtsConfig: () =>
    Promise.resolve({
      engine: "f5-tts",
      python_path: "",
      pip_index: "",
      worker_ready: true,
      worker_python: "/x/python",
      worker_checked: true,
    }),
  listTtsEngines: () => Promise.resolve([CLONE, QWEN]),
  listTtsModels: () =>
    Promise.resolve([
      { id: "f5-tts", label: "F5-TTS", detail: "d", status: "installed", runtime_ready: true, runtime_checked: true, clones_voices: true },
      { id: "qwen-clone", label: "Qwen3-TTS Base 0.6B", detail: "d", status: "installed", runtime_ready: true, runtime_checked: true, clones_voices: true, needs_reference_text: true },
      { id: "qwen-clone-1.7b", label: "Qwen3-TTS Base 1.7B", detail: "d", status: "installed", runtime_ready: true, runtime_checked: true, clones_voices: true, needs_reference_text: true },
      { id: "qwen-tts", label: "Qwen3-TTS CustomVoice", detail: "d", status: "installed", runtime_ready: true, runtime_checked: true, clones_voices: false },
    ]),
  listTtsVoices: () => Promise.resolve(QWEN_VOICES),
  listVoices: () => Promise.resolve([{ id: "v1", name: "我的音色", reference_text: "今天阳光很好。" }]),
}));

import { SpeechVoiceFields } from "./SpeechVoiceFields";
import { useSpeechVoice } from "./useSpeechVoice";
import { voiceOption } from "@/test/voiceOption";

function Harness() {
  const voice = useSpeechVoice("w1");
  return (
    <div>
      <SpeechVoiceFields voice={voice} />
      <pre data-testid="choice">{JSON.stringify(voice.choice)}</pre>
      <pre data-testid="chosen">{JSON.stringify(voice.voiceChoices)}</pre>
      <button type="button" onClick={() => voice.setEngineVoice("vivian")}>
        pick-vivian
      </button>
    </div>
  );
}

function renderHarness() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>,
  );
}

beforeAll(() => {
  Object.assign(Element.prototype, {
    hasPointerCapture: () => false,
    setPointerCapture: () => {},
    releasePointerCapture: () => {},
    scrollIntoView: () => {},
  });
});

describe("Qwen3-TTS CustomVoice 在配音/合成的引擎选择器里", () => {
  it("选项里有它,选了之后音色是模型的 9 个预置音色", async () => {
    const user = userEvent.setup();
    renderHarness();

    const picker = await screen.findByRole("combobox", { name: "voiceEngine" });
    await waitFor(() => expect(picker).toHaveTextContent("本地音色克隆"));
    await user.click(picker);
    await user.click(await screen.findByRole("option", { name: "Qwen3-TTS CustomVoice（本机）" }));

    await waitFor(() => expect(picker).toHaveTextContent("Qwen3-TTS CustomVoice（本机）"));
    // 音色是模型自带的 9 个,不是配音库里的克隆音色。
    const chosen = JSON.parse(screen.getByTestId("chosen").textContent ?? "[]");
    expect(chosen).toHaveLength(9);
    expect(chosen.every((one: { source: string }) => one.source === "preset")).toBe(true);
  });

  it("克隆引擎可选 F5 和 Qwen Base，选择 Base 时使用配音库的嗓子，CustomVoice 不在此列", async () => {
    const user = userEvent.setup();
    renderHarness();

    const cloneEngine = await screen.findByRole("combobox", { name: "voicePanelCloneEngine" });
    await user.click(cloneEngine);
    const options = (await screen.findAllByRole("option")).map((one) => one.textContent ?? "");
    expect(options.some((label) => label.includes("F5-TTS"))).toBe(true);
    expect(options).toContain("Qwen3-TTS Base 0.6B");
    expect(options).toContain("Qwen3-TTS Base 1.7B");
    expect(options.some((label) => label.includes("CustomVoice"))).toBe(false);
    for (const [label, model] of [["Qwen3-TTS Base 1.7B", "qwen-clone-1.7b"], ["Qwen3-TTS Base 0.6B", "qwen-clone"]]) {
      if (cloneEngine.getAttribute("aria-expanded") !== "true") await user.click(cloneEngine);
      await user.click(await screen.findByRole("option", { name: label }));
      expect(cloneEngine).toHaveTextContent(label);
      const choice = JSON.parse(screen.getByTestId("choice").textContent ?? "{}");
      expect(choice.voice).toEqual({ engine: "builtin:clone", cloned_voice: "v1", model });
    }
  });

  it("选了它不会要求参考音频/克隆音色 —— 那是克隆引擎才有的两格", async () => {
    const user = userEvent.setup();
    renderHarness();

    const picker = await screen.findByRole("combobox", { name: "voiceEngine" });
    await waitFor(() => expect(picker).toHaveTextContent("本地音色克隆"));
    await user.click(picker);
    await user.click(await screen.findByRole("option", { name: "Qwen3-TTS CustomVoice（本机）" }));

    await waitFor(() => expect(screen.queryByLabelText("voicePanelCloneEngine")).toBeNull());
    expect(screen.queryByLabelText("voiceLibraryPick")).toBeNull();
  });

  it("交出去的请求是 qwentts + engine_voice,不带 voice_id / clone_engine;语速照带(后端合成之后变速)", async () => {
    const user = userEvent.setup();
    renderHarness();

    const picker = await screen.findByRole("combobox", { name: "voiceEngine" });
    await waitFor(() => expect(picker).toHaveTextContent("本地音色克隆"));
    await user.click(picker);
    await user.click(await screen.findByRole("option", { name: "Qwen3-TTS CustomVoice（本机）" }));
    await waitFor(() => expect(picker).toHaveTextContent("Qwen3-TTS CustomVoice（本机）"));

    const choice = JSON.parse(screen.getByTestId("choice").textContent ?? "{}");
    // 引擎 id 就是能力表里的 `builtin:qwentts`;音色是预置音色的 id,默认落到第一个(vivian)。
    // **不带参考音频**:这把嗓子是引擎音色(`voice`),不是配音库里的克隆音色(`cloned_voice`)。
    expect(choice.voice).toEqual({ engine: "builtin:qwentts", voice: "vivian" });
    // Qwen3-TTS 的 API 没有语速参数:语速照样交出去,由后端按原速念完再变速(speed_control = stretch),
    // 语速那一格标成「合成后变速」。
    expect(choice.speed).toBe(1);
    expect(screen.getByText("voiceSpeedStretched")).toBeInTheDocument();
  });
});
