/** 一份 3D LUT(`.cube`):`size`³ 个格点,按红最快、蓝最慢排;RGBA 浮点,能直接当 3D 纹理传。 */
export interface CubeLut {
  size: number;
  texels: Float32Array;
  domainMin: [number, number, number];
  domainMax: [number, number, number];
}

/** 解析 `.cube` 的文字。不是完整的 3D LUT 就抛错。 */
export function parseCubeLut(text: string): CubeLut {
  let size = 0;
  let domainMin: CubeLut["domainMin"] = [0, 0, 0];
  let domainMax: CubeLut["domainMax"] = [1, 1, 1];
  const values: number[] = [];
  for (const line of text.split(/\r?\n/)) {
    const [word, ...rest] = line.trim().split(/\s+/);
    const head = word.toUpperCase();
    if (!head || head.startsWith("#")) continue;
    if (head === "LUT_3D_SIZE") size = Number(rest[0]);
    else if (head === "DOMAIN_MIN") domainMin = rest.slice(0, 3).map(Number) as CubeLut["domainMin"];
    else if (head === "DOMAIN_MAX") domainMax = rest.slice(0, 3).map(Number) as CubeLut["domainMax"];
    else if (/^[-+.\d]/.test(head)) values.push(Number(head), Number(rest[0]), Number(rest[1]), 1);
  }
  const texels = new Float32Array(values.slice(0, size ** 3 * 4));
  if (!(size >= 2) || texels.length !== size ** 3 * 4 || texels.some((value) => !Number.isFinite(value))) {
    throw new Error("not a complete 3D .cube LUT");
  }
  return { size, texels, domainMin, domainMax };
}

export async function fetchCubeLut(url: string): Promise<CubeLut> {
  const answer = await fetch(url);
  if (!answer.ok) throw new Error(`LUT fetch ${answer.status}`);
  return parseCubeLut(await answer.text());
}
