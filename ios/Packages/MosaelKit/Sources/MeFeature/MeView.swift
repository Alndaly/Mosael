import MosaelActivities
import MosaelCore
import MosaelUI
import SwiftUI
#if canImport(UIKit)
import UIKit
#endif

/// 我的:现在是谁、连着哪台、在哪个工作区,以及全部任务。
///
/// 页面是「一张身份卡 + 三块内容」:身份用品牌色卡承担,Cloud / 设置 / 任务各自一整块面,
/// 块内只用分隔线分行,不再给每一行套框。任务默认把进行中的放前面,结束的放后面。
public struct MeView: View {
    @Environment(SessionStore.self) private var session
    @Environment(JobsFeed.self) private var feed
    @Environment(PushCenter.self) private var push
    @Environment(ToastCenter.self) private var toasts
    @Environment(\.openURL) private var openURL
    /// 连电脑时此刻走的哪条路;通道断了重连会换路(回到家里的 Wi‑Fi 就又是直连),所以隔一会儿再看一眼。
    @State private var via: HostChannel.Via?
    /// 第一次读通道状态之前不把「还没连」说成「断开了」。
    @State private var readVia = false
    /// 手动选择的连接方式;nil 表示还没读到(服务端直连没有这一层)。
    @State private var transportPreference: HostChannel.TransportPreference?
    /// 上一次切换连接路径为什么没成(比如点对点卡在哪一步)。留在连接这段底下,能看清、能复制;
    /// 下次切换成功、或者后来自己连上了当时要的那条路(比如自动重连打通了点对点),就清掉 —— 别一边写「已连上点对点」一边写「没打通」。
    @State private var transportFailure: TransportFailure?
    @State private var switchingTransport = false
    /// 点开的那个任务(底部面板)。
    @State private var openedJob: String?
    @State private var confirmingSignOut = false
    @State private var confirmingCloudSignOut = false
    @State private var confirmingConnectionChange = false
    @State private var showingDevices = false
    /// 这个连接的本地缓存占用(ADR 0120);nil 是还没算出来。
    @State private var cacheUsage: LocalCache.Usage?
    @State private var confirmingClearCache = false
    @State private var jobSearch = ""
    @State private var jobFilter: TaskFilter = .all

    public init() {}

    public var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Spacing.section) {
                    PageHeader(String(localized: "我的", bundle: .module),
                               subtitle: String(localized: "账号、设备和任务", bundle: .module))

                    if case let .signedIn(stored) = session.phase {
                        identityCard(stored)
                        connectionSection(stored)
                    }

                    if let login = session.cloudLogin {
                        cloudSection(login)
                    }

                    if case let .signedIn(stored) = session.phase {
                        settingsSection(stored)
                    }

                    taskSection
                    signOutSection
                }
                .padding(.horizontal, Spacing.section)
                .padding(.top, Spacing.block)
                .padding(.bottom, 72)
            }
            .background(Color.mosaelPageBackground.ignoresSafeArea())
            .scrollDismissesKeyboard(.interactively)
            .refreshable {
                guard let connection = session.connection, let workspace = session.workspace else { return }
                await feed.refresh(connection: connection, workspaceID: workspace.id)
            }
            .task {
                while !Task.isCancelled {
                    via = await session.connection?.via()
                    transportPreference = await session.connection?.transportPreference()
                    readVia = true
                    clearTransportFailureIfResolved()
                    try? await Task.sleep(for: .seconds(5))
                }
            }
            .toolbar(.hidden, for: .navigationBar)
            .sheet(isPresented: $showingDevices) {
                CloudDevicesView(showsClose: true)
            }
            .sheet(item: Binding(get: { openedJob.map(OpenedJob.init) }, set: { openedJob = $0?.id })) { opened in
                TaskDetailView(jobID: opened.id, feed: feed)
                    .presentationDetents([.medium, .large])
                    .presentationDragIndicator(.visible)
            }
        }
        .tint(.mosaelAccent)
    }

    // MARK: - 身份

    private func identityCard(_ stored: StoredSession) -> some View {
        VStack(alignment: .leading, spacing: Spacing.section) {
            HStack(spacing: Spacing.section) {
                Text(initials(stored.displayName))
                    .font(.title2.weight(.bold))
                    .foregroundStyle(.white)
                    .frame(width: 56, height: 56)
                    .background(.white.opacity(0.18), in: .circle)
                    .overlay(Circle().stroke(.white.opacity(0.16), lineWidth: 1))

                VStack(alignment: .leading, spacing: Spacing.inline) {
                    Text(stored.displayName)
                        .font(.title3.weight(.bold))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                    HStack(spacing: Spacing.inline + 1) {
                        Circle().fill(connectionStatus(stored.route).tint).frame(width: 7, height: 7)
                        Text(routeLine(stored.route))
                            .font(.footnote)
                            .foregroundStyle(.white.opacity(0.82))
                            .lineLimit(1)
                    }
                }
                Spacer(minLength: 0)
            }

            if session.workspace != nil {
                workspaceSelector
            }
        }
        .padding(Spacing.section + 2)
        .background {
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .fill(
                    LinearGradient(
                        colors: [Color.mosaelAccent, BrandPalette.violet, Color.mosaelAccent.opacity(0.88)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )
        }
    }

    @ViewBuilder
    private var workspaceSelector: some View {
        if let workspace = session.workspace {
            if session.workspaces.count > 1 {
                Menu {
                    ForEach(session.workspaces) { item in
                        Button {
                            session.workspace = item
                        } label: {
                            if item.id == workspace.id {
                                Label(item.name, systemImage: "checkmark")
                            } else {
                                Text(item.name)
                            }
                        }
                    }
                } label: {
                    workspaceSelectorLabel(workspace, interactive: true)
                }
                .buttonStyle(.plain)
            } else {
                workspaceSelectorLabel(workspace, interactive: false)
            }
        }
    }

    private func workspaceSelectorLabel(_ workspace: Workspace, interactive: Bool) -> some View {
        HStack(spacing: Spacing.block) {
            Image(systemName: "square.stack.3d.up.fill")
                .font(.footnote.weight(.semibold))
            VStack(alignment: .leading, spacing: 1) {
                Text("工作区", bundle: .module)
                    .font(.caption2)
                    .foregroundStyle(.white.opacity(0.62))
                Text(workspace.name)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.white)
                    .lineLimit(1)
            }
            Spacer(minLength: Spacing.block)
            if interactive {
                Image(systemName: "chevron.up.chevron.down")
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(.white.opacity(0.55))
            }
        }
        .padding(.horizontal, Spacing.section)
        .padding(.vertical, Spacing.block)
        .background(.white.opacity(0.14), in: .rect(cornerRadius: 12))
        .contentShape(.rect)
    }

    private func initials(_ name: String) -> String {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.first.map { String($0).uppercased() } ?? "M"
    }

    // MARK: - 连接

    private func connectionSection(_ stored: StoredSession) -> some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            MeSectionTitle("连接")

            MePanel {
                let status = connectionStatus(stored.route)
                MeRow(
                    icon: stored.route.isHost ? "desktopcomputer" : "server.rack",
                    title: stored.route.display,
                    subtitle: status.detail,
                    value: status.value,
                    tint: status.tint
                )

                if case let .host(link) = stored.route {
                    MeDivider()
                    Menu {
                        ForEach(HostChannel.TransportPreference.allCases, id: \.self) { choice in
                            Button {
                                Task { await switchTransport(choice) }
                            } label: {
                                if choice == (transportPreference ?? .automatic) {
                                    Label(transportName(choice), systemImage: "checkmark")
                                } else {
                                    Text(transportName(choice))
                                }
                            }
                            .disabled((choice == .direct || choice == .relay) && link.relay == nil)
                        }
                    } label: {
                        MeRow(
                            icon: "point.3.connected.trianglepath.dotted",
                            title: String(localized: "连接路径", bundle: .module),
                            subtitle: switchingTransport
                                ? String(localized: "正在切换…", bundle: .module)
                                : transportName(transportPreference ?? .automatic),
                            chevron: true
                        )
                    }
                    .buttonStyle(.plain)
                    .disabled(switchingTransport)
                }

                if session.cloudLogin != nil {
                    MeDivider()
                    Button { showingDevices = true } label: {
                        MeRow(
                            icon: "arrow.left.arrow.right",
                            title: String(localized: "切换电脑", bundle: .module),
                            subtitle: String(localized: "账号下的其他电脑", bundle: .module),
                            chevron: true
                        )
                    }
                    .buttonStyle(.plain)
                }

                MeDivider()

                Button { confirmingConnectionChange = true } label: {
                    MeRow(
                        icon: "arrow.triangle.2.circlepath",
                        title: String(localized: "更换连接方式", bundle: .module),
                        subtitle: String(localized: "Cloud、扫码或服务器地址", bundle: .module),
                        chevron: true
                    )
                }
                .buttonStyle(.plain)
                .confirmationDialog(String(localized: "更换连接方式?", bundle: .module),
                                    isPresented: $confirmingConnectionChange, titleVisibility: .visible) {
                    Button(String(localized: "更换连接方式", bundle: .module), role: .destructive) {
                        Task { await session.prepareToSwitchConnection() }
                    }
                } message: {
                    Text("当前连接会断开,回到连接页重新选择 Cloud、扫描二维码或服务器。", bundle: .module)
                }
            }

            //: 这段底下只放一句话:切换失败时是失败原因(取代平时的说明,不另弹提示说第二遍),平时是选路的规则。
            Group {
                if let transportFailure {
                    Label {
                        Text(transportFailure.message).textSelection(.enabled)
                    } icon: {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                    }
                } else {
                    Text("同一 Wi‑Fi 优先局域网直连;不在同一网络时自动经 MosaelCloud 中转。点「连接路径」可以固定走其中一条。", bundle: .module)
                }
            }
            .font(.caption)
            .foregroundStyle(.secondary)
            .padding(.horizontal, Spacing.inline)
        }
    }

    /// 一套状态同时给身份卡和连接行:已连接才说「已连接」,还没读到通道就先说「正在建立通道」,
    /// 读到但没有通道就说「连接已断开」。别让同一行一边写 Connecting、一边写 Connected。
    private func connectionStatus(_ route: Route) -> (detail: String, value: String?, tint: Color) {
        guard route.isHost else {
            //: 直连服务器没有通道可探;任务列表每隔一会儿问它一次,问不通(列表标着「未连接」)时这里也不能再说「已连接」。
            let reachable = feed.freshness.offlineSince == nil
            return (String(localized: "直连服务器", bundle: .module),
                    reachable ? String(localized: "已连接", bundle: .module) : String(localized: "连接已断开", bundle: .module),
                    reachable ? .green : .orange)
        }
        guard readVia else {
            return (String(localized: "正在建立通道", bundle: .module), nil, .orange)
        }
        guard let via else {
            return (String(localized: "连接已断开", bundle: .module), nil, .orange)
        }
        let path = switch via {
        case .localNetwork: String(localized: "局域网直连", bundle: .module)
        case .direct: String(localized: "点对点直连", bundle: .module)
        case .relay: String(localized: "经 MosaelCloud 中转", bundle: .module)
        }
        return (path, String(localized: "已连接", bundle: .module), .green)
    }

    private func transportName(_ choice: HostChannel.TransportPreference) -> String {
        switch choice {
        case .automatic: String(localized: "自动选择", bundle: .module)
        case .localNetwork: String(localized: "仅局域网直连", bundle: .module)
        case .direct: String(localized: "仅点对点直连", bundle: .module)
        case .relay: String(localized: "仅中转", bundle: .module)
        }
    }

    private func switchTransport(_ choice: HostChannel.TransportPreference) async {
        guard let connection = session.connection else { return }
        switchingTransport = true
        defer { switchingTransport = false }
        do {
            try await connection.setTransportPreference(choice)
            transportFailure = nil
        } catch {
            transportFailure = TransportFailure(choice: choice, message: error.userMessage)
        }
        transportPreference = await connection.transportPreference()
        via = await connection.via()
        readVia = true
    }

    private func clearTransportFailureIfResolved() {
        guard let transportFailure, let via, transportFailure.choice.isSatisfied(by: via) else { return }
        self.transportFailure = nil
    }

    // MARK: - Cloud 与设备

    private func cloudSection(_ login: CloudLogin) -> some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            MeSectionTitle("MosaelCloud")

            MePanel {
                MeRow(
                    icon: "cloud.fill",
                    title: login.account ?? String(localized: "MosaelCloud 账号", bundle: .module),
                    subtitle: login.cloud.display,
                    value: String(localized: "已登录", bundle: .module),
                    tint: Color.mosaelAccent
                )

                MeDivider()

                Button(role: .destructive) {
                    confirmingCloudSignOut = true
                } label: {
                    MeRow(
                        icon: "rectangle.portrait.and.arrow.right",
                        title: String(localized: "退出 Cloud 账号", bundle: .module),
                        destructive: true
                    )
                }
                .buttonStyle(.plain)
                .confirmationDialog(String(localized: "退出 Cloud 账号?", bundle: .module),
                                    isPresented: $confirmingCloudSignOut, titleVisibility: .visible) {
                    Button(String(localized: "退出 Cloud 账号", bundle: .module), role: .destructive) {
                        Task { await session.signOutOfCloud() }
                    }
                } message: {
                    Text("退出后,这台手机不会再从云端发现你的电脑;已经连着的电脑不受影响。", bundle: .module)
                }
            }

            Text("退出 Cloud 只会忘掉账号;当前这台电脑的连接和本地服务器不受影响。", bundle: .module)
                .font(.caption)
                .foregroundStyle(.secondary)
                .padding(.horizontal, Spacing.inline)
        }
    }

    // MARK: - 设置

    private func settingsSection(_ stored: StoredSession) -> some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            MeSectionTitle("设置")

            MePanel {
                Button { openAppSettings() } label: {
                    MeRow(
                        icon: "globe",
                        title: String(localized: "语言与地区", bundle: .module),
                        value: languageName,
                        chevron: true
                    )
                }
                .buttonStyle(.plain)

                if stored.route.isHost {
                    MeDivider()
                    notificationSetting
                }

                MeDivider()
                cacheSetting

                MeDivider()

                MeRow(
                    icon: "info.circle",
                    title: String(localized: "版本", bundle: .module),
                    value: Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String
                )
            }

            Text("语言、通知权限在系统设置里的 Mosael 页面调整。", bundle: .module)
                .font(.caption)
                .foregroundStyle(.secondary)
                .padding(.horizontal, Spacing.inline)
        }
    }

    /// 「清除缓存」:右边是这个连接的缓存占了多少;点了先确认,说清图片和视频 / 音频各多少、清了会怎样。
    private var cacheSetting: some View {
        Button { confirmingClearCache = true } label: {
            MeRow(
                icon: "internaldrive",
                title: String(localized: "清除缓存", bundle: .module),
                value: cacheUsage.map { Self.byteCount($0.total) }
            )
        }
        .buttonStyle(.plain)
        .confirmationDialog(String(localized: "清除缓存?", bundle: .module), isPresented: $confirmingClearCache,
                            titleVisibility: .visible) {
            Button(String(localized: "清除缓存", bundle: .module), role: .destructive) {
                Task { await clearCache() }
            }
        } message: {
            if let cacheUsage {
                Text("图片 \(Self.byteCount(cacheUsage.images))、视频和音频 \(Self.byteCount(cacheUsage.media))、列表 \(Self.byteCount(cacheUsage.lists))。清除后再看会重新下载,断网时也看不到上次的列表。",
                     bundle: .module)
            }
        }
        .task(id: session.connection?.cache.directory) { await readCacheUsage() }
    }

    private func readCacheUsage() async {
        cacheUsage = await session.connection?.cache.usage()
    }

    private func clearCache() async {
        guard let cache = session.connection?.cache else { return }
        await cache.clear()
        await readCacheUsage()
        toasts.show(String(localized: "已清除缓存", bundle: .module), style: .success)
    }

    /// 占用写成数字:默认格式会把 0 拼成单词(「Zero kB」),夹在句子中间不通顺。
    private static func byteCount(_ bytes: Int) -> String {
        Int64(bytes).formatted(.byteCount(style: .file, spellsOutZero: false))
    }

    @ViewBuilder
    private var notificationSetting: some View {
        switch push.status {
        case .enabled:
            MeRow(icon: "bell", title: String(localized: "通知", bundle: .module),
                  value: String(localized: "已开启", bundle: .module))
        case .pending:
            MeRow(icon: "bell", title: String(localized: "通知", bundle: .module),
                  value: String(localized: "正在开启…", bundle: .module))
        case .denied:
            Button { openNotificationSettings() } label: {
                MeRow(icon: "bell", title: String(localized: "通知", bundle: .module),
                      value: String(localized: "已关闭", bundle: .module), chevron: true)
            }
            .buttonStyle(.plain)
        case .unavailable:
            MeRow(
                icon: "bell",
                title: String(localized: "通知", bundle: .module),
                subtitle: String(localized: "任务做完的通知要由 MosaelCloud 转发:用 Cloud 账号连这台电脑后才有。", bundle: .module)
            )
        }
    }

    private var languageName: String {
        let code = Locale.current.language.languageCode?.identifier ?? ""
        return Locale.current.localizedString(forLanguageCode: code) ?? code
    }

    // MARK: - 任务

    private var taskSection: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            MeSectionTitle("任务")
            OfflineNotice(feed.freshness)

            //: 第一页还没到时搜索与筛选先占着位(不可点),数据到了任务列表原地换上、不被往下推。
            if !feed.loaded || !feed.jobs.isEmpty {
                Group {
                    searchField
                    filterChips
                }
                .disabled(!feed.loaded)
            }

            MePanel {
                taskContent
            }
            .animation(SkeletonMotion.reveal, value: feed.loaded)
        }
    }

    private var searchField: some View {
        SearchField(String(localized: "搜索任务", bundle: .module), text: $jobSearch)
    }

    private var filterChips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Spacing.block) {
                ForEach(TaskFilter.allCases) { filter in
                    FilterChip(filter.title, isSelected: jobFilter == filter) {
                        withAnimation(.snappy(duration: 0.2)) { jobFilter = filter }
                    }
                }
            }
        }
    }

    @ViewBuilder
    private var taskContent: some View {
        if let failure = feed.failure, feed.jobs.isEmpty {
            HStack(spacing: Spacing.block) {
                Image(systemName: "exclamationmark.triangle.fill")
                Text(failure).lineLimit(3)
            }
            .font(.footnote)
            .foregroundStyle(.red)
            .padding(.horizontal, Spacing.section)
            .padding(.vertical, Spacing.section)
        } else if !feed.loaded {
            ForEach(0..<3, id: \.self) { index in
                //: 和 `jobButton` 里的 `TaskRow` 同一组边距:28 的记号、类型 + 一行说明、右边相对时间。
                SkeletonRow(mark: .circle(28), titleWidth: 88, subtitleWidth: [168, 120, 144][index],
                            lineSpacing: Spacing.inline / 2, trailing: .caption)
                    .padding(.vertical, Spacing.inline / 2)
                    .padding(.horizontal, Spacing.section)
                    .padding(.vertical, Spacing.block)
                if index < 2 { MeDivider() }
            }
        } else if feed.jobs.isEmpty {
            EmptyState(
                symbol: "tray", title: nil,
                detail: String(localized: "没有任务。生成、导出、转写时,进度会出现在这里,也会出现在锁屏和灵动岛上。", bundle: .module),
                placement: .inline
            )
        } else if visibleJobs.isEmpty {
            EmptyState(
                symbol: "line.3.horizontal.decrease.circle", title: nil,
                detail: String(localized: "没有匹配的任务。换个词,或者切换筛选。", bundle: .module),
                placement: .inline
            )
        } else {
            ForEach(Array(visibleOrdered.enumerated()), id: \.element.id) { index, job in
                jobButton(job)
                if index < visibleOrdered.count - 1 { MeDivider() }
            }
        }
    }

    @ViewBuilder
    private func jobButton(_ job: JobSnapshot) -> some View {
        Button { openedJob = job.id } label: {
            TaskRow(job: job, feed: feed)
                .padding(.horizontal, Spacing.section)
                .padding(.vertical, Spacing.block)
        }
        .buttonStyle(.plain)
        .contentShape(.rect)
    }

    // MARK: - 退出

    private var signOutSection: some View {
        MePanel {
            Button(role: .destructive) {
                confirmingSignOut = true
            } label: {
                MeRow(
                    icon: "rectangle.portrait.and.arrow.right",
                    title: String(localized: "退出登录", bundle: .module),
                    destructive: true
                )
            }
            .buttonStyle(.plain)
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

    // MARK: - 数据

    private func openAppSettings() {
        #if canImport(UIKit)
        if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
        #endif
    }

    private func openNotificationSettings() {
        #if canImport(UIKit)
        if let url = URL(string: UIApplication.openNotificationSettingsURLString) { openURL(url) }
        #endif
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
    private var visibleOrdered: [JobSnapshot] { visibleActive + visibleFinished }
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
        guard route.isHost else { return route.display }
        return [route.display, connectionStatus(route).detail]
            .filter { !$0.isEmpty }
            .joined(separator: " · ")
    }
}

/// 底部面板要一个 Identifiable:点开的那个任务的 id。
/// 一次没成的连接路径切换:当时要的是哪条路、为什么没成。
private struct TransportFailure {
    let choice: HostChannel.TransportPreference
    let message: String
}

private struct OpenedJob: Identifiable {
    let id: String
}

// MARK: - 小部件

private struct MeSectionTitle: View {
    let title: LocalizedStringKey

    init(_ title: LocalizedStringKey) { self.title = title }

    var body: some View {
        Text(title, bundle: .module)
            .font(.footnote.weight(.semibold))
            .foregroundStyle(.secondary)
            .padding(.horizontal, Spacing.inline)
    }
}

private struct MePanel<Content: View>: View {
    @ViewBuilder let content: Content

    init(@ViewBuilder content: () -> Content) { self.content = content() }

    var body: some View {
        VStack(spacing: 0) { content }
            .background(panelBackground, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
    }

    private var panelBackground: Color { .mosaelPanelBackground }
}

private struct MeDivider: View {
    var body: some View {
        Divider().padding(.leading, 46)
    }
}

private struct MeRow: View {
    let icon: String
    let title: String
    var subtitle: String?
    var value: String?
    var chevron = false
    var destructive = false
    var tint: Color = .secondary

    var body: some View {
        HStack(spacing: Spacing.block + 2) {
            Image(systemName: icon)
                .font(.body.weight(.medium))
                .foregroundStyle(destructive ? AnyShapeStyle(.red) : AnyShapeStyle(tint))
                .frame(width: 24)

            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .foregroundStyle(destructive ? .red : .primary)
                    .lineLimit(1)
                if let subtitle {
                    Text(subtitle)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                }
            }

            Spacer(minLength: Spacing.block)
            if let value {
                Text(value)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            if chevron {
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.tertiary)
            }
        }
        .padding(.horizontal, Spacing.section)
        .frame(minHeight: 52)
        .contentShape(.rect)
    }
}
