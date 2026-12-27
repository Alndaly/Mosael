/**
 * 随包分发的 CPython 的版本、资产名与 sha256。
 *
 * 抽成模块是为了两件事:**下载脚本**和**单元测试**用同一份清单。清单只在这里写一次,
 * 测试在不联网、不解包的前提下就能钉住「每个平台都有哈希、每个哈希都是 64 位十六进制」,
 * 以及「哈希对不上时必须拒绝」—— 这段判断如果只活在 fetch-tts-python.mjs 的顶层流程里,
 * 就没法在无网络的 CI 里被验证。
 *
 * **升 PY / RELEASE 时**:改这两行,再从该 release 的
 * `.../releases/download/<RELEASE>/SHA256SUMS` 里抄四个 `*-install_only_stripped.tar.gz`
 * 的哈希(不要用本地算出来的值,那等于把「我下载到的这份」当成真相)。某个平台漏了哈希,
 * 在它上面打包时会在下载后校验那一步抛错退出,而不是静默放过。
 */
import { createHash } from "node:crypto";
import { createReadStream } from "node:fs";
import { pipeline } from "node:stream/promises";

// python-build-standalone:预编译、可重定位的 CPython,专为"随应用分发"设计。
export const RELEASE = "20261215";

// WhisperX 3.8.6 要求 Python < 3.14。引擎解释器留在 3.13，后端独立使用 3.14。
export const PY = "3.13.18";

/**
 * 每个平台的资产名与 sha256。
 *
 * 哈希取自该 release 的 `SHA256SUMS`(与资产同一次不可变的上游构建),不是本地算出来的 ——
 * 本地算等于把「我下载到的这份」当成了真相,中间被换包也验不出来。
 */
export const TARGETS = {
  "darwin-arm64": {
    asset: `cpython-${PY}+${RELEASE}-aarch64-apple-darwin-install_only_stripped.tar.gz`,
    sha256: "d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8",
  },
  "darwin-x64": {
    asset: `cpython-${PY}+${RELEASE}-x86_64-apple-darwin-install_only_stripped.tar.gz`,
    sha256: "f42a1c210e73a27dcbecb5bafc0ef6733b5d9f2606c73fc714ecef3e3428cfc0",
  },
  "win32-x64": {
    asset: `cpython-${PY}+${RELEASE}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz`,
    sha256: "8eeb270d51cc9cd544cb6c314719f170b251859b61016ec7915494d016ef5932",
  },
  "linux-x64": {
    asset: `cpython-${PY}+${RELEASE}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz`,
    sha256: "ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7",
  },
};

export function targetFor(platform, arch) {
  return TARGETS[`${platform}-${arch}`] ?? null;
}

export function downloadUrl(asset, release = RELEASE) {
  return `https://github.com/astral-sh/python-build-standalone/releases/download/${release}/${asset}`;
}

const SHA256_HEX = /^[0-9a-f]{64}$/;

/**
 * 校验下载到的字节的 sha256。
 *
 * **收不到合法期望值时抛,不返回 false**:空串 / 占位符 / 少一位都会被当成「校验失败」而静默
 * 落到某个分支去;期望值本身坏了必须当场炸,否则这道闸就成了摆设。
 */
export function verifySha256(actualHex, expectedHex) {
  if (typeof expectedHex !== "string" || !SHA256_HEX.test(expectedHex)) {
    throw new Error(`期望的 sha256 不是 64 位小写十六进制:${JSON.stringify(expectedHex)}`);
  }
  if (typeof actualHex !== "string" || !SHA256_HEX.test(actualHex)) {
    throw new Error(`算出的 sha256 不是 64 位小写十六进制:${JSON.stringify(actualHex)}`);
  }
  return actualHex === expectedHex;
}

/** 流式计算文件哈希:资产 ~40MB,不整份读进内存。 */
export async function sha256File(file) {
  const hash = createHash("sha256");
  await pipeline(createReadStream(file), hash);
  return hash.digest("hex");
}
