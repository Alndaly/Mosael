import AssetsFeature
import ChatFeature
import ConnectFeature
import CreateFeature
import MeFeature
import MosaelActivities
import MosaelCore
import MosaelUI
import SwiftUI
import UserNotifications

/// App 只做组装(ADR 0114 §4):会话、App 级的任务流、推送、实时活动的发布方各一份,交给四个分区。
@main
struct MosaelApp: App {
    @UIApplicationDelegateAdaptor private var delegate: AppDelegate
    @State private var session = SessionStore()
    @State private var jobs = JobsFeed()
    @State private var toasts = ToastCenter()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            RootView(activities: delegate.activities)
                .environment(session)
                .environment(jobs)
                .environment(toasts)
                .environment(delegate.push)
                .toastHost(toasts)
                //: 系统相机扫了电脑上的二维码(`mosael://pair?…`):直接去连那台电脑。
                //: 分享扩展用 `mosael://share-import` 打开 App,让主 App 消费 App Group 里的素材。
                .onOpenURL { url in
                    if url.host == "share-import" {
                        Task { await importShared() }
                        return
                    }
                    guard let invite = PairingInvite(url: url) else { return }
                    Task { await session.join(invite, deviceName: ThisDevice.name) }
                }
                .task(id: session.workspace?.id) { await importShared() }
                .onChange(of: scenePhase) { _, phase in
                    if phase == .active { Task { await importShared() } }
                }
        }
    }

    @MainActor
    private func importShared() async {
        guard let report = await SharedInbox.importPending(session: session) else { return }
        let imported = report.imported + report.importedURLs
        if imported > 0 {
            toasts.show(String(format: String(localized: "已从分享导入 %lld 个素材", bundle: .main), imported), style: .success)
        }
        if report.failed > 0 {
            toasts.show(String(format: String(localized: "有 %lld 个分享项没能导入", bundle: .main), report.failed), style: .failure)
        }
    }
}

/// 系统的回调只交给 App 委托:APNs 令牌、前台收到的通知。推送和实时活动的发布方因此由它持有。
final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    let push = PushCenter()
    /// 实时活动拿到更新令牌就交给 Cloud(ADR 0115 §7):App 在后台时电脑上的任务进度经推送更新锁屏和灵动岛。
    lazy var activities = LiveActivityPublisher { [push] jobID, token, content in
        Task { await push.registerActivity(jobID: jobID, token: token, title: content.title, symbol: content.symbol) }
    }

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        Task { await push.received(deviceToken: deviceToken) }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: any Error) {}

    /// App 在前台:任务的进度本来就长在作品和实时活动上,任务通知只进通知中心;确认卡要人去批,照常弹出来。
    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
                                            willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        notification.request.content.threadIdentifier == "confirmations" ? [.banner, .list, .sound] : [.list]
    }
}

/// 没登录是连服务器 / 登录;登录了是四个分区。任务流跟着工作区开、停,在跑的任务同时发布成实时活动(锁屏 / 灵动岛)。
struct RootView: View {
    @Environment(SessionStore.self) private var session
    @Environment(JobsFeed.self) private var jobs
    @Environment(PushCenter.self) private var push
    @Environment(\.scenePhase) private var scenePhase
    let activities: LiveActivityPublisher

    var body: some View {
        Group {
            switch session.phase {
            case .signedIn:
                MainTabs()
            case .cloudOnly:
                CloudTabs()
            default:
                ConnectView()
            }
        }
        .task(id: signedInKey) {
            guard case .signedIn = session.phase else {
                jobs.stop()
                return await push.deactivate()
            }
            if session.workspaces.isEmpty { try? await session.loadWorkspaces() }
            await push.activate(for: session.connection?.route)
        }
        .task(id: session.workspace?.id) {
            guard let client = session.client, let workspace = session.workspace else { return jobs.stop() }
            jobs.start(client: client, workspaceID: workspace.id)
        }
        .onChange(of: jobs.jobs) { _, _ in
            activities.sync(active: jobs.active.map { LiveActivityContent(job: $0, feed: jobs) },
                            settled: jobs.settledEvents.map { LiveActivityContent(job: $0, feed: jobs) })
        }
        .onChange(of: scenePhase) { _, phase in
            guard phase == .active, let client = session.client, let workspace = session.workspace else { return }
            //: 后台期间电脑那头收不到 ping 早把连接关了,手机还以为连着:先探一下,断了就拆,这一轮刷新自己重新连上。
            Task {
                await session.connection?.revalidate()
                await jobs.refresh(client: client, workspaceID: workspace.id)
            }
        }
    }

    private var signedInKey: String {
        switch session.phase {
        case let .signedIn(stored): stored.route.display + stored.username
        case let .cloudOnly(login): "cloud:" + login.cloud.display
        default: ""
        }
    }
}

/// 还没有电脑时的两个分区:设备、账号。连接电脑成功后换成正常的创作四分区。
struct CloudTabs: View {
    var body: some View {
        TabView {
            Tab(String(localized: "设备"), systemImage: "desktopcomputer") { CloudDevicesView() }
            Tab(String(localized: "我的"), systemImage: "person.crop.circle") { CloudAccountView() }
        }
        .tint(.mosaelAccent)
    }
}

/// 四个分区:创作是中心(移动端 AI 创作 App 的共同形状),对话、素材、我的(含任务)。
struct MainTabs: View {
    var body: some View {
        TabView {
            Tab(String(localized: "创作"), systemImage: "sparkles") { CreateView() }
            Tab(String(localized: "对话"), systemImage: "message") { ChatListView() }
            Tab(String(localized: "素材"), systemImage: "photo.on.rectangle") { AssetsView() }
            //: 不挂红色角标:红点读作「出错 / 有通知」,而在跑的任务已经长在作品上、锁屏和灵动岛上。
            Tab(String(localized: "我的"), systemImage: "person.crop.circle") { MeView() }
        }
        .tabBarMinimizeBehavior(.onScrollDown)
        .tint(.mosaelAccent)
    }
}
