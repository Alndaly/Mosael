import AssetsFeature
import ChatFeature
import ConnectFeature
import CreateFeature
import MeFeature
import MosaelActivities
import MosaelCore
import MosaelPush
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
                .environment(delegate.notifications)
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

/// 系统的回调只交给 App 委托:APNs 令牌、前台收到的通知、点了通知。推送、点开去哪儿、实时活动的发布方因此由它持有。
final class AppDelegate: NSObject, UIApplicationDelegate, @preconcurrency UNUserNotificationCenterDelegate {
    let push = PushCenter()
    let notifications = NotificationRouter()
    /// 实时活动拿到更新令牌就交给 Cloud(ADR 0115 §7):App 在后台时电脑上的任务进度经推送更新锁屏和灵动岛。
    lazy var activities = LiveActivityPublisher { [push] jobID, token, content in
        Task { await push.registerActivity(jobID: jobID, token: token, title: content.title, symbol: content.symbol) }
    }

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        NotificationCategory.register()
        return true
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        Task { await push.received(deviceToken: deviceToken) }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: any Error) {}

    // 下面两个回调用**完成回调**的写法、在主线程上跑(conformance 标了 `@preconcurrency`,系统本来就在主线程调它们)。
    // 不用 async 版:async 函数返回后,系统给的完成回调在并发线程池上被调,UIKit 在那里断言主线程 ——
    // 点一下通知 App 就 SIGABRT(ADR 0121 真机走查时撞上)。

    /// App 在前台:任务的进度本来就长在作品和实时活动上、回复本来就在对话页里流式显示,这两类只进通知中心;
    /// 确认卡要人去批,照常弹出来。
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        let category = NotificationCategory(rawValue: notification.request.content.categoryIdentifier)
        completionHandler(category?.isConfirmation == true ? [.banner, .list, .sound] : [.list])
    }

    /// 点了通知:通知扩展拆开时放进去的「去哪儿」交给路由(ADR 0121 §4)。拆不开的通知没有它,只是打开 App。
    /// 按的是确认卡上的「批准 / 拒绝」(拍板 4):这一下也交给路由,App 连上电脑后由 `MainTabs` 去批。
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        let userInfo = response.notification.request.content.userInfo
        if let link = NotificationLink(userInfo: userInfo) {
            notifications.open(link)
        }
        if let verdict = NotificationVerdict(actionIdentifier: response.actionIdentifier),
           let card = NotificationDecision(userInfo: userInfo) {
            notifications.decide(card, verdict)
        }
        completionHandler()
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
            guard let connection = session.connection, let workspace = session.workspace else { return jobs.stop() }
            jobs.start(connection: connection, workspaceID: workspace.id)
        }
        .onChange(of: jobs.jobs) { _, _ in
            //: 只认服务器刚给的:快照里的「在跑」可能早就结束了,不能拿它起实时活动(ADR 0120)。
            guard jobs.freshness.isLive else { return }
            activities.sync(active: jobs.active.map { LiveActivityContent(job: $0, feed: jobs) },
                            settled: jobs.settledEvents.map { LiveActivityContent(job: $0, feed: jobs) })
        }
        .onChange(of: scenePhase) { _, phase in
            guard phase == .active, let connection = session.connection, let workspace = session.workspace else { return }
            //: 后台期间电脑那头收不到 ping 早把连接关了,手机还以为连着:先探一下,断了就拆,这一轮刷新自己重新连上。
            Task {
                await connection.revalidate()
                await jobs.refresh(connection: connection, workspaceID: workspace.id)
            }
        }
        //: 网络回来了:工作区(离线启动时摆的是快照)与任务马上刷成最新。
        .onChange(of: session.network.reconnects) { _, _ in
            guard case .signedIn = session.phase, let connection = session.connection else { return }
            Task {
                try? await session.loadWorkspaces()
                if let workspace = session.workspace { await jobs.refresh(connection: connection, workspaceID: workspace.id) }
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

/// `MainTabs` 交「批准 / 拒绝」的时机:按了哪张卡、连上电脑没有,两样变了都再看一眼。
private struct DecisionTrigger: Equatable {
    let decision: NotificationRouter.Decision?
    let connected: Bool
}

/// 四个分区:创作是中心(移动端 AI 创作 App 的共同形状),对话、素材、我的(含任务)。
struct MainTabs: View {
    enum Section: Hashable {
        case create, chat, assets, me
    }

    @Environment(SessionStore.self) private var session
    @Environment(NotificationRouter.self) private var notifications
    @Environment(ToastCenter.self) private var toasts
    @State private var section: Section = .create

    var body: some View {
        TabView(selection: $section) {
            Tab(String(localized: "创作"), systemImage: "sparkles", value: .create) { CreateView() }
            Tab(String(localized: "对话"), systemImage: "message", value: .chat) { ChatListView() }
            Tab(String(localized: "素材"), systemImage: "photo.on.rectangle", value: .assets) { AssetsView() }
            //: 不挂红色角标:红点读作「出错 / 有通知」,而在跑的任务已经长在作品上、锁屏和灵动岛上。
            Tab(String(localized: "我的"), systemImage: "person.crop.circle", value: .me) { MeView() }
        }
        .tabBarMinimizeBehavior(.onScrollDown)
        .tint(.mosaelAccent)
        //: 点开了通知(ADR 0121 §4):先切到那个工作区和分区,分区自己再打开那段对话 / 那件作品。
        .onChange(of: notifications.pending, initial: true) { _, link in
            guard let link else { return }
            if session.workspace?.id != link.workspace, let target = session.workspaces.first(where: { $0.id == link.workspace }) {
                session.workspace = target
            }
            section = notifications.destination == .chat ? .chat : .create
        }
        //: 在确认卡的通知上按了「批准 / 拒绝」(ADR 0121 拍板 4):连上电脑就交过去,结果当场说。
        //: 冷启动按进来时连接还没好,`id` 里带着「连上没有」,连上那一刻再跑一次。
        .task(id: DecisionTrigger(decision: notifications.decision, connected: session.connection != nil)) {
            guard let decision = notifications.decision, let connection = session.connection else { return }
            defer { notifications.finishDecision() }
            do {
                try await NotificationDecisions.apply(decision, connection: connection)
                toasts.show(decision.verdict == .approve ? String(localized: "已批准") : String(localized: "已拒绝"),
                            style: .success)
            } catch {
                toasts.show(String(format: String(localized: "没能交给电脑:%@", bundle: .main), error.userMessage),
                            style: .failure)
            }
        }
        //: 冷启动点进来时工作区列表还没读到:读到了再切一次。
        .onChange(of: session.workspaces) { _, workspaces in
            guard let link = notifications.pending, session.workspace?.id != link.workspace,
                  let target = workspaces.first(where: { $0.id == link.workspace }) else { return }
            session.workspace = target
        }
    }
}
