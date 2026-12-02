import MosaelActivities
import MosaelCore
import MosaelUI
import SwiftUI

/// 我的:现在是谁、连着哪台、在哪个工作区,以及**任务** —— 在跑的在上、结束的在下(和网页端任务中心同一份数据)。
/// 任务的进度平时长在作品上、锁屏和灵动岛上;这里是「全部任务」的那一页。
public struct MeView: View {
    @Environment(SessionStore.self) private var session
    @Environment(JobsFeed.self) private var feed
    /// 连电脑时此刻走的哪条路;通道断了重连会换路(回到家里的 Wi‑Fi 就又是直连),所以隔一会儿再看一眼。
    @State private var via: HostChannel.Via?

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
                    }
                }
                if let failure = feed.failure {
                    Label(failure, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.callout)
                }
                Section {
                    if feed.jobs.isEmpty {
                        Text("没有任务。生成、导出、转写时,进度会出现在这里,也会出现在锁屏和灵动岛上。", bundle: .module)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                    ForEach(feed.active) { TaskRow(job: $0, feed: feed) }
                    ForEach(feed.finished) { TaskRow(job: $0, feed: feed) }
                } header: {
                    Text("任务", bundle: .module)
                }
                Section {
                    Button(role: .destructive) {
                        Task { await session.signOut() }
                    } label: {
                        Label(String(localized: "退出登录", bundle: .module), systemImage: "rectangle.portrait.and.arrow.right")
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
            .refreshable {
                guard let client = session.client, let workspace = session.workspace else { return }
                await feed.refresh(client: client, workspaceID: workspace.id)
            }
        }
        .tint(.mosaelAccent)
    }
}

extension MeView {
    /// 「连着哪儿」那一行:连电脑的再写上此刻走的是哪条路。
    private func routeLine(_ route: Route) -> String {
        switch via {
        case .localNetwork: String(localized: "\(route.display) · 局域网直连", bundle: .module)
        case .relay: String(localized: "\(route.display) · 经 MosaelCloud 中转", bundle: .module)
        case nil: route.display
        }
    }
}
