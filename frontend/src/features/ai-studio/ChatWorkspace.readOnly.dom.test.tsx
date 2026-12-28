/** @vitest-environment jsdom */

/**
 * 同事共享来的对话**只能看**(后端 domain/agent/sessions 的写闸,`is_mine: false` 是它给的答案)。
 *
 * 输入区换成一句只读说明 —— 输入框、模型、会话设置、附件都在输入区里,一起不给;排队条和拍板的按钮也是
 * 主人的。消息照看,待拍板的卡照看(只是没有按钮)。
 */

import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { adoptAgentSession } from "@/features/agent/sessionSelection";

const mocks = vi.hoisted(() => ({
  isMine: false,
  admin: false,
  pendingDecisions: vi.fn((_props: { readOnly?: boolean }) => null),
}));

vi.mock("@/api/client", () => ({
  isNotFound: () => false,
  API_BASE: "http://backend.test",
  getAuthToken: () => null,
  getMe: async () => ({ is_deployment_admin: mocks.admin }),
  agentManifest: vi.fn(async () => ({ version: "1" })),
  listAgentTools: vi.fn(async () => []),
  listAgentSessions: vi.fn(async () => [{ id: "s1", workspace_id: "w1", home_kind: "studio", home_id: "", home_name: "", home_state: "ok", title: "同事的脚本讨论", is_mine: mocks.isMine }]),
  createAgentSession: vi.fn(),
  updateAgentSession: vi.fn(),
  getAgentSession: vi.fn(async () => ({ id: "s1", workspace_id: "w1", home_kind: "studio", home_id: "", home_name: "", home_state: "ok", title: "同事的脚本讨论", status: "idle", is_mine: mocks.isMine })),
  listAgentMessages: vi.fn(async () => []),
  listAgentQueue: vi.fn(async () => []),
  listAgentUsageEvents: vi.fn(async () => []),
  sendAgentMessage: vi.fn(),
  compactAgentSession: vi.fn(),
  dropQueuedMessage: vi.fn(),
  steerQueuedMessage: vi.fn(),
  stopAgentSession: vi.fn(),
}));
vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key }));
vi.mock("@/features/agent/composerAttachments", () => ({
  textAttachmentBlock: () => "",
  useComposerAttachments: () => ({
    isEmpty: true,
    files: [],
    media: [],
    chips: [],
    uploading: false,
    previewModal: null,
    onPaste() {},
    drop: { handlers: {}, overlay: null },
    accept() {},
    clear() {},
  }),
}));
vi.mock("@/features/agent/ChatComposer", () => ({
  ChatComposer: () => <textarea aria-label="composer" />,
  appendText: (doc: unknown) => doc,
  collectReferences: () => [],
  documentText: () => "",
  emptyDocument: { type: "doc", content: [] },
}));
vi.mock("@/features/ai-studio/SessionList", () => ({ SessionList: () => null }));
vi.mock("@/features/agent/ChatBubble", () => ({ ChatBubble: () => null, caughtReceiptsByMessage: () => new Map() }));
vi.mock("@/features/agent/ModelPicker", () => ({ ModelPicker: () => <button type="button">model-picker</button> }));
vi.mock("@/features/agent/SessionSettingsMenu", () => ({ SessionSettingsMenu: () => <button type="button">session-settings</button> }));
vi.mock("@/features/agent/PendingDecisions", () => ({
  SessionDecisions: ({ children, ...props }: { children: React.ReactNode; sessionId: string | null; readOnly?: boolean }) => {
    //: 会话读回来之前没有会话可拍板(provider 什么都不取),只记有会话之后的那几次。
    if (props.sessionId) mocks.pendingDecisions(props);
    return <>{children}</>;
  },
  PendingDecisions: () => null,
  JumpToLatestOrDecision: () => null,
}));
vi.mock("@/features/agent/QueuedMessages", () => ({ QueuedMessages: () => null }));
vi.mock("@/features/agent/trace/TraceView", () => ({ TraceView: () => null, TraceStatsBar: () => null }));
vi.mock("@/features/agent/trace/traceModel", () => ({ buildTurns: () => [] }));

vi.mock("@/features/agent/effectiveModel", () => ({ useEffectiveChatModel: () => ({ model: "m" }) }));
vi.mock("@/components/jobs/SessionJobsCard", async (importOriginal) => ({ ...(await importOriginal<Record<string, unknown>>()), SessionJobsCard: () => null }));

import { ChatWorkspace } from "./ChatWorkspace";

class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  // 共享来的那条只在**点开过**时才是当前会话(没选过时回落只落在自己的对话上)。
  adoptAgentSession("w1", { kind: "studio", id: "" }, "s1");
  mocks.admin = false;
  mocks.pendingDecisions.mockClear();
  vi.stubGlobal("ResizeObserver", NoopResizeObserver);
});

async function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ChatWorkspace workspace={{ id: "w1", name: "工作区" } as never} />
    </QueryClientProvider>,
  );
  await screen.findByText("同事的脚本讨论");
}

it("共享来的对话:输入区换成只读说明,模型与会话设置不出现,拍板的卡只给看", async () => {
  mocks.isMine = false;
  await mount();
  expect(await screen.findByRole("note")).toHaveTextContent("chatSessionReadOnly");
  expect(screen.queryByLabelText("composer")).toBeNull();
  expect(screen.queryByText("model-picker")).toBeNull();
  expect(screen.queryByText("session-settings")).toBeNull();
  expect(screen.queryByRole("button", { name: "chatSend" })).toBeNull();
  expect(mocks.pendingDecisions).toHaveBeenCalled();
  expect(mocks.pendingDecisions.mock.calls.every(([props]) => props.readOnly === true)).toBe(true);
});

it.each([true, false])("自己的对话按模型、会话设置、附件、听写和发送顺序排列（管理员 %s）", async (admin) => {
  mocks.admin = admin;
  mocks.isMine = true;
  await mount();
  const composer = await screen.findByLabelText("composer");
  if (admin) await screen.findByRole("button", { name: "studioModelTitle" });
  const buttons = within(composer.closest("form")!).getAllByRole("button");
  expect(buttons.map((button) => button.getAttribute("aria-label") ?? button.textContent)).toEqual([
    "model-picker",
    ...(admin ? ["studioModelTitle"] : []),
    "session-settings",
    "attachFile",
    "dictate",
    "chatSend",
  ]);
  expect(screen.queryByRole("note")).toBeNull();
  expect(mocks.pendingDecisions.mock.calls.every(([props]) => props.readOnly === false)).toBe(true);
});
