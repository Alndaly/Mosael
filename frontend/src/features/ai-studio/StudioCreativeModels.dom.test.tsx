// @vitest-environment jsdom

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { GenerationOption } from "@/api/domains/generation";
import type { VoicedOption } from "./voicedCreation";
import { StudioCreativeModels } from "./StudioCreativeModels";

const stub = vi.hoisted(() => ({
  admin: true,
  install: vi.fn(),
  cancel: vi.fn(),
  packages: vi.fn(),
  download: vi.fn(),
  denoise: vi.fn(),
  tts: vi.fn(),
}));

vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key }));
vi.mock("@/app/auth", () => ({ useIsDeploymentAdmin: () => stub.admin }));
vi.mock("@/api/domains/plugins", () => ({ listPluginPackages: stub.packages }));
vi.mock("@/api/domains/speech", () => ({
  listAsrModels: async () => [],
  listSeparationEngines: async () => [],
  downloadTtsModel: stub.download,
  listTtsModels: stub.tts,
}));
vi.mock("@/api/domains/assets", () => ({ listDenoiseEngines: stub.denoise }));
vi.mock("@/api/domains/capabilities", () => ({ listCapabilityChoices: async () => [] }));
vi.mock("@/api/domains/studioCreative", () => ({
  getCreativeTask: async () => null,
  installCreative: stub.install,
  cancelAudioInstall: stub.cancel,
}));
vi.mock("@/features/plugins/PluginsView", () => ({ ConnectionCard: () => <div>Connection details</div>, NewConnectionDialog: () => null }));
vi.mock("@/features/plugins/ModelLibrary", () => ({
  ModelLibraryDialog: ({ focus }: { focus: { search: string } }) => <div role="dialog">{focus.search}</div>,
}));

beforeEach(() => {
  stub.admin = true;
  stub.packages.mockResolvedValue([
    { id: "dev.mosael.comfyui", instances: [{ id: "local", enabled: true }] },
    { id: "dev.mosael.mediapipe", name: "MediaPipe", bundled: true, instances: [] },
  ]);
  stub.denoise.mockResolvedValue([{ engine: "builtin:deepfilternet", label: "DeepFilterNet", status: "installing", installable: true }]);
  stub.tts.mockResolvedValue([
    { id: "qwen-clone", label: "Qwen 0.6B", clones_voices: true, status: "missing" },
    { id: "qwen-clone-1.7b", label: "Qwen 1.7B", clones_voices: true, status: "installed", runtime_checked: true, runtime_ready: true },
  ]);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function show(kind: string, visualRepo?: string) {
  const onSelect = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <StudioCreativeModels
        kind={kind}
        visualRepo={visualRepo}
        workspaceId="workspace"
        voicedOptions={[{ value: "speech-clone", kind: "speech", engine: { id: "builtin:clone", ready: true } } as VoicedOption]}
        modelOptions={[
          { value: "image-local", plugin_instance_id: "local", kind: "image", model_label: "Local flow", adapter_available: true },
          { value: "image-other", plugin_instance_id: "remote", kind: "image", model_label: "Other flow", adapter_available: true },
        ] as (GenerationOption & { value: string })[]}
        onSelect={onSelect}
      />
    </QueryClientProvider>,
  );
  return onSelect;
}

it("routes visual searches from audio to an explicitly chosen, enabled ComfyUI library", async () => {
  stub.packages.mockResolvedValue([{
    id: "dev.mosael.comfyui", name: "ComfyUI", provides: ["model_library"],
    instances: [
      { id: "local", name: "Local", enabled: true },
      { id: "blocked", name: "Blocked", enabled: true, blocked_reason: "no access" },
      { id: "inactive", name: "Disabled", enabled: false },
    ],
  }]);
  const onSelect = show("speech", "Tongyi-MAI/Z-Image-Turbo");
  const search = await screen.findByRole("button", { name: /studioModelSearchIn/ });
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(search);
  expect(await screen.findByRole("dialog")).toHaveTextContent("Z-Image-Turbo");
  expect(onSelect).not.toHaveBeenCalled();
});

it("returns the selected local flow to the current draft without switching to another provider", async () => {
  const onSelect = show("image");
  await screen.findByText("Local flow");
  expect(screen.queryByText("Other flow")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "creativeUse" }));
  expect(onSelect).toHaveBeenCalledWith("image-local");
});

it("keeps the exact Qwen clone size distinct from the shared speech engine", async () => {
  const onSelect = show("speech");
  await screen.findByText("Qwen 1.7B");
  fireEvent.click(screen.getByRole("button", { name: "creativeUse" }));
  expect(onSelect).toHaveBeenCalledWith("speech-clone", "qwen-clone-1.7b");
  fireEvent.click(screen.getByRole("button", { name: "creativeInstall" }));
  await waitFor(() => expect(stub.download).toHaveBeenCalledWith("qwen-clone"));
});

it("allows members to use installed voices without exposing machine-wide changes", async () => {
  stub.admin = false;
  show("speech");
  await screen.findByText("Qwen 0.6B");
  expect(screen.queryByRole("button", { name: "creativeInstall" })).toBeNull();
  expect(screen.getByRole("button", { name: "creativeUse" })).toBeInTheDocument();
});

it("can cancel an existing audio installation after reopening the panel", async () => {
  show("audio");
  fireEvent.click(await screen.findByRole("button", { name: "creativeStop" }));
  await waitFor(() => expect(stub.cancel).toHaveBeenCalledWith("denoise", "builtin:deepfilternet"));
});

it("defers managed offline setup and permission grants until confirmation", async () => {
  stub.install.mockResolvedValue({ state: "queued", stage: "", done: 0, total: 0 });
  show("image");
  fireEvent.click(screen.getByRole("radio", { name: "creativeDocuments" }));
  const button = await screen.findByRole("button", { name: "creativeInstall" });
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
  expect(stub.install).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "creativeAllow" }));
  await waitFor(() => expect(stub.install).toHaveBeenCalledWith("mediapipe"));
});
