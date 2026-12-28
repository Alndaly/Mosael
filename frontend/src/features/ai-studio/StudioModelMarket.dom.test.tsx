// @vitest-environment jsdom

import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { StudioModelMarket, suggestion } from "./StudioModelMarket";

const market = vi.hoisted(() => ({ search: vi.fn(), details: vi.fn() }));
vi.mock("@/api/domains/studioModels", () => ({ studioModels: market }));
vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key === "studioModelFiles" ? "{n} files" : key,
}));

const overview = {
  machine: { memory: 32 * 2 ** 30, free: 18 * 2 ** 30, os: "Darwin", arch: "arm64", cores: 12 },
  engines: [{ engine: "mlx", supported: true, reason: null, version: "1", running: false, installed: false }],
  tasks: [], library: [],
};
const repository = { source: "huggingface", repo: suggestion(overview), revision: "0123456789abcdef", license: "MIT" };
const gguf = { file: "tiny.gguf", engine: "llama.cpp", size: 123, files: ["tiny.gguf"] };

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function open(onCreative = vi.fn()) {
  const review = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  render(
    <QueryClientProvider client={client}>
      <StudioModelMarket overview={overview} busy={false} review={review} onCreative={onCreative} />
    </QueryClientProvider>,
  );
  return review;
}

afterEach(() => { cleanup(); vi.resetAllMocks(); });

it("names the recommended repository while loading and passes its MLX directory and license to review", async () => {
  const pending = deferred<typeof repository & { variants: typeof gguf[] }>();
  market.details.mockReturnValue(pending.promise);
  const review = open();
  fireEvent.click(screen.getAllByText("studioModelVariants")[0]);
  expect(screen.getByRole("status")).toHaveTextContent("studioModelLoadingVariants");
  expect(screen.getByRole("heading", { name: repository.repo })).toBeVisible();
  expect(screen.getByRole("button", { name: "studioModelBack" })).toBeEnabled();

  pending.resolve({ ...repository, variants: [{ engine: "mlx", file: ".", size: 456, files: ["config.json", "weights.safetensors"] }] });
  const check = await screen.findByRole("button", { name: "studioModelCheck" });
  expect(screen.getByText(/2 files/)).toBeInTheDocument();
  expect(screen.getAllByText(repository.repo).length).toBeGreaterThan(0);
  expect(screen.queryByText(".")).toBeNull();
  fireEvent.click(check);
  expect(review).toHaveBeenCalledWith({ source: "huggingface", repo: repository.repo, revision: repository.revision, file: "." }, "MIT");
});

it("returns to the search results without letting a late response replace another repository", async () => {
  const hits = ["demo/first", "demo/second"].map((repo) => ({ ...repository, repo, tags: [], downloads: 7, likes: 2 }));
  const search = deferred<typeof hits>();
  const first = deferred<typeof repository & { variants: typeof gguf[] }>();
  market.search.mockReturnValue(search.promise);
  market.details.mockReturnValueOnce(first.promise).mockResolvedValueOnce({ ...hits[1], variants: [gguf] });
  const review = open();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "demo" } });
  fireEvent.click(screen.getByText("studioModelFind"));
  expect(screen.getByRole("status")).toHaveTextContent("studioModelSearching");
  search.resolve(hits);
  fireEvent.click((await screen.findAllByText("studioModelVariants"))[0]);
  expect(screen.getByRole("status")).toHaveTextContent("studioModelLoadingVariants");
  expect(screen.getByRole("heading", { name: hits[0].repo })).toBeVisible();
  fireEvent.click(screen.getByText("studioModelBack"));
  expect(screen.getByRole("textbox")).toHaveValue("demo");
  expect(screen.getByText(hits[1].repo)).toBeInTheDocument();
  fireEvent.click(screen.getAllByText("studioModelVariants")[1]);
  await screen.findByText(gguf.file);
  await act(async () => first.resolve({ ...hits[0], variants: [{ ...gguf, file: "late.gguf" }] }));
  expect(screen.queryByText("late.gguf")).toBeNull();
  fireEvent.click(screen.getByText("studioModelCheck"));
  expect(review).toHaveBeenCalledWith({ source: "huggingface", repo: hits[1].repo, revision: repository.revision, file: gguf.file }, "MIT");
});

it("retries the failed request in place and distinguishes a repository with no usable variants", async () => {
  market.details.mockRejectedValueOnce(new Error("Offline")).mockResolvedValueOnce({ ...repository, variants: [] });
  open();
  fireEvent.click(screen.getAllByText("studioModelVariants")[0]);
  await screen.findByText("Offline");
  fireEvent.click(screen.getByRole("button", { name: "retry" }));
  await screen.findByText("studioModelNoVariants");
  expect(market.details).toHaveBeenLastCalledWith("huggingface", repository.repo);
  expect(screen.queryByText("Offline")).toBeNull();
  expect(screen.queryByText("studioModelCheck")).toBeNull();
  expect(screen.queryByText("studioModelOpenCreative")).toBeNull();
});

it.each(["diffusers", "comfyui", "gguf", "other"])("explains a visual %s repository and sends its name to creative models", async (format) => {
  const repo = "Tongyi-MAI/Z-Image-Turbo";
  const onCreative = vi.fn();
  market.search.mockResolvedValue([{ ...repository, repo, visual: true, tags: [], likes: 0, downloads: 7 }]);
  market.details.mockResolvedValue({ ...repository, repo, visual_format: format, variants: [] });
  const review = open(onCreative);
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "zimage" } });
  fireEvent.click(screen.getByText("studioModelFind"));
  fireEvent.click(await screen.findByText("studioModelVisualDetails"));
  fireEvent.click(await screen.findByText("studioModelOpenCreative"));
  expect(onCreative).toHaveBeenCalledWith(repo);
  expect(screen.queryByText("studioModelNoVariants")).toBeNull();
  expect(screen.queryByText("studioModelCheck")).toBeNull();
  expect(review).not.toHaveBeenCalled();
});
