/*
 * Host bridge 的逐动作 ticket:绑定通道与原始载荷、过期即废、nonce 只收一次。
 *
 * 桥只认 token 时,同用户的插件读 `host-bridge.json` 就能驱动桌面;ticket 的签名密钥只走
 * 环境变量,插件拿不到。这里用和后端测试同一个固定向量,盯住两边的 HMAC 逐字节一致。
 */
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");

const { createHostBridgeTicketVerifier } = require("../electron/hostBridgeTicket.cjs");

const KEY = "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff";
const EXP = 1700000000;
const SIG = "1db87671160ce576429f2de1fff55340879294a782edc4bed026a94e0ccc0ba5";

function request(overrides = {}) {
  return {
    channel: "computer:screenshot",
    payload_raw: '{"scale":1}',
    ticket: { exp: EXP, nonce: "n-1", sig: SIG },
    ...overrides,
  };
}

test("a valid ticket is accepted once", () => {
  const verifier = createHostBridgeTicketVerifier(KEY, { now: () => EXP, ttlSeconds: 30 });
  assert.equal(verifier.verify(request()), true);
  assert.equal(verifier.verify(request()), false, "replay must be refused");
});

test("a ticket is bound to the channel and the exact payload", () => {
  const verifier = createHostBridgeTicketVerifier(KEY, { now: () => EXP, ttlSeconds: 30 });
  assert.equal(verifier.verify(request({ payload_raw: '{"scale":2}' })), false);
  assert.equal(verifier.verify(request({ channel: "computer:desktop-click" })), false);
});

test("expired, future, and wrongly signed tickets are refused", () => {
  assert.equal(
    createHostBridgeTicketVerifier(KEY, { now: () => EXP + 31, ttlSeconds: 30 }).verify(request()),
    false,
  );
  assert.equal(
    createHostBridgeTicketVerifier(KEY, { now: () => EXP - 60, ttlSeconds: 30 }).verify(request()),
    false,
  );
  const other = createHostBridgeTicketVerifier("ff".repeat(32), { now: () => EXP, ttlSeconds: 30 });
  assert.equal(other.verify(request()), false);
});
