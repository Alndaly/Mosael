/** @vitest-environment jsdom */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import React from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { ttsKeys } from "@/api/queryKeys";
import { speechRequest, useSpeechDraft } from "./voicedCreation";
import { voiceOption } from "@/test/voiceOption";
import { SpeechVoiceFields } from "@/features/voice/SpeechVoiceFields";

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

const engine = "builtin:remote";
const first = { connection: "p1", connection_name: "Studio", model: "vendor/alpha+v1", speed_control: "native" };
const second = { ...first, connection: "p2", connection_name: "Work" };
const third = { ...second, model: "beta", speed_control: "stretch" };
const engines = (targets: typeof first[]) => [
  { id: engine, label: "Remote", ready: targets.length > 0, needs_key: true, needs_voice_id: true, speed_control: "native", targets },
];

type LastSpeech = Parameters<typeof useSpeechDraft>[2];

function Harness({ last }: { last: LastSpeech }) {
  const voice = useSpeechDraft("w1", engine, last);
  return (
    <>
      <SpeechVoiceFields voice={voice} hideEngine />
      <output data-testid="blocker">{voice.voiceBlocker}</output>
      <pre data-testid="request">{JSON.stringify(speechRequest(voice, "Hello"))}</pre>
    </>
  );
}

function serve(targets: typeof first[], last: LastSpeech = null) {
  const catalogs: Record<string, string>[] = [];
  vi.stubGlobal("fetch", async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "https://example.org");
    if (url.pathname === "/api/tts/engines") return Response.json(engines(targets));
    if (url.pathname === "/api/tts/voices") {
      const params = Object.fromEntries(url.searchParams);
      catalogs.push(params);
      return Response.json(params.model === "beta"
        ? []
        : [voiceOption(params.connection || "default"), voiceOption("selected", "Selected", { extra: { family: "v1" } })]);
    }
    return Response.json(url.pathname === "/api/settings/tts" ? {} : []);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  render(<QueryClientProvider client={client}><Harness last={last} /></QueryClientProvider>);
  return { client, catalogs, user: userEvent.setup() };
}

function request() {
  return JSON.parse(screen.getByTestId("request").textContent ?? "{}");
}

beforeAll(() => {
  Object.assign(Element.prototype, {
    hasPointerCapture: () => false,
    setPointerCapture: () => {},
    releasePointerCapture: () => {},
    scrollIntoView: () => {},
  });
});
afterEach(() => vi.unstubAllGlobals());

describe("配音的连接与模型", () => {
  it("没有可用连接时不查询音色，只有连接而型号由音色决定时仍绑定该账号", async () => {
    const { client, catalogs } = serve([]);
    await waitFor(() => expect(client.getQueryData(ttsKeys.engines())).toEqual(engines([])));
    expect(screen.getByTestId("blocker")).toHaveTextContent("createEngineNotReady");
    expect(request().voice).toBeNull();
    expect(catalogs).toEqual([]);
    client.setQueryData(ttsKeys.engines(), engines([{ ...first, model: "" }]));
    await waitFor(() => expect(request().voice).toEqual({ engine, voice: "p1", connection: "p1", model: "" }));
    expect(catalogs).toEqual([{ engine, workspace_id: "w1", connection: "p1", model: "" }]);
  });

  it("多项时等用户选择，按连接和模型分别查音色。切换清空旧音色，并使用当前模型的变速方式", async () => {
    const { user, catalogs } = serve([first, second, third]);
    const picker = await screen.findByRole("combobox", { name: "speechConnectionModel" });
    expect(screen.getByTestId("blocker")).toHaveTextContent("speechPickTarget");
    expect(request().voice).toBeNull();
    expect(catalogs).toEqual([]);
    await user.click(picker);
    await user.click(await screen.findByRole("option", { name: /Studio/ }));
    await waitFor(() => expect(request().voice).toEqual({ engine, voice: "p1", connection: "p1", model: first.model }));
    await user.click(screen.getByRole("combobox", { name: "voiceEngineVoice" }));
    await user.click(await screen.findByRole("option", { name: "Selected" }));
    expect(request().voice).toEqual({ engine, voice: "selected", extra: { family: "v1" }, connection: "p1", model: first.model });
    await user.click(picker);
    await user.click(await screen.findByRole("option", { name: /Work.*alpha|alpha.*Work/ }));
    await waitFor(() => expect(request().voice).toEqual({ engine, voice: "p2", connection: "p2", model: second.model }));
    await user.click(picker);
    await user.click(await screen.findByRole("option", { name: /beta/ }));
    const input = await screen.findByLabelText("voiceEngineVoiceId");
    expect(input).toHaveValue("");
    expect(screen.getByText("voiceSpeedStretched")).toBeInTheDocument();
    await user.type(input, "custom");
    expect(request().voice).toEqual({ engine, voice: "custom", connection: "p2", model: "beta" });
    expect(catalogs).toEqual([first, second, third].map(({ connection, model }) => ({ engine, workspace_id: "w1", connection, model })));
  });

  it("只有一个可用目标时选中它，出现新连接不改选，原连接被移除后不能切到剩下的连接", async () => {
    const { client, catalogs } = serve([first]);
    await waitFor(() => expect(request().voice).toEqual({ engine, voice: "p1", connection: "p1", model: first.model }));
    client.setQueryData(ttsKeys.engines(), engines([second, first]));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "speechConnectionModel" })).toHaveTextContent("Studio"));
    client.setQueryData(ttsKeys.engines(), engines([second]));
    await waitFor(() => expect(screen.getByTestId("blocker")).toHaveTextContent("speechTargetUnavailable"));
    expect(request().voice).toBeNull();
    expect(catalogs).toHaveLength(1);
  });

  it("历史记录的显式选择优先于引擎目录顺序，延续语速，旧目标缺失时不查询其他连接", async () => {
    const voice = { engine, voice: "custom", connection: "p2", model: "beta" };
    const last = { id: "last", kind: "speech", provider: engine, request: { voice, speed: 1.25 } };
    const { client, catalogs } = serve([first], last);
    await waitFor(() => expect(screen.getByTestId("blocker")).toHaveTextContent("speechTargetUnavailable"));
    expect(catalogs).toEqual([]);
    expect(request().voice).toBeNull();
    client.setQueryData(ttsKeys.engines(), engines([first, second, third]));
    await waitFor(() => expect(request()).toMatchObject({ voice, speed: 1.25 }));
    expect(screen.getByText("voiceSpeedStretched")).toBeInTheDocument();
    expect(catalogs).toEqual([{ engine, workspace_id: "w1", connection: "p2", model: "beta" }]);
  });
});
