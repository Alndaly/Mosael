import { describe, expect, it } from "vitest";

import type { Font } from "@/api/client";
import { pickUploadedFont } from "@/features/editor/FontFaces";
import { DEFAULT_TEXT_STYLE } from "@/features/editor/textStyle";

describe("换上上传的字体", () => {
  it("用它自己的字重:默认样式带的粗体一起关掉", () => {
    const font = { id: "f1", family: "Smiley Sans" } as Font;
    expect({ ...DEFAULT_TEXT_STYLE, ...pickUploadedFont(font) }).toMatchObject({
      font_id: "f1",
      font_family: '"Smiley Sans", sans-serif',
      bold: false,
    });
  });
});
