import { describe, expect, it, vi } from "vitest";

vi.mock("electron", () => ({ app: { getPath: () => "/tmp" } }));

const { typeAppendOrPaste, typeTextOrPaste } = await import("./adapters/shared");

function driver() {
  const calls: string[] = [];
  const d = {
    typeInto: vi.fn(async (selector: string, text: string) => {
      calls.push(`typeInto:${selector}:${text}`);
    }),
    pointerClickCss: vi.fn(async (selector: string) => {
      calls.push(`click:${selector}`);
    }),
    focusAndClearField: vi.fn(async (selector: string) => {
      calls.push(`clear:${selector}`);
      return true;
    }),
    typeLines: vi.fn(async (text: string) => {
      calls.push(`typeLines:${text}`);
    }),
    focusEnd: vi.fn(async (selector: string) => {
      calls.push(`focusEnd:${selector}`);
    }),
    type: vi.fn(async (text: string) => {
      calls.push(`type:${text}`);
    }),
  };
  return { calls, driver: d as never };
}

describe("human typing policy", () => {
  it("短文本走 typeInto(isTrusted),不走粘贴 fallback", async () => {
    const { calls, driver: d } = driver();
    const fallback = vi.fn(async () => undefined);
    await typeTextOrPaste(d, "title", "#title", "公众号标题", fallback);
    expect(calls).toContain("typeInto:#title:公众号标题");
    expect(fallback).not.toHaveBeenCalled();
  });

  it("超过打字预算的长文直接清空后走粘贴 fallback,不假装逐字输入", async () => {
    const { calls, driver: d } = driver();
    const fallback = vi.fn(async () => undefined);
    await typeTextOrPaste(d, "body", "#body", "字".repeat(481), fallback);
    expect(calls).toEqual(["clear:#body"]);
    expect(fallback).toHaveBeenCalledTimes(1);
  });

  it("多行文本逐行真实输入", async () => {
    const { calls, driver: d } = driver();
    const fallback = vi.fn(async () => undefined);
    await typeTextOrPaste(d, "body", "#body", "第一行\n第二行", fallback, { multiline: true });
    expect(calls).toEqual(["click:#body", "clear:#body", "typeLines:第一行\n第二行"]);
    expect(fallback).not.toHaveBeenCalled();
  });

  it("真实输入失败时先清空可能残留的半截文字,再降级粘贴", async () => {
    const { calls, driver: d } = driver();
    d.typeInto = vi.fn(async () => {
      throw new Error("no trusted input");
    });
    const fallback = vi.fn(async () => undefined);
    await typeTextOrPaste(d, "title", "#title", "标题", fallback);
    expect(calls).toEqual(["clear:#title"]);
    expect(fallback).toHaveBeenCalledTimes(1);
  });

  it("标签后缀在人手焦点末尾逐字敲,失败回退 DOM 插入", async () => {
    const { calls, driver: d } = driver();
    const fallback = vi.fn(async () => undefined);
    await typeAppendOrPaste(d, "tag", "#body", " #AI", fallback);
    expect(calls).toEqual(["focusEnd:#body", "type: #AI"]);
    expect(fallback).not.toHaveBeenCalled();

    d.type = vi.fn(async () => {
      throw new Error("no typing");
    });
    await typeAppendOrPaste(d, "tag", "#body", " #AI", fallback);
    expect(fallback).toHaveBeenCalledTimes(1);
  });
});
