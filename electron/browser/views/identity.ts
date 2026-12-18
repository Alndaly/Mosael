import { cleanChromeUserAgent } from "../../view-identity.cjs";

type Identity = "chrome" | "electron";

export interface IdentitySessionLike {
  setUserAgent?: (userAgent: string) => void;
}

export interface IdentityContentsLike {
  setUserAgent?: (userAgent: string) => void;
  debugger?: {
    isAttached(): boolean;
    attach(protocolVersion: string): void;
    detach(): void;
    sendCommand(method: string, params: Record<string, unknown>): Promise<unknown>;
  };
}

export interface ApplyBrowserIdentityOptions {
  session: IdentitySessionLike;
  contents?: IdentityContentsLike;
  identity: Identity;
  nativeUserAgent: string;
  chromeOverride: object | null;
  /** 记录当前由本模块 attach 的 CDP debugger，切换到 Electron 身份时只撤销自己的覆盖。 */
  cdpOwned: WeakSet<object>;
}

/**
 * 把某个内嵌视图的 session / WebContents 身份同步到目标身份。
 *
 * 关键点：Electron 的 `session.setUserAgent` 不改变已经存在的 WebContents；而 Chrome 身份还会通过
 * CDP `Emulation.setUserAgentOverride` 覆盖 UA 与 client hints。切回 Electron 时必须先撤销自己的 CDP
 * 覆盖，再同时更新 WebContents 与 session，否则旧覆盖会继续生效（Google 登录会被判成不安全浏览器）。
 */
export function applyBrowserIdentity({
  session,
  contents,
  identity,
  nativeUserAgent,
  chromeOverride,
  cdpOwned,
}: ApplyBrowserIdentityOptions): void {
  if (identity !== "chrome") {
    if (contents) {
      if (cdpOwned.has(contents)) {
        try {
          if (contents.debugger?.isAttached()) contents.debugger.detach();
        } catch {
          // 已经被销毁或调试器已断开：继续清其余 UA。
        }
        cdpOwned.delete(contents);
      }
      contents.setUserAgent?.(nativeUserAgent);
    }
    session.setUserAgent?.(nativeUserAgent);
    return;
  }

  const clean = cleanChromeUserAgent(nativeUserAgent);
  session.setUserAgent?.(clean);
  if (!contents) return;
  contents.setUserAgent?.(clean);
  if (!chromeOverride) return;
  try {
    if (!contents.debugger) return;
    if (!contents.debugger.isAttached()) {
      contents.debugger.attach("1.3");
      cdpOwned.add(contents);
    }
    void contents.debugger
      .sendCommand("Emulation.setUserAgentOverride", chromeOverride as Record<string, unknown>)
      .catch(() => undefined);
  } catch {
    /* devtools 正开着 / 旧版 Electron:退回「只设 UA」，比什么都不做强，也不至于失败 */
  }
}
