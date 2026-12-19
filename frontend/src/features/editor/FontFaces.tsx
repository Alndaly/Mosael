import { fontFileUrl, type Font } from "@/api/client";

/**
 * Registers every uploaded workspace font with the document as an @font-face, keyed by the
 * family name the backend read out of the file. That name is the contract between the two
 * renderers: the preview resolves it through CSS here, and export resolves the same name
 * through libass against the same file — so what you see is what gets burned in.
 */
export function FontFaces({ fonts }: { fonts: Font[] }) {
  if (fonts.length === 0) return null;
  const css = fonts
    .map(
      (font) =>
        `@font-face{font-family:${JSON.stringify(font.family)};` +
        `src:url(${JSON.stringify(fontFileUrl(font.id))});font-display:swap;}`,
    )
    .join("\n");
  return <style>{css}</style>;
}

/** 上传字体的文件选择框收哪些(和后端 `app/domain/fonts` 收的一致;woff / woff2 上传后会解包成普通字体)。 */
export const FONT_FILE_ACCEPT = ".ttf,.otf,.ttc,.otc,.woff,.woff2";

/** The CSS stack to store for an uploaded font: its own family, then a generic so text still
    renders while the file loads (or if it later goes missing). */
export function uploadedFontStack(family: string): string {
  return `${JSON.stringify(family)}, sans-serif`;
}

/**
 * 换上一个上传的字体时,样式里一起改的几项。默认不加粗:一个文件只有它自己那一种字重,再加粗是浏览器把笔画硬描粗,
 * 小字会糊;想要描粗的,选完再按「粗体」。后端 `op_args._text_style_patch` 同一条规则。
 */
export function pickUploadedFont(font: Font): { font_id: string; font_family: string; bold: false } {
  return { font_id: font.id, font_family: uploadedFontStack(font.family), bold: false };
}
