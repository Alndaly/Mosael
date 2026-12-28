// @vitest-environment jsdom

import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StudioModelCenter from "./StudioModelCenter";
import { StudioModelButton } from "./StudioModelButton";
import { suggestion } from "./StudioModelMarket";

const mocks = vi.hoisted(() => ({
  admin: true,
  overview: vi.fn(), discover: vi.fn(), startService: vi.fn(), plan: vi.fn(), install: vi.fn(), probe: vi.fn(),
  details: vi.fn(), select: vi.fn(), connect: vi.fn(), cancel: vi.fn(), remove: vi.fn(),
}));

vi.mock("@/app/auth", () => ({ useIsDeploymentAdmin: () => mocks.admin }));
vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key }));
vi.mock("@/api/domains/studioModels", () => ({ studioModels: mocks }));
vi.mock("./StudioCreativeModels", () => ({ StudioCreativeModels: () => null }));
vi.mock("@/components/settings/PathField", () => ({
  PathField: ({ onChange }: { onChange: (value: string) => void }) => (
    <input onChange={(event) => onChange(event.target.value)} />
  ),
}));

const choice = { provider_profile_id: "private", model: "tiny", location: "local" };
const service = { vendor: "ollama", label: "Ollama", url: "http://127.0.0.1:11434/v1", status: "ready",
  models: [{ id: "tiny", location: "local" }, { id: "large", location: "remote" }] };
const overview = {
  machine: { memory: 32 * 2 ** 30, free: 18 * 2 ** 30, os: "Darwin", arch: "arm64", cores: 12 },
  engines: [{ engine: "mlx", supported: true, reason: null, version: "1", running: false, installed: false }],
  tasks: [], library: [],
};
const source = { file: "/test/tiny.gguf", source: "local", repo: "", revision: "" };
const plan = { ...source, key: "ms-123", name: "tiny", engine: "llama.cpp", size: 10, files: 1, supported: true,
  additional: 0, reserve: 20, free: 50, managed: false, ready: true, running: false };
const task = { name: plan.name, key: plan.key, state: "running", stage: "download", total: 10, done: 4 };

function open() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onChat = vi.fn().mockResolvedValue(undefined);
  const close = vi.fn();
  const ui = render(
    <QueryClientProvider client={qc}>
      <StudioModelCenter workspaceId="mine" onChat={onChat} close={close} />
    </QueryClientProvider>,
  );
  return { onChat, close, ...ui };
}

beforeEach(() => {
  mocks.admin = true;
  mocks.overview.mockResolvedValue(overview);
  mocks.discover.mockResolvedValue([service]);
  mocks.plan.mockResolvedValue(plan);
  mocks.install.mockResolvedValue(task);
  mocks.connect.mockResolvedValue(choice);
  mocks.select.mockResolvedValue(choice);
});

afterEach(() => { cleanup(); vi.resetAllMocks(); });

it("does not scan services on mount or advertise host access to a non-admin", () => {
  mocks.admin = false;
  const view = render(<StudioModelButton workspaceId="mine" />);
  expect(screen.queryByRole("button", { name: "studioModelTitle" })).toBeNull();
  mocks.admin = true;
  view.rerender(<StudioModelButton workspaceId="mine" />);
  const trigger = screen.getByRole("button", { name: "studioModelTitle" });
  expect(trigger).toHaveAttribute("aria-haspopup", "dialog");
  expect(trigger.textContent).toBe("");
  expect(mocks.discover).not.toHaveBeenCalled();
  expect(mocks.overview).not.toHaveBeenCalled();
});

it("keeps the model navigation and details on the readable dialog surface", () => {
  open();
  const tabs = screen.getByRole("radiogroup", { name: "studioModelTitle" });
  expect(tabs.dataset.slot).toBe("segmented");
  expect(tabs.closest('[role="dialog"]')?.classList.contains("modal-readable")).toBe(true);
});

it("enables a local model only in the supplied chat", async () => {
  const { close, onChat } = open();
  fireEvent.click((await screen.findAllByText("studioModelChoose"))[0]);
  await waitFor(() => expect(close).toHaveBeenCalledOnce());
  expect(mocks.connect).toHaveBeenCalledWith({ vendor: "ollama", model: "tiny", allow_remote: false });
  expect(onChat).toHaveBeenCalledWith(choice);
});

const offline = { ...service, status: "offline", models: [], can_start: true };
const otherServer = { vendor: "vllm", label: "vLLM", url: "http://127.0.0.1:8000/v1",
  status: "endpoint_missing", models: [], can_start: false };

it.each(["ollama", "lmstudio"])("starts %s on request and updates just its row without selecting a model", async (vendor) => {
  mocks.discover.mockResolvedValue([{ ...offline, vendor }, otherServer]);
  mocks.startService.mockResolvedValue({ ...service, vendor });
  const { onChat, close } = open();
  const start = await screen.findByText("studioModelStartService");
  expect(mocks.startService).not.toHaveBeenCalled();
  fireEvent.click(start);
  await screen.findByText("tiny");
  expect(mocks.startService).toHaveBeenCalledWith(vendor);
  expect(screen.queryByText("studioModelStartService")).toBeNull();
  expect(screen.getByText("studioModelEndpointMissing")).toBeTruthy();
  expect(mocks.connect).not.toHaveBeenCalled();
  expect(onChat).not.toHaveBeenCalled();
  expect(close).not.toHaveBeenCalled();
});

it.each([
  ["endpoint_missing", "studioModelEndpointMissing"],
  ["timeout", "studioModelTimeout"],
  ["auth", "studioModelAuth"],
  ["server_error", "studioModelServerError"],
  ["unsupported", "studioModelUnsupported"],
])("explains %s without offering to launch over an existing service", async (status, message) => {
  mocks.discover.mockResolvedValue([{ ...otherServer, status }, { ...offline, can_start: false }]);
  open();
  await screen.findByText(message);
  expect(screen.queryByText("studioModelStartService")).toBeNull();
});

it("allows a fresh check after a failed service launch", async () => {
  mocks.discover.mockResolvedValueOnce([offline]);
  mocks.startService.mockRejectedValue(new Error("Service failed to start"));
  open();
  fireEvent.click(await screen.findByText("studioModelStartService"));
  await screen.findByText("Service failed to start");
  fireEvent.click(screen.getByText("studioModelRefresh"));
  await screen.findByText("tiny");
  expect(screen.queryByText("Service failed to start")).toBeNull();
});

it("asks for consent before enabling a forwarded model and only offers local probes", async () => {
  open();
  fireEvent.click((await screen.findAllByText("studioModelChoose"))[1]);
  expect(mocks.connect).not.toHaveBeenCalled();
  expect(screen.getAllByText("studioModelProbe")).toHaveLength(1);
  fireEvent.click(await screen.findByText("studioModelProceed"));
  await waitFor(() => expect(mocks.connect).toHaveBeenCalledWith({ vendor: "ollama", model: "large", allow_remote: true }));
});

it("requires an explicit fixed-prompt test without invoking chat", async () => {
  mocks.probe.mockResolvedValue({ first_ms: 100, elapsed_ms: 900, tokens_per_second: null });
  const { onChat } = open();
  fireEvent.click(await screen.findByText("studioModelProbe"));
  expect(mocks.probe).not.toHaveBeenCalled();
  fireEvent.click(screen.getAllByText("studioModelProbe").at(-1)!);
  await screen.findByText("studioModelLatency");
  expect(mocks.probe).toHaveBeenCalledWith({ model: "tiny", vendor: "ollama" });
  expect(onChat).not.toHaveBeenCalled();
});

it("keeps a local file in place and only selects the new, successfully finished task", async () => {
  const { onChat } = open();
  fireEvent.click(screen.getByText("studioModelImport"));
  fireEvent.change(screen.getByRole("textbox"), { target: { value: source.file } });
  fireEvent.click(screen.getByText("studioModelCheck"));
  await screen.findByText("studioModelInstall");
  expect(mocks.plan).toHaveBeenCalledWith(source);
  expect(mocks.install).not.toHaveBeenCalled();
  mocks.overview.mockResolvedValue({ ...overview, tasks: [{ ...task, state: "complete" }] });
  fireEvent.click(screen.getByText("studioModelInstall"));
  await waitFor(() => expect(onChat).toHaveBeenCalledOnce());
  expect(mocks.install).toHaveBeenCalledWith({ ...source, expected_key: plan.key });
  expect(mocks.select).toHaveBeenCalledWith(plan.key);
});

it("does not let a previous install take over a reopened draft and lets the owner cancel a running one", async () => {
  mocks.overview.mockResolvedValue({ ...overview, tasks: [{ ...task, key: "previous", state: "complete" }, task] });
  const { onChat } = open();
  fireEvent.click(screen.getByText("studioModelLibrary"));
  fireEvent.click(await screen.findByText("studioModelCancel"));
  await waitFor(() => expect(mocks.cancel).toHaveBeenCalledWith(plan.key));
  expect(mocks.select).not.toHaveBeenCalled();
  expect(onChat).not.toHaveBeenCalled();
});

it("pins the reviewed revision and blocks installation before a disk shortage", async () => {
  mocks.details.mockResolvedValue({ source: "huggingface", repo: "org/chat", revision: "abc", license: "mit",
    variants: [{ file: "chat-Q4_K_M.gguf", size: 10, files: ["chat-Q4_K_M.gguf"] }] });
  mocks.plan.mockResolvedValue({ ...plan, managed: true, additional: 80 });
  open();
  fireEvent.click(screen.getByText("studioModelMarket"));
  fireEvent.click((await screen.findAllByText("studioModelQuick"))[0]);
  await screen.findByText("studioModelLowDisk");
  expect(mocks.plan).toHaveBeenCalledWith({ source: "huggingface", repo: "org/chat", revision: "abc", file: "chat-Q4_K_M.gguf" });
  expect(screen.getByText("studioModelInstall").closest("button")?.disabled).toBe(true);
});

it("uses the detected engine and memory when suggesting a variant", () => {
  expect(suggestion(overview)).toContain("8B-4bit");
  expect(suggestion({ ...overview, engines: [] })).toContain("8B-GGUF");
  expect(suggestion({ ...overview, machine: { ...overview.machine, memory: 4 * 2 ** 30 } })).toContain("0.5B");
});
