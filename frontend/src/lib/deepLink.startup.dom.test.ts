/** @vitest-environment jsdom */
import { afterEach, expect, it, vi } from "vitest";

import { installDesktopInbox, listenDesktopDeepLinks, OPEN_PLUGIN_IN_MARKET, OPEN_WORKFLOW_TEMPLATE } from "./deepLink";
import { clearPendingInvite, listenInviteDeepLinks, pendingInvite } from "./inviteLinks";

let stop: (() => void) | undefined;
afterEach(() => {
  stop?.();
  window.location.hash = "";
});

function sendLink(detail: Record<string, string | undefined>) {
  window.dispatchEvent(new CustomEvent("mosael:deep-link", { detail }));
}

it.each([
  {
    detail: { view: "plugins", market: "dev.mosael.remotion" },
    route: "#/plugins",
    event: OPEN_PLUGIN_IN_MARKET,
    target: "dev.mosael.remotion",
  },
  {
    detail: { view: "workflows", template: "product_pitch_short" },
    route: "#/workflows",
    event: OPEN_WORKFLOW_TEMPLATE,
    target: "product_pitch_short",
  },
  { detail: { view: "settings", id: "models" }, route: "#/settings", event: "mosael:open-settings", target: "models" },
])("登录前收到 $route 的链接，工作区就绪时只定位一次", ({ detail, route, event, target }) => {
  installDesktopInbox();
  const heard: string[] = [];
  const onOpen = (e: Event) => heard.push((e as CustomEvent<string>).detail);
  window.addEventListener(event, onOpen);
  try {
    sendLink(detail);
    expect(window.location.hash).toBe("");
    expect(heard).toEqual([]);

    stop = listenDesktopDeepLinks(vi.fn());
    expect(window.location.hash).toBe(route);
    expect(heard).toEqual([target]);

    stop();
    window.location.hash = "#/editor";
    stop = listenDesktopDeepLinks(vi.fn());
    expect(window.location.hash).toBe("#/editor");
    expect(heard).toEqual([target]);
  } finally {
    window.removeEventListener(event, onOpen);
  }
});

it("邀请在登录前交给邀请入口，工作台挂载时不会再跳到邀请附带的编辑页", () => {
  const stopInvite = listenInviteDeepLinks();
  try {
    installDesktopInbox();
    sendLink({ view: "editor", join: "abcdefgh1234" });
    expect(pendingInvite()).toBe("abcdefgh1234");
    stop = listenDesktopDeepLinks(vi.fn());
    expect(window.location.hash).toBe("");
  } finally {
    stopInvite();
    clearPendingInvite();
  }
});

it("切换工作区期间收到的文件和导航按到达顺序交给下一次挂载", () => {
  const unmount = listenDesktopDeepLinks(vi.fn());
  unmount();
  window.dispatchEvent(new CustomEvent("mosael:open-files", { detail: ["/a.png"] }));
  sendLink({ view: "media" });
  window.dispatchEvent(new CustomEvent("mosael:open-files", { detail: ["/b.png"] }));
  expect(window.location.hash).toBe("");

  const received: string[][] = [];
  stop = listenDesktopDeepLinks(([file]) => received.push([file, window.location.hash]));
  expect(received).toEqual([["/a.png", ""], ["/b.png", "#/media"]]);
});
