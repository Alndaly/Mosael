import { createRequire } from "node:module";

import { describe, expect, it, vi } from "vitest";

const { inheritedBackendEnv } = createRequire(import.meta.url)("./backend-environment.cjs");

describe("桌面后端继承的 MosaelCloud 配置", () => {
  it.each([
    "http://127.0.0.1:3100",
    " http://localhost:3100/ ",
    "http://[::1]:3100",
  ])("本地官网 %s 不覆盖后端默认值，也不修改父进程", (url) => {
    const parent = Object.freeze({ MOSAEL_CLOUD_URL: url, PATH: "/bin" });
    const warn = vi.fn();
    expect(inheritedBackendEnv(parent, warn)).toEqual({ PATH: "/bin" });
    expect(warn).toHaveBeenCalledOnce();
    expect(warn.mock.calls[0][0]).not.toContain(url.trim());
  });

  it("不设地址时让后端自行选用默认值", () => {
    expect(inheritedBackendEnv({}, vi.fn())).not.toHaveProperty("MOSAEL_CLOUD_URL");
  });

  it("忽略大小写不同的同名变量，保留其他变量", () => {
    expect(inheritedBackendEnv({ Mosael_Cloud_Url: "http://localhost:3100", LANG: "zh" }, vi.fn()))
      .toEqual({ LANG: "zh" });
  });

  it.each([
    "",
    "  ",
    "http://localhost:3100/api/cloud/v1/",
    "https://team.example.org/api/cloud/v1",
    "https://team.example.org",
    "http://127.0.0.1:8901",
    "http://localhost:3100/private",
    "http://localhost:3100@team.example.org",
  ])("保留显式关闭、自建地址及其他配置错误 %j", (url) => {
    const warn = vi.fn();
    const parent = { MOSAEL_CLOUD_URL: url };
    expect(inheritedBackendEnv(parent, warn)).toEqual(parent);
    expect(warn).not.toHaveBeenCalled();
  });
});
