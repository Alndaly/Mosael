/**
 * 设置页的结构是**一份声明**,这里钉住它说的是真话。
 *
 * 上一版的毛病都是"东西放在它不属于的地方":人声分离因为"也是本机跑的音频模型"被放进「转写模型」;
 * pip 镜像只出现在声音克隆表单里,而转写和分离装依赖时读的是同一份;「语音与服务」组里装着飞书
 * 机器人和数据诊断。判据不能是"某个组件在某个文件里",而是**用户按意图去找时找得到**。
 */
import { describe, expect, it, vi } from "vitest";

// 各页组件本身不在这里渲染 —— 只要声明。把重的依赖桩掉,免得为了读一张表去拉整个界面。
vi.mock("@/features/settings/AccountSection", () => ({ AccountSection: () => null }));
vi.mock("@/features/settings/AgentMemorySection", () => ({ AgentMemorySection: () => null }));
vi.mock("@/features/settings/AgentVoiceSection", () => ({ AgentVoiceSection: () => null }));
vi.mock("@/features/settings/AppearanceSection", () => ({
  AppearanceSection: () => null,
  BackgroundSection: () => null,
  CustomCssSection: () => null,
}));
vi.mock("@/features/settings/AutopilotRulesSection", () => ({ AutopilotRulesSection: () => null }));
vi.mock("@/features/settings/BackendSection", () => ({ BackendSection: () => null }));
vi.mock("@/features/settings/FeishuSection", () => ({ FeishuSection: () => null }));
vi.mock("@/features/settings/LocalAppSection", () => ({ LocalAppSection: () => null }));
vi.mock("@/features/settings/ProviderDefaultsSection", () => ({ ProviderDefaultsSection: () => null }));
vi.mock("@/features/settings/ProviderProfilesSection", () => ({ ProviderProfilesSection: () => null }));
vi.mock("@/features/settings/StockSourcesSection", () => ({ StockSourcesSection: () => null }));
vi.mock("@/features/settings/TeamSection", () => ({ TeamSection: () => null }));
vi.mock("@/features/settings/VoiceLibrarySection", () => ({ VoiceLibrarySection: () => null }));

import { ALL_SECTIONS, SETTINGS_GROUPS, resolveSettingsLink } from "./settingsSections";
import { SETTINGS_SEARCH } from "@/lib/settingsSearch";

const groupOf = (id: string) => SETTINGS_GROUPS.find((group) => group.sections.some((one) => one.id === id))?.title;

describe("设置页结构", () => {
  it("搜索那一份(settingsSearch,⌘K 也读它)和这里的分区一一对得上:加一页忘了登记就搜不到", () => {
    expect(SETTINGS_SEARCH.map((one) => [one.id, one.label])).toEqual(ALL_SECTIONS.map((one) => [one.id, one.label]));
  });

  it("每个分区搜得到哪些行,也钉在这里:keywords 是手写的,漏一个不会有人发现", () => {
    //: 只钉 id 与 label 时,`keywords` 是一条**无声的**缺口 —— `4777fa580` 才补上「后端」页漏掉的
    //: `settingsWorkspace`:行换了页、加了行,搜索索引没跟上,搜「工作区」什么也搜不到,而没有一条
    //: 测试会红。这里按 id 钉住整份 keywords。**当成集合比**(顺序无关):同一个分区里写在前面的
    //: 只是"先命中先显示",那层行为由 settingsSearch.test 里几条按真实查询的断言钉。空数组 =
    //: 这一页的行还没登记进搜索,补的时候这张表也要跟着动 —— 那正是这一步该被人看见的地方。
    const actual = Object.fromEntries(SETTINGS_SEARCH.map((one) => [one.id, [...one.keywords].sort()]));
    const expected: Record<string, readonly string[]> = {
      account: ["settingsUsername", "displayName", "signature", "settingsPassword", "avatarChange", "signOut"],
      cloud: ["settingsCloudEmail", "settingsCloudSetPassword", "settingsCloudChangePassword", "settingsCloudSignIn", "settingsCloudSignOut"],
      "remote-access": ["remoteAccessTitle", "remoteAccessPair", "remoteAccessDevices", "remoteAccessAutoApprove"],
      team: ["teamInvite", "teamRole", "teamActivity", "renameWorkspace", "deleteWorkspace", "teamLeave"],
      "sidebar-shortcuts": ["sidebarShortcutsDesc", "sidebarShortcutsAdd", "sidebarShortcutsEmpty"],
      appearance: ["settingsTheme", "settingsLanguage", "settingsFont", "appearanceBgTitle", "customCssTitle"],
      dubbing: ["builtinTtsTitle", "voiceLibrary"],
      "provider-chat": ["providerDefaultsTitle"],
      "provider-image": ["providerDefaultsTitle"],
      "provider-video": ["providerDefaultsTitle"],
      "provider-audio": ["providerTtsTitle", "providerPodcastTitle", "providerMusicTitle", "providerDefaultsTitle"],
      "agent-voice": ["agentVoiceEngine", "agentVoiceVoice", "agentVoiceDictationEngine", "agentVoiceSpeakEarly"],
      "agent-memory": [],
      "agent-skills": [],
      "agent-subagents": ["agentSubagentModel", "agentSubagentThinking"],
      "agent-hooks": ["agentHooksActionCommand", "agentHooksActionWorkflow", "agentHooksMomentAfterTool", "agentHooksMomentBeforeTool"],
      "agent-autopilot": [],
      "agent-apps": [],
      feishu: [],
      capabilities: [],
      "stock-media": ["settingsStockProviders", "stockKeySave", "stockKeyFree"],
      backend: ["settingsEndpoint", "serverSwitchLabel", "settingsWorkspace"],
      "local-app": ["settingsStartup", "settingsExternalOpen", "settingsVersion", "updateCheck"],
    };
    expect(actual).toEqual(
      Object.fromEntries(Object.entries(expected).map(([id, keys]) => [id, [...keys].sort()])),
    );
  });

  it("每一页只出现一次", () => {
    const ids = ALL_SECTIONS.map((one) => one.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("只有部署管理员写得了的几页不在设置里", () => {
    //: 成本规则、出站代理与重试、下载源、数据与诊断,以及转写、人声分离、降噪三页本机引擎的安装,
    //: 后端都只许部署管理员写(ensure_deployment_admin)。摆在设置页时普通成员看得到表单、一点就 403 ——
    //: 它们在管理页(features/admin/AdminView,本机引擎在「引擎」tab)。
    const ids = ALL_SECTIONS.map((one) => one.id);
    for (const gone of ["provider-pricing", "network", "ai-runtime", "install-source", "data", "transcribe", "separation", "denoise"]) {
      expect(ids, gone).not.toContain(gone);
    }
  });

  it("配音那一页剩下的是这个工作区的音色库,归「个人与工作区」", () => {
    //: 声音克隆的引擎、解释器、下载源存在整台部署共用的一行配置里,只许部署管理员写 —— 搬去了管理页。
    //: 音色库是工作区的东西,留在这里;不再有「本机引擎」这一组(它剩下的只有安装)。
    expect(groupOf("dubbing")).toBe("studioSettingsPersonal");
    expect(SETTINGS_GROUPS.map((group) => group.title)).not.toContain("studioSettingsLocalEngines");
  });

  it("云端供应商组里只有云端连接", () => {
    //: 语音对话是智能体的说话方式,这个工作区的音色库不是云端连接 —— 都不该出现在「AI 供应商」下面。
    expect(groupOf("agent-voice")).toBe("studioSettingsAgent");
    expect(groupOf("dubbing")).not.toBe("studioSettingsProviders");
  });

  it("智能体怎么做事、从哪儿被叫到,都归「智能体」,不挂在供应商页或「连接与系统」下", () => {
    //: 子智能体的模型与思考档(ADR 0126 决定 1)一度做成「AI 对话」供应商页默认模型里的一格 —— 它只是和默认模型
    //: 存在同一张表里,回答的却是「智能体派活时怎么做」。飞书机器人唯一的用处是在飞书里和智能体对话、批确认卡,
    //: 和「外部应用」同一个问题。
    expect(groupOf("agent-subagents")).toBe("studioSettingsAgent");
    expect(groupOf("agent-hooks")).toBe("studioSettingsAgent");
    expect(groupOf("feishu")).toBe("studioSettingsAgent");
    expect(ALL_SECTIONS.flatMap((one) => one.capabilities ?? [])).not.toContain("subagent");
  });
});

describe("深链", () => {
  it.each([
    ["providers", "provider-chat"],
    ["providers:chat", "provider-chat"],
    ["providers:image", "provider-image"],
    ["providers:video", "provider-video"],
    ["providers:tts", "provider-audio"],
    ["providers:podcast", "provider-audio"],
    //: AI 生成 → 音频里「克隆要先有音色」的「管理音色」发的就是它。
    ["dubbing", "dubbing"],
  ])("%s 落到 %s", (link, id) => {
    //: 这几个是代码里实际发出去的深链 —— 页挪了位置,它们必须还落得到。
    expect(resolveSettingsLink(link)?.id).toBe(id);
  });

  it("供应商深链带着要聚焦的能力", () => {
    expect(resolveSettingsLink("providers:image")?.focus).toBe("image");
  });

  it("认不出来的原地不动,不瞎跳", () => {
    //: 跳到一个无关的页比不跳更让人摸不着头脑。
    expect(resolveSettingsLink("没有这一页")).toBeNull();
    expect(resolveSettingsLink("providers:没有这种能力")).toBeNull();
    //: 挪去管理页的那几页也一样:不在设置里给一个「最接近的」替身。引擎没装的提示走的是
    //: gotoAdmin("engines")(管理员)或一句说明(成员),不再发这几条设置深链。
    for (const moved of ["provider-pricing", "transcribe", "separation", "denoise"]) {
      expect(resolveSettingsLink(moved), moved).toBeNull();
    }
  });
});
