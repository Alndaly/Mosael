"use strict";

/**
 * Host bridge 的逐动作 ticket。
 *
 * 桥原先只认一枚写在数据目录里的进程 token。0600 挡得住别的用户,挡不住同用户的插件 ——
 * 插件读 `~/.mosael/host-bridge.json` 就能直接点鼠标、敲键盘、读剪贴板,绕过确认卡。
 *
 * 现在每个请求还要带一张 ticket:后端用**只在环境变量里**的签名密钥对
 * `channel + payload_raw + exp + nonce` 做 HMAC。插件拿得到 token,拿不到签名密钥;
 * ticket 绑定通道和原始载荷,过期即废,nonce 只收一次。
 */

const crypto = require("node:crypto");

const DEFAULT_TTL_SECONDS = 30;
const MAX_SEEN = 4096;

function createHostBridgeTicketVerifier(signingKey, options = {}) {
  const ttlSeconds =
    Number.isInteger(options.ttlSeconds) && options.ttlSeconds > 0
      ? options.ttlSeconds
      : DEFAULT_TTL_SECONDS;
  const now =
    typeof options.now === "function" ? options.now : () => Math.floor(Date.now() / 1000);
  const seen = new Map();
  const key = Buffer.from(String(signingKey || ""), "hex");

  function prune(at) {
    for (const [nonce, expires] of seen) {
      if (expires < at) seen.delete(nonce);
    }
  }

  function verify(request) {
    if (!request || typeof request !== "object" || key.length === 0) return false;
    const ticket = request.ticket;
    if (!ticket || typeof ticket !== "object") return false;
    const { exp, nonce, sig } = ticket;
    if (!Number.isInteger(exp) || typeof nonce !== "string" || typeof sig !== "string") return false;
    if (!nonce || typeof request.payload_raw !== "string" || typeof request.channel !== "string") return false;

    const at = now();
    if (exp < at || exp > at + ttlSeconds) return false;
    if (seen.has(nonce)) return false;

    const expected = crypto
      .createHmac("sha256", key)
      .update(`${request.channel}\n${request.payload_raw}\n${exp}\n${nonce}`)
      .digest();
    const given = Buffer.from(sig, "hex");
    if (given.length !== expected.length || !crypto.timingSafeEqual(given, expected)) return false;

    prune(at);
    seen.set(nonce, exp);
    if (seen.size > MAX_SEEN) {
      // 只防一张无界表;超过上限就丢最早的一条,真正的重放窗口仍由 exp 决定。
      const oldest = seen.keys().next().value;
      if (oldest !== undefined) seen.delete(oldest);
    }
    return true;
  }

  return { verify, reset: () => seen.clear() };
}

module.exports = { createHostBridgeTicketVerifier };
