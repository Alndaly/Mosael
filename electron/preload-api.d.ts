/** The one type contract shared by the privileged preload implementation and renderer. */

import type { MacosIslandActivity as LiveActivityWire } from "./macos-island.cjs";

export type RecordingPermissionKind = "camera" | "microphone" | "screen";
export type RecordingPermissionStatus = "not-determined" | "granted" | "denied" | "restricted" | "unknown";

export interface PublishViewState {
  visible: boolean;
  accountId: string | null;
  accountName: string | null;
  url?: string;
  canGoBack?: boolean;
  canGoForward?: boolean;
  loading?: boolean;
  /** 页面标题(页面工具把它记进出处)。 */
  title?: string;
  /** 视图的会话分区:页面工具据此找回对应的浏览器池档案。 */
  partition?: string | null;
  /** 这个会话开着的页面(左侧页面列表),按列表次序。 */
  pages?: PublishPage[];
  /** 一个会话最多同时开几个页面。 */
  pageLimit?: number;
  /** 最近一次因为开满了而拦下新页面的时刻(毫秒时间戳,0 是没有过)。 */
  pageLimitHitAt?: number;
  /** 这个视图现在是不是静着音(默认静音;用户点顶栏那枚音量按钮才出声)。 */
  muted?: boolean;
}

export interface PublishPage {
  id: string;
  title: string;
  url: string;
  /** 网站图标地址(http(s));没有是空串。 */
  favicon: string;
  current: boolean;
}

export interface LivePanelCard {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
  header: number;
  radius: number;
  muted: boolean;
  /** 指针停在这张卡片的网页(原生视图)上 —— 渲染层自己看不见那一块。 */
  hovered: boolean;
  /** 这个会话开着几个页面、当前是第几个(从 1 起)。 */
  pages: number;
  page: number;
}

/** 悬浮面板的缩放手柄:四角 + 四边,按罗盘方位命名。 */
export type LivePanelHandle = "n" | "ne" | "e" | "se" | "s" | "sw" | "w" | "nw";

/**
 * 面板几何的一次改动。`{ x, y }`:拖标题条挪到这里。带 `handle`:拖这个手柄缩放,矩形是指针要的
 * 大小与位置(不带约束)—— 比例(宽高联动)、上下限、窗口边界与锚点都由主进程定。
 */
export type LivePanelLayoutChange =
  | { x: number; y: number }
  | { handle: LivePanelHandle; x: number; y: number; width: number; height: number };

export interface MainStaleStatus {
  /** 主进程启动之后变了的产物(electron/ 下的 .cjs)。 */
  files: string[];
  /** 能不能替用户重启(经 pnpm dev 的 dev-loop 拉起时才能)。 */
  canRestart: boolean;
}

export type MosaelUpdatePhase = "idle" | "unsupported" | "available" | "up-to-date" | "downloading" | "downloaded" | "deferred" | "error" | "installing";

export interface MosaelUpdateInfo {
  current?: string;
  latest?: string;
  hasUpdate?: boolean;
  supportsAutoInstall?: boolean;
  phase?: MosaelUpdatePhase;
  percent?: number;
  transferred?: number;
  total?: number;
  url?: string;
  error?: string;
  manualUrl?: string;
  source?: "r2" | "github" | "github-fallback";
}

export interface LiveViewFrame {
  sessionId: string;
  dataUrl?: string;
  label?: string;
  url?: string;
  settled?: boolean;
}

export interface FloatHint {
  id: string;
  html: string;
  rect: { x: number; y: number; width: number; height: number };
  root: { className: string; style: string; attributes: Record<string, string> };
}

export interface PageSnapshot {
  /** 画面(data URL)。 */
  frame: string;
  /** 网页在窗口里的位置和大小(CSS 像素)。 */
  bounds: { x: number; y: number; width: number; height: number };
}

/** 「保存到本地」的第一步:一个建议文件名(保存框里的默认名,默认目录是系统的下载目录)。**没有路径** —— 目标由保存框产生。 */
export interface SaveFileBeginRequest {
  name: string;
}

export type SaveFileBeginResult =
  | { status: "ready"; id: string }
  /** 用户在保存框里点了取消:调用方静默收场。 */
  | { status: "cancelled" }
  | { status: "failed"; error: string };

export interface SaveFileWriteRequest {
  /** begin 交回来的手柄。 */
  id: string;
  /** 一块字节(最多 8 MiB,见 electron/ipc-contract.cjs 的 MAX_SAVE_CHUNK)。 */
  bytes: Uint8Array;
}

export type SaveFileWriteResult = { status: "writing"; received: number } | { status: "failed"; error: string };

export type SaveFileEndResult = { status: "saved"; path: string } | { status: "failed"; error: string };

/**
 * 「保存到本地」:系统保存框 + 主进程把字节写到用户当场选的那个位置(见 electron/save-file.cjs)。
 *
 * 分四步而不是一把交过去 —— 素材原文件可以有 2 GiB,一条 IPC 消息装不下,渲染层也不该为了存一个文件先把整份
 * 读进内存。用法:begin(弹框)→ write 一块块 → end 收尾到位;中途出错就 abort(临时文件撤掉,用户原来那个
 * 文件一个字节没动)。**取消是 begin 回 `cancelled`,不是异常。**
 */
export interface MosaelSaveFileBridge {
  begin(request: SaveFileBeginRequest): Promise<SaveFileBeginResult>;
  write(request: SaveFileWriteRequest): Promise<SaveFileWriteResult>;
  end(request: { id: string }): Promise<SaveFileEndResult>;
  abort(request: { id: string }): Promise<void>;
}

export interface MosaelPublishBridge {
  login(accountId: string, platform: string): Promise<void>;
  openPage(accountId: string, platform: string): Promise<void>;
  /** 退出登录:清掉这个账号分区里的 cookie/存储,账号回到「需登录」。 */
  signOut(accountId: string, platform: string): Promise<void>;
  inspect(accountId: string, platform: string): Promise<boolean>;
  navigate(url: string): Promise<void>;
  back(): Promise<void>;
  forward(): Promise<void>;
  reload(): Promise<void>;
  hideView(): Promise<void>;
  onViewState(callback: (state: PublishViewState) => void): () => void;
  onPanels(callback: (cards: LivePanelCard[]) => void): () => void;
  setPanelLayout(change: LivePanelLayoutChange): Promise<void>;
  closePanel(id: string): Promise<void>;
  setPanelMuted(id: string, muted: boolean): Promise<void>;
  /** 弹窗开着时收起悬浮面板(原生视图永远压在渲染层之上),关掉再放回。 */
  setPanelsHidden(hidden: boolean): Promise<void>;
  /** 声明式让位(P2):浮层说自己要哪种让法,主进程折算成对原生视图的指令。 */
  setHostLayer(claim: {
    id: string;
    kind: "region" | "cover" | "overlay" | "panels" | "inset";
    active: boolean;
    width?: number;
    side?: "left" | "right";
  }): Promise<void>;
  /** 前台会话的页面列表:切换、关闭、拖动重排(整份新次序)、新建(地址栏同一套归一)、让出左侧的像素宽。 */
  switchPage(id: string): Promise<boolean>;
  closePage(id: string): Promise<boolean>;
  reorderPages(ids: string[]): Promise<boolean>;
  newPage(url: string): Promise<boolean>;
  /**
   * 页面列表展开、收起、临时展开(见 usePageListMotion):先拍下前台网页此刻的画面和它在窗口里该在的位置,渲染层
   * 铺回原处;再声明 `{kind:"cover", active:true}` 把原生视图挪到窗口外,列表就在那张画面上变形;变完关掉。没有前台
   * 网页时 null。
   */
  snapshotPage(): Promise<PageSnapshot | null>;
  /** 键盘交给前台网页(顶栏、页面列表里用鼠标点完之后,接着打字的该是网页)。 */
  focusPage(): Promise<void>;
  /** 点进 Mosael 的壳之后,把键盘交回渲染层(原生视图在前台时不会自己交回来)。 */
  focusHost(): Promise<void>;
  /**
   * 内嵌浏览器外壳(顶栏、页面列表、侧栏)里的悬停说明交给浮层视图,画在原生网页视图上面(DOM 画不上去)。
   * 渲染层量好位置、序列化好内容交过来(见 components/ui/floatLayer);收起时给同一个 id。
   */
  showFloat(hint: FloatHint): void;
  hideFloat(id?: string): void;
  /**
   * 原生视图在前台时,右下角那一整块提示条交给提示条那一块浮层视图画在网页上面(ADR 0051):`rect` 是从最上面那条提示的
   * 左上角到窗口右下角(CSS 像素)。没有提示、视图收起、让开了就收起。
   */
  showToasts(toasts: Omit<FloatHint, "id">): void;
  hideToasts(): void;
  /** 那一块浮层视图上的指针(主窗口的 CSS 坐标):`up` 是点了一下,渲染层据此点真的那条提示。 */
  onToastsPointer(callback: (pointer: ToastsPointer) => void): () => void;
  /**
   * 「保存到本地」:系统保存框 + 主进程写盘(见 electron/save-file.cjs)。**在桌面壳里存文件只走这一条路** ——
   * 锚点那条在跨域时会被 Electron 当成导航(先冒出一个空白页)。
   */
  saveFile: MosaelSaveFileBridge;
}

export interface ToastsPointer {
  type: "move" | "up" | "leave";
  x: number;
  y: number;
}

export interface MosaelBrowserBridge {
  onFrame(callback: (frame: LiveViewFrame) => void): () => void;
  openLogin(opts: {
    partition: string;
    url: string;
    name?: string;
    proxy?: string | null;
    /** 视图还开着就原样亮出来(回到上次那一页);否则打开 url。 */
    resume?: boolean;
    /** 档案钉的浏览器身份(见 BrowserProfile.identity):有它就不看平台规矩。 */
    identity?: "chrome" | "electron";
  }): Promise<{ ok: true } | IpcFailure>;
  /** 清掉一个通用档案里存着的全部登录数据(cookie / 本地存储 / 缓存)。 */
  clearProfile(partition: string): Promise<void>;
  /**
   * 内嵌 ComfyUI 画布的操控方式:触控板(双指平移、捏合缩放)/ 鼠标(滚轮缩放、拖动平移)。只在这个连接的视图里生效 ——
   * 写回 ComfyUI 服务器的那一下被主进程拦下,那台机器前面的人不受影响;每次载入之后主进程再设一次。
   * `outcome`:设好了 / 这版前端没有这个设置 / 视图不在这台 ComfyUI 上 / 前端一直没就绪。
   */
  setComfyNavigation(opts: {
    connectionId: string;
    mode: "trackpad" | "mouse";
  }): Promise<{ ok: true; outcome: "applied" | "unsupported" | "elsewhere" | "notReady" } | IpcFailure>;
  /**
   * ComfyUI 工作台(ADR 0038 §3):亮出这个连接的内嵌视图,注入写死的桥、开始轮询;`path` 给了就打开那一张,`fresh` 是新建一张,
   * 都不给就回到画布上开着的那张。工作流库里打开一张、「新建」(桌面版)都走这里。
   * `outcome`:打开了 / 新建了 / 那台机器上没有这一张 / 这版前端没有「新建」命令 / 视图不在这台 ComfyUI 上 / 前端一直没就绪(比如要先登录)。
   */
  openComfyWorkbench(opts: {
    connectionId: string;
    url: string;
    name?: string;
    path?: string | null;
    fresh?: boolean;
  }): Promise<{ ok: true; outcome: "opened" | "created" | "missing" | "unsupported" | "elsewhere" | "notReady" } | IpcFailure>;
  /** 工作台面板要桥做的一件事(逐项校验;会话不在、桥不在都回原因码,不做)。 */
  comfyWorkbench(opts: { connectionId: string; call: ComfyWorkbenchCall }): Promise<ComfyWorkbenchCallResult>;
  /** 桥那边看到的(主进程规整过):选中、脏标记、能力、事件。`state: null` 是会话结束了(视图收起)。 */
  onComfyWorkbench(callback: (update: { connectionId: string; state: ComfyWorkbenchState | null }) => void): () => void;
}

export type ComfyWorkbenchCall = import("./browser/comfy/comfyWorkbench").WorkbenchCall;
export type ComfyWorkbenchCallResult = import("./browser/comfy/comfyWorkbench").WorkbenchCallResult | IpcFailure;

/**
 * 回话式 IPC(不抛、把失败写进回话的那几条)失败时只有这一种形状:`error` 是原因码 —— 主进程那侧是 `failed`(做的时候出错)
 * 或 `invalid`(参数没过契约),桥那侧另有自己的码(`closed`、`inSubgraph`…);`message` 是给人看的那句。
 */
export interface IpcFailure {
  ok: false;
  error: string;
  message?: string;
}
export type ComfyWorkbenchState = import("./browser/comfy/comfyWorkbench").WorkbenchState;
export type ComfyWorkbenchEvent = import("./browser/comfy/comfyWorkbench").WorkbenchEvent;
export type ComfyWorkbenchExport = import("./browser/comfy/comfyWorkbench").WorkbenchExport;

/** 页面工具作用的那一页。 */
export interface PageToolsPage {
  url: string;
  title: string;
}

/** 一次截屏的结果:PNG 字节 + 出处。 */
export interface PageCaptureResult {
  bytes: Uint8Array;
  width: number;
  height: number;
  /** 整页长图比上限长,只截了前面一段。 */
  truncated: boolean;
  page: PageToolsPage;
  capturedAt: string;
}

export type PageVideoKind = "direct" | "hls" | "dash";

export interface PageVideoCandidate {
  url: string;
  kind: PageVideoKind;
  from: "element" | "network" | "meta";
  mime: string;
  bytes: number | null;
  width: number;
  height: number;
  duration: number | null;
  /** `drm` 是真 DRM(不给下载);`encrypted` 是标准 AES-128(可导入,导入时解密)。 */
  protection: "drm" | "encrypted" | null;
}

export interface PageVideoProbe {
  page: PageToolsPage;
  candidates: PageVideoCandidate[];
  /** 页面上有播放器正在放 DRM 内容。 */
  drm: boolean;
  /** 播放器用的是 MSE 分段流,而网络里没看到能下载的地址。 */
  streamOnly: boolean;
}

export interface PageImageEntry {
  url: string;
  width: number;
  height: number;
  alt: string;
}

export type PageFetchedImage =
  | { url: string; ok: true; bytes: Uint8Array; mime: string }
  | { url: string; ok: false; reason: "failed" | "too_large" | "not_image" | "not_listed" };

/**
 * 浏览器会话顶栏的页面工具。**都作用于前台那个内嵌视图**(主进程自己认是哪个)。
 * 失败时 reject 的消息里带 `page-tools: <原因码>`(no_page / capture_failed / full_page_unavailable)。
 */
export interface MosaelPageToolsBridge {
  capture(mode: "visible" | "full"): Promise<PageCaptureResult>;
  /** 框选第一步:冻结画面并藏起网页,交回那一帧。 */
  beginRegion(): Promise<{ frame: string; width: number; height: number }>;
  /** 框选第二步:按比例(0–1)裁出那一块;null 是取消。网页亮回来。 */
  finishRegion(selection: { x: number; y: number; width: number; height: number } | null): Promise<PageCaptureResult | null>;
  probeVideos(): Promise<PageVideoProbe>;
  listImages(): Promise<{ page: PageToolsPage; images: PageImageEntry[] }>;
  /** 只取最近一次 listImages 列出过的地址。 */
  fetchImages(urls: string[]): Promise<PageFetchedImage[]>;
  readPage(mode: "article" | "selection"): Promise<{ page: PageToolsPage; html: string; selection: string }>;
  /** 内嵌浏览器里点的下载:进度、下好了(等着存)、没下成。返回取消订阅。 */
  onDownload(callback: (notice: PageDownloadNotice) => void): () => void;
  /** 把一份下好的下载存进素材库(用渲染层自己的服务器与会话)。失败时抛出一句已翻好的话。 */
  saveDownload(request: {
    id: string;
    server: string;
    token: string;
    workspaceId: string;
    projectId: string | null;
  }): Promise<{ id: string; name: string; kind: string }>;
}

export interface PageDownloadNotice {
  id: string;
  name: string;
  state: "progress" | "ready" | "failed";
  receivedBytes: number;
  totalBytes: number;
  error?: string;
}

export interface PickPathRequest {
  kind: "directory" | "file";
  /** 对话框标题(一般就是那一格的名字)。 */
  title?: string;
  /** 从哪儿开始:格子里现在的值;空着由系统决定。 */
  defaultPath?: string;
  /** 只给选文件用:`[{ name: "Python", extensions: ["exe"] }]`。 */
  filters?: { name: string; extensions: string[] }[];
}

export interface MosaelDesktopBridge {
  platform: string;
  setTitleOverlay(colors: { color: string; symbolColor: string }): void;
  onFullscreen(callback: (fullscreen: boolean) => void): () => void;
  /** Computer Use 的「被控制中 / 已急停」状态(ADR 0075 安全 2):全局热键与界面按钮共用同一条状态机。 */
  onComputerUseState(callback: (state: { active: boolean; stopped: boolean }) => void): () => void;
  stopComputerUse(): Promise<{ active: boolean; stopped: boolean }>;
  resumeComputerUse(): Promise<{ active: boolean; stopped: boolean }>;
  checkUpdates(): Promise<MosaelUpdateInfo>;
  downloadUpdate(): Promise<MosaelUpdateInfo>;
  installUpdate(): Promise<MosaelUpdateInfo>;
  onUpdateProgress(callback: (info: MosaelUpdateInfo) => void): () => void;
  onUpdateAvailable(callback: (info: MosaelUpdateInfo) => void): () => void;
  reportStatus(status: { runningJobs: number; progress?: number | null }): void;
  /** 把此刻要摆到 macOS 灵动岛上的事交给主进程;非 macOS 时是 no-op。 */
  reportLiveActivities(activities: readonly LiveActivityWire[]): void;
  notifyTask(notice: { title: string; body?: string }): void;
  getOpenAtLogin(): Promise<{ enabled: boolean; needsApproval: boolean } | null>;
  setOpenAtLogin(enabled: boolean): Promise<{ enabled: boolean; needsApproval: boolean } | null>;
  /** 「安装命令行工具」(electron/cli-shim.cjs)。null = 这个环境不提供(开发模式没有打包的后端)。 */
  commandLine: {
    status(): Promise<CommandLineStatus | null>;
    install(): Promise<CommandLineStatus | null>;
  };
  recordingPermissions: {
    getStatus(kind: RecordingPermissionKind): Promise<RecordingPermissionStatus>;
    request(kind: Exclude<RecordingPermissionKind, "screen">): Promise<boolean | null>;
    openSettings(kind: RecordingPermissionKind): Promise<boolean>;
    /**
     * macOS 的屏幕录制没有「主动请求」接口:问一次 `desktopCapturer`,把应用登记进
     * 「屏幕与系统音频录制」列表并触发系统提示。授权后**要重启应用**才生效(macOS 的要求)。
     */
    prepareScreen(): Promise<{ status: RecordingPermissionStatus; screens: number; prompted: boolean }>;
  };
  /**
   * 系统的选文件 / 选文件夹对话框(路径格旁边的「选择…」),从 `defaultPath` 开始;交回选中的路径,取消是 null。
   * 选出来的是**这台电脑**上的路径:只在连着本机后端时有意义(见 frontend components/settings/PathField)。
   */
  pickPath(request: PickPathRequest): Promise<string | null>;
  data: {
    exportDiagnostics(): Promise<{ status: "saved" | "cancelled"; path?: string }>;
    createBackup(token: string): Promise<{ status: "saved" | "cancelled"; path?: string }>;
    applyRestore(stageId: string): Promise<{ status: "restarting" }>;
  };
  /** 内置后端。连崩被认输之后,「重试」经它请主进程真的重拉(正跑着就什么都不做);回的是重拉的结果。 */
  backend?: {
    retry(): Promise<{ status: "ready" | "reused" | "running" | "portTaken" | "exited" | "cancelled" | "timeout" }>;
  };
  /** 开发时主进程过期(正式打包的应用里文件列表永远是空的)。 */
  devMain?: {
    status(): Promise<MainStaleStatus>;
    onStale(callback: (status: MainStaleStatus) => void): () => void;
    /** 只在 canRestart 时可用:Electron 退出后由 dev-loop 重新拉起,vite、后端不动。 */
    restart(): Promise<void>;
  };
  customCss: {
    read(): Promise<string>;
    path(): Promise<string>;
    open(): Promise<string>;
    reveal(): Promise<string>;
    onChange(callback: (css: string) => void): () => void;
  };
}

/** 用户 bin 目录里那个 `mosael` 此刻的样子(electron/cli-shim.cjs 的 cliStatus)。 */
export interface CommandLineStatus {
  /** 脚本的完整路径,如 ~/.local/bin/mosael。 */
  file: string;
  dir: string;
  /** 所在目录在用户终端的 PATH 上。 */
  onPath: boolean;
  /** 装着,且指向这一份 Mosael。 */
  installed: boolean;
  /** 装着,但指向别处(Mosael 挪过位置)。 */
  outdated: boolean;
  /** 同名文件不是 Mosael 写的:没有动它。 */
  foreign: boolean;
}
