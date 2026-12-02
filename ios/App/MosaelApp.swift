import AssetsFeature
import ChatFeature
import ConnectFeature
import CreateFeature
import MeFeature
import MosaelActivities
import MosaelCore
import SwiftUI

/// App 只做组装(ADR 0114 §4):会话、App 级的任务流、实时活动的发布方各一份,交给四个分区。
@main
struct MosaelApp: App {
    @State private var session = SessionStore()
    @State private var jobs = JobsFeed()
    @State private var activities = LiveActivityPublisher()

    var body: some Scene {
        WindowGroup {
            RootView(activities: activities)
                .environment(session)
                .environment(jobs)
                //: 系统相机扫了电脑上的二维码(`mosael://pair?…`):直接去连那台电脑。
                .onOpenURL { url in
                    guard let invite = PairingInvite(url: url) else { return }
                    Task { await session.join(invite, deviceName: ThisDevice.name) }
                }
        }
    }
}

/// 没登录是连服务器 / 登录;登录了是四个分区。任务流跟着工作区开、停,在跑的任务同时发布成实时活动(锁屏 / 灵动岛)。
struct RootView: View {
    @Environment(SessionStore.self) private var session
    @Environment(JobsFeed.self) private var jobs
    @Environment(\.scenePhase) private var scenePhase
    let activities: LiveActivityPublisher

    var body: some View {
        Group {
            if case .signedIn = session.phase {
                MainTabs()
            } else {
                ConnectView()
            }
        }
        .task(id: signedInKey) {
            guard case .signedIn = session.phase else { return jobs.stop() }
            if session.workspaces.isEmpty { try? await session.loadWorkspaces() }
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
            Task { await jobs.refresh(client: client, workspaceID: workspace.id) }
        }
    }

    private var signedInKey: String {
        if case let .signedIn(stored) = session.phase { stored.route.display + stored.username } else { "" }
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
