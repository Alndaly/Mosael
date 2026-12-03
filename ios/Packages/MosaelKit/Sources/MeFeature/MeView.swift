import MosaelActivities
import MosaelCore
import MosaelUI
import SwiftUI
#if canImport(UIKit)
import UIKit
#endif

/// 我的:现在是谁、连着哪台、在哪个工作区,以及**任务** —— 在跑的在上、结束的在下(和网页端任务中心同一份数据)。
/// 任务的进度平时长在作品上、锁屏和灵动岛上;这里是「全部任务」的那一页。
public struct MeView: View {
    @Environment(SessionStore.self) private var session
    @Environment(JobsFeed.self) private var feed
    @Environment(PushCenter.self) private var push
    @Environment(\.openURL) private var openURL
    /// 连电脑时此刻走的哪条路;通道断了重连会换路(回到家里的 Wi‑Fi 就又是直连),所以隔一会儿再看一眼。
    @State private var via: HostChannel.Via?
    /// 点开的那个任务(底部面板)。
    @State private var openedJob: String?
    @State private var confirmingSignOut = false
    @State private var jobSearch = ""
    @State private var jobFilter: TaskFilter = .all

    public init() {}

    public var body: some View {
        @Bindable var session = session
        NavigationStack {
            List {
                if case let .signedIn(stored) = session.phase {
                    Section {
                        HStack(spacing: Spacing.section) {
                            Image(systemName: "person.crop.circle.fill")
                                .font(.system(size: 44))
                                .foregroundStyle(.tint)
                            VStack(alignment: .leading, spacing: Spacing.inline / 2) {
                                Text(stored.displayName).font(.headline)
                                Label(routeLine(stored.route), systemImage: stored.route.isHost ? "desktopcomputer" : "server.rack")
                                    .font(.footnote)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        if session.workspaces.count > 1 {
                            Picker(selection: $session.workspace) {
                                ForEach(session.workspaces) { Text($0.name).tag(Optional($0)) }
                            } label: {
                                Text("工作区", bundle: .module)
                            }
                        } else if let workspace = session.workspace {
                            LabeledContent(String(localized: "工作区", bundle: .module), value: workspace.name)
                        }
                        if stored.route.isHost {
                            notificationRow
                        }
                    }
                }
                //: 轮询偶尔失败一次不说(下一轮自己会好,旧的列表照样能看);只有什么都没取到时才说为什么是空的。
                if let failure = feed.failure, feed.jobs.isEmpty {
                    Label(failure, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.callout)
                }
                Section {
                    if !feed.loaded {
                        ForEach(0..<3, id: \.self) { _ in SkeletonRow(leading: 28) }
                    } else if feed.jobs.isEmpty {
                        Text("没有任务。生成、导出、转写时,进度会出现在这里,也会出现在锁屏和灵动岛上。", bundle: .module)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    } else if visibleJobs.isEmpty {
                        Text("没有匹配的任务。换个词,或者切换筛选。", bundle: .module)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                    ForEach(visibleActive + visibleFinished) { job in
                        Button { openedJob = job.id } label: { TaskRow(job: job, feed: feed) }
                            .buttonStyle(.plain)
                            .contentShape(.rect)
                    }
                } header: {
                    Text("任务", bundle: .module)
                }
                Section {
                    Button(role: .destructive) {
                        confirmingSignOut = true
                    } label: {
                        Label(String(localized: "退出登录", bundle: .module), systemImage: "rectangle.portrait.and.arrow.right")
                    }
                    .confirmationDialog(String(localized: "退出登录?", bundle: .module), isPresented: $confirmingSignOut,
                                        titleVisibility: .visible) {
                        Button(String(localized: "退出登录", bundle: .module), role: .destructive) {
                            Task { await session.signOut() }
                        }
                    } message: {
                        Text("退出后要重新连接这台电脑或服务器。", bundle: .module)
                    }
                }
            }
            .task {
                while !Task.isCancelled {
                    via = await session.connection?.via()
                    try? await Task.sleep(for: .seconds(5))
                }
            }
            .navigationTitle(Text("我的", bundle: .module))
            .searchable(text: $jobSearch, prompt: Text("搜索任务", bundle: .module))
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Menu {
                        Picker(String(localized: "任务筛选", bundle: .module), selection: $jobFilter) {
                            ForEach(TaskFilter.allCases) { filter in
                                Text(filter.title).tag(filter)
                            }
                        }
                        .pickerStyle(.inline)
                    } label: {
                        Image(systemName: jobFilter == .all ? "line.3.horizontal.decrease.circle" : "line.3.horizontal.decrease.circle.fill")
                    }
                    .accessibilityLabel(Text("筛选任务", bundle: .module))
                }
            }
            .sheet(item: Binding(get: { openedJob.map(OpenedJob.init) }, set: { openedJob = $0?.id })) { opened in
                TaskDetailView(jobID: opened.id, feed: feed)
                    .presentationDetents([.medium, .large])
                    .presentationDragIndicator(.visible)
            }

            .refreshable {
                guard let client = session.client, let workspace = session.workspace else { return }
                await feed.refresh(client: client, workspaceID: workspace.id)
            }
        }
        .tint(.mosaelAccent)
    }

    private var filteredJobs: [JobSnapshot] {
        let needle = jobSearch.trimmingCharacters(in: .whitespacesAndNewlines)
        return feed.jobs.filter { job in
            guard jobFilter.accepts(job) else { return false }
            guard !needle.isEmpty else { return true }
            return feed.kind(job.kind).label.localizedCaseInsensitiveContains(needle)
                || (job.message ?? "").localizedCaseInsensitiveContains(needle)
        }
    }

    private var visibleActive: [JobSnapshot] { filteredJobs.filter(\.status.isActive) }
    private var visibleFinished: [JobSnapshot] { filteredJobs.filter { !$0.status.isActive } }
    private var visibleJobs: [JobSnapshot] { filteredJobs }
}

private enum TaskFilter: String, CaseIterable, Identifiable {
    case all, active, finished, failed
    var id: String { rawValue }

    var title: String {
        switch self {
        case .all: String(localized: "全部任务", bundle: .module)
        case .active: String(localized: "进行中", bundle: .module)
        case .finished: String(localized: "已结束", bundle: .module)
        case .failed: String(localized: "失败", bundle: .module)
        }
    }

    func accepts(_ job: JobSnapshot) -> Bool {
        switch self {
        case .all: true
        case .active: job.status.isActive
        case .finished: !job.status.isActive
        case .failed: job.status == .failed
        }
    }
}

extension MeView {
    /// 「连着哪儿」那一行:连电脑的再写上此刻走的是哪条路。
    private func routeLine(_ route: Route) -> String {
        switch via {
        case .localNetwork: String(localized: "\(route.display) · 局域网直连", bundle: .module)
        case .direct: String(localized: "\(route.display) · 点对点直连", bundle: .module)
        case .relay: String(localized: "\(route.display) · 经 MosaelCloud 中转", bundle: .module)
        case nil: route.display
        }
    }
}

extension MeView {
    /// 通知:只有经 MosaelCloud 连电脑时才有(推送要由常在线的 Cloud 发);系统里关了就给一个去设置的口。
    @ViewBuilder private var notificationRow: some View {
        switch push.status {
        case .enabled:
            LabeledContent(String(localized: "通知", bundle: .module), value: String(localized: "已开启", bundle: .module))
        case .pending:
            LabeledContent(String(localized: "通知", bundle: .module), value: String(localized: "正在开启…", bundle: .module))
        case .denied:
            Button {
                #if canImport(UIKit)
                if let url = URL(string: UIApplication.openNotificationSettingsURLString) { openURL(url) }
                #endif
            } label: {
                LabeledContent(String(localized: "通知", bundle: .module), value: String(localized: "已关闭 · 去设置打开", bundle: .module))
            }
        case .unavailable:
            VStack(alignment: .leading, spacing: Spacing.inline / 2) {
                Text("通知", bundle: .module)
                Text("任务做完的通知要由 MosaelCloud 转发:用 Cloud 账号连这台电脑后才有。", bundle: .module)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
    }
}

/// 底部面板要一个 Identifiable:点开的那个任务的 id。
private struct OpenedJob: Identifiable {
    let id: String
}
