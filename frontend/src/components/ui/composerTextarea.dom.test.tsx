/** @vitest-environment jsdom */
import * as React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { readSource, tsxSources } from "@/design/jsxSource";

import { ComposerTextarea } from "./composer-textarea";

/** 和生成会话一样:值在外面,发送时由程序清空(不经过 onChange)。 */
function Composer() {
  const [value, setValue] = React.useState("");
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        setValue("");
      }}
    >
      <ComposerTextarea aria-label="提示词" value={value} onChange={(event) => setValue(event.target.value)} />
      <button type="submit">生成</button>
    </form>
  );
}

describe("输入卡的正文框", () => {
  it("高度交给 field-sizing:不留内联高度,有上下限,超出在框里滚", () => {
    render(<Composer />);
    const box = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "提示词" });
    expect(box.className).toContain("field-sizing-content");
    expect(box.className).toContain("min-h-11");
    expect(box.className).toContain("max-h-[220px]");
    expect(box.className).toContain("overflow-y-auto");
    expect(box.hasAttribute("rows"), "rows 在 field-sizing:content 下不起作用,写了只会误导").toBe(false);

    fireEvent.change(box, { target: { value: "一行\n".repeat(40) } });
    expect(box.style.height, "敲字时不写内联高度").toBe("");

    fireEvent.click(screen.getByRole("button", { name: "生成" }));
    expect(box.value).toBe("");
    expect(box.style.height, "发送清空后没有残留的高度把框撑着").toBe("");
  });

  it("业务代码不在输入框的 onChange 里量 scrollHeight 写高度(那条路程序改值时不跑,扩开就回不去)", () => {
    const offenders = tsxSources().filter((file) => /(?:event|e)\.(?:target|currentTarget)\.style\.height\s*=/.test(readSource(file)));
    expect(offenders, "改用 ComposerTextarea 或 field-sizing-content").toEqual([]);
  });
});
