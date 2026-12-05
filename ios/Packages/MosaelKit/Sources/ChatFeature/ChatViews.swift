import MosaelCore
import MosaelUI
import Observation
import PhotosUI
import SwiftUI

/// 对话(ADR 0114 §6 第 3 步):会话列表 → 一条会话。和 AI Studio「对话」同一份数据;
/// 智能体在做的事(生成、导出)照常进任务中心、上灵动岛,这里只说话。
public struct ChatListView: View {
    @Environment(SessionStore.self) private var session
    @Environment(ToastCenter.self) private var toasts
    @Environment(NotificationRouter.self) private var notifications
    @State private var chat = ChatStore()
    @State private var path: [String] = []
    @State private var search = ""
    @State private var runningOnly = false
    @Environment(\.scenePhase) private var scenePhase

    public init() {}

    public var body: some View {
        NavigationStack(path: $path) {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Spacing.section) {
                    PageHeader(String(localized: "对话", bundle: .module),
                               subtitle: String(localized: "和智能体接着聊", bundle: .module))
                    OfflineNotice(chat.sessionsFreshness)
                    //: 第一页还没到时搜索条也先占着位(不可点):大多数人是有对话的,数据到了列表原地换上,
                    //: 不会被后出现的搜索条整体往下推一截。确实一条都没有时它才收起。
                    if !chat.sessionsLoaded || !chat.sessions.isEmpty {
                        searchControls.disabled(!chat.sessionsLoaded)
                    }

                    ChatPanel {
                        sessionContent
                    }
                    .animation(SkeletonMotion.reveal, value: chat.sessionsLoaded)
                }
                .padding(.horizontal, Spacing.section)
                .padding(.top, Spacing.block)
                .padding(.bottom, 72)
            }
            .background(Color.mosaelPageBackground.ignoresSafeArea())
            .scrollDismissesKeyboard(.interactively)
            .toolbar(.hidden, for: .navigationBar)
            .navigationDestination(for: String.self) { id in
                ConversationView(sessionID: id, chat: chat)
            }
            //: 点开了一条回复 / 确认卡的通知(ADR 0121 §4):直接进那段对话。工作区由 App 外壳先切好。
            .onChange(of: notifications.conversation(in: session.workspace?.id), initial: true) { _, id in
                guard let id else { return }
                path = [id]
                notifications.finish()
            }
            .safeAreaInset(edge: .bottom) {
                HStack {
                    Spacer()
                    Button { newChat() } label: {
                        Label(String(localized: "新对话", bundle: .module), systemImage: "square.and.pencil")
                            .font(.headline)
                            .padding(.horizontal, Spacing.inline)
                            .frame(height: 44)
                    }
                    .buttonStyle(.glassProminent)
                }
                .padding(.horizontal, Spacing.section)
                .padding(.bottom, Spacing.block)
            }
            .refreshable { await refresh() }
        }
        .tint(.mosaelAccent)
        .task(id: session.workspace?.id) { await refresh() }
        //: 从别的分区切回来时再看一眼机器上的历史:快照只是先垫着,桌面端刚新建 / 改过的对话
        //: 应该在这一次进入就看到。第一次出现由上面的 task 负责,不要重复请求。
        .onAppear {
            guard chat.sessionsLoaded else { return }
            Task { await refresh() }
        }
        //: 从后台回来也同步一次:电脑上的对话可能是在 App 挂起期间新建 / 更新的。
        .onChange(of: scenePhase) { _, phase in
            guard phase == .active, chat.sessionsLoaded else { return }
            Task { await refresh() }
        }
        //: 网络回来了:显示着的快照(「未连接」)马上刷成最新,不等人去下拉。
        .onChange(of: session.network.reconnects) { _, _ in
            Task { await refresh() }
        }
        .onChange(of: chat.failure) { _, failure in
            if failure != nil, let message = chat.takeFailure() { toasts.show(message, style: .failure) }
        }
    }

    private var visibleSessions: [ChatSession] {
        let needle = search.trimmingCharacters(in: .whitespacesAndNewlines)
        return chat.sessions.filter { item in
            (!runningOnly || item.running)
                && (needle.isEmpty
                    || item.title.localizedCaseInsensitiveContains(needle)
                    || item.place.localizedCaseInsensitiveContains(needle)
                    || item.workspaceName.localizedCaseInsensitiveContains(needle))
        }
        .sorted { lhs, rhs in
            if lhs.running != rhs.running { return lhs.running }
            return lhs.updatedAt > rhs.updatedAt
        }
    }

    private func refresh() async {
        guard let connection = session.connection, !session.workspaces.isEmpty else { return }
        await chat.refreshSessions(connection: connection, workspaces: session.workspaces)
    }

    private func newChat() {
        guard let client = session.client, let workspace = session.workspace else { return }
        Task {
            do {
                path.append(try await chat.newSession(client: client, workspaceID: workspace.id))
                await refresh()
            } catch {
                toasts.show(error.userMessage, style: .failure)
            }
        }
    }

    private var searchControls: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            SearchField(String(localized: "搜索对话", bundle: .module), text: $search)
            HStack(spacing: Spacing.block) {
                FilterChip(String(localized: "全部", bundle: .module), isSelected: !runningOnly) {
                    runningOnly = false
                }
                FilterChip(String(localized: "进行中", bundle: .module), isSelected: runningOnly) {
                    runningOnly = true
                }
            }
        }
    }

    @ViewBuilder
    private var sessionContent: some View {
        if !chat.sessionsLoaded {
            //: 和 `ChatSessionRow` 同一个结构、同一组边距:40 的圆角图标、标题 + 一行说明、右箭头。
            ForEach(0..<8, id: \.self) { index in
                SkeletonRow(
                    mark: .rounded(40, cornerRadius: 12),
                    titleWidth: [176, 132, 204, 148][index % 4],
                    subtitleWidth: [112, 148, 96, 128][index % 4],
                    trailing: .chevron
                )
                .padding(.horizontal, Spacing.section)
                .padding(.vertical, Spacing.block + 2)
                .frame(minHeight: 64)
                if index < 7 { ChatDivider() }
            }
        } else if chat.sessions.isEmpty {
            chatEmpty(
                icon: "bubble.left.and.bubble.right",
                title: String(localized: "还没有对话", bundle: .module),
                detail: String(localized: "点右下角「新对话」,让智能体替你找素材、写脚本、出图出片。", bundle: .module)
            )
        } else if visibleSessions.isEmpty {
            chatEmpty(
                icon: "magnifyingglass",
                title: String(localized: "没有匹配的对话", bundle: .module),
                detail: String(localized: "换个词,或者关掉「进行中」。", bundle: .module)
            )
        } else {
            ForEach(Array(visibleSessions.enumerated()), id: \.element.id) { index, item in
                NavigationLink(value: item.id) {
                    ChatSessionRow(item: item, showsWorkspace: session.workspaces.count > 1)
                }
                .buttonStyle(.plain)
                if index < visibleSessions.count - 1 { ChatDivider() }
            }
        }
    }

    private func chatEmpty(icon: String, title: String, detail: String) -> some View {
        VStack(spacing: Spacing.block) {
            Image(systemName: icon).font(.title2).foregroundStyle(.tertiary)
            Text(title).font(.headline)
            Text(detail)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .padding(.horizontal, Spacing.section + 8)
        .padding(.vertical, 32)
    }

}

private struct ChatPanel<Content: View>: View {
    @ViewBuilder let content: Content
    init(@ViewBuilder content: () -> Content) { self.content = content() }

    var body: some View {
        VStack(spacing: 0) { content }
            .background(panelColor, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
    }

    private var panelColor: Color { .mosaelPanelBackground }
}

private struct ChatDivider: View {
    var body: some View { Divider().padding(.leading, 58) }
}

private struct ChatSessionRow: View {
    let item: ChatSession
    let showsWorkspace: Bool

    var body: some View {
        HStack(spacing: Spacing.section) {
            ZStack {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(Color.mosaelAccent.opacity(0.14))
                Image(systemName: "bubble.left.and.bubble.right.fill")
                    .font(.body)
                    .foregroundStyle(Color.mosaelAccent)
            }
            .frame(width: 40, height: 40)

            VStack(alignment: .leading, spacing: Spacing.inline) {
                HStack(spacing: Spacing.block) {
                    Text(item.title)
                        .font(.body.weight(.medium))
                        .lineLimit(1)
                    if item.running {
                        ProgressView().controlSize(.mini)
                    }
                }
                Text([
                    showsWorkspace ? item.workspaceName : nil,
                    item.place,
                    item.updatedAt.formatted(.relative(presentation: .named)),
                ].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }

            Spacer(minLength: Spacing.block)
            Image(systemName: "chevron.right")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.tertiary)
        }
        .padding(.horizontal, Spacing.section)
        .padding(.vertical, Spacing.block + 2)
        .frame(minHeight: 64)
        .contentShape(.rect)
    }
}

/// 一条会话:气泡(我的在右、强调色;它的在左、次级面),底下一个输入框。
struct ConversationView: View {
    @Environment(SessionStore.self) private var session
    let sessionID: String
    let chat: ChatStore
    @State private var draft = ""
    @FocusState private var typing: Bool
    /// 这一条要带的附件:挑完就传进素材库,传好的排在输入框上面,发送时以标记写进正文(见 ChatAttachment)。
    @State private var attachments: [ChatAttachment] = []
    @State private var uploading = 0
    @State private var choosingPhotos = false
    @State private var choosingFiles = false
    @State private var picks: [PhotosPickerItem] = []
    @State private var dictation = ChatDictation()
    /// 是否贴着底部:流式输出每来一帧都 `scrollTo`,用户往上翻时会被一直拽回去。
    @State private var followsBottom = true
    /// 用户手指还在滚 / 惯性还没停时先不跟随,否则流式输出会和手势抢滚动。
    @State private var userScrolling = false
    /// 几何读数是否在底部(距底 48pt 内)。箭头只看这个和 `followsBottom`,不再拿过期读数。
    @State private var isAtBottom = true
    /// 自己发消息时强制回到最新一次;用户往上翻时的流式输出不碰它。
    @State private var scrollToLatestRequest = 0
    /// 进入会话后的第一次贴底不要动画:加载历史时逐条插入会触发多次贴底,动画看起来像「页面自己滑了一下」。
    @State private var initialScrollDone = false
    /// 过程 / 步骤的展开状态放在这一层:消息列表用的是 `LazyVStack`,行被回收时
    /// 不能把用户刚点开的东西又收回去。
    @State private var expansion = ChatExpansion()
    @State private var confirmations = ConfirmationStore()
    @Environment(ToastCenter.self) private var toasts

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: Spacing.block) {
                    if chat.openedSession == sessionID { OfflineNotice(chat.transcriptFreshness) }
                    if chat.openedSession != sessionID || !chat.transcriptLoaded {
                        ForEach(0..<4, id: \.self) { index in TurnSkeleton(mine: index % 2 == 0) }
                    }
                    ForEach(chat.transcript) { ChatTurnView(message: $0, expansion: expansion).id($0.id) }
                    //: 正在回复的这一段:过程在上一行、结果在下一行;还没出字时结果是三个跳动的点。
                    if let live = chat.live {
                        LiveTurnView(live: live, expansion: expansion).id(Self.liveID)
                    }
                    if !confirmations.cards.isEmpty, let connection = session.connection, let workspaceID {
                        PendingConfirmationsView(
                            store: confirmations, connection: connection,
                            workspaceID: workspaceID, sessionID: sessionID
                        )
                        .id(Self.confirmationsID)
                    }
                }
                .padding(Spacing.section)
                .animation(SkeletonMotion.reveal, value: chat.openedSession == sessionID && chat.transcriptLoaded)
            }
            .dismissesKeyboard()
            .onScrollPhaseChange { _, phase in
                //: `.animating` 是程序化滚动(包括键盘顶高时系统补的滚动),不能当成用户往上翻。
                userScrolling = phase == .interacting || phase == .decelerating
            }
            .onScrollGeometryChange(for: Bool.self) { geometry in
                //: 用 visibleRect 算可见区域底边到内容底边的距离;containerSize 不扣安全区,
                //: 有输入面板 / 键盘时会把「已经到底」算成还差一截。
                let distance = max(0, geometry.contentSize.height - geometry.visibleRect.maxY)
                return distance <= 48
            } action: { _, atBottom in
                isAtBottom = atBottom
                //: 到底就恢复跟随;离开底部只在用户自己滚动时解除。
                if atBottom {
                    followsBottom = true
                } else if userScrolling {
                    followsBottom = false
                }
            }
            .overlay(alignment: .bottomTrailing) {
                if !isAtBottom, !followsBottom {
                    Button {
                        followsBottom = true
                        scrollToEnd(proxy, animated: true)
                    } label: {
                        Image(systemName: "arrow.down")
                            .font(.body.weight(.semibold))
                            .frame(width: 40, height: 40)
                            .foregroundStyle(.primary)
                            .background(.regularMaterial, in: .circle)
                            .overlay(Circle().strokeBorder(.separator, lineWidth: 0.5))
                    }
                    .buttonStyle(.plain)
                    .padding(.trailing, Spacing.section)
                    .padding(.bottom, Spacing.block)
                    .accessibilityLabel(Text("回到最新", bundle: .module))
                    .transition(.opacity)
                }
            }
            .onChange(of: chat.transcript.count) { _, _ in
                if followsBottom, !userScrolling { scrollToEnd(proxy, animated: initialScrollDone) }
            }
            .onChange(of: chat.live) { _, _ in
                if followsBottom, !userScrolling { scrollToEnd(proxy, animated: false) }
            }
            .onChange(of: confirmations.cards.count) { _, _ in
                if followsBottom, !userScrolling { scrollToEnd(proxy, animated: initialScrollDone) }
            }
            .onChange(of: expansion.historyToggles) { _, _ in
                //: 流式输出还在长时点开 / 收起上面一段已经结束的过程:停下贴底,让那一段留在手指下面;
                //: 想回到最新,右下角的箭头还在。
                if chat.live != nil { followsBottom = false }
            }
            .onChange(of: scrollToLatestRequest) { _, _ in
                followsBottom = true
                //: 进会话的第一次请求(历史刚加载完)直接落到底;之后的发送 / 键盘才用动画。
                scrollToEnd(proxy, animated: initialScrollDone)
                initialScrollDone = true
            }
            .onChange(of: typing) { _, focused in
                //: 键盘弹起会把 ScrollView 和输入面板一起顶高;等键盘动画走完再贴底,
                //: 否则滚动按旧的可视高度算,最后一行会被键盘或输入面板盖住。
                guard focused, followsBottom else { return }
                Task { @MainActor in
                    try? await Task.sleep(for: .milliseconds(350))
                    if followsBottom { scrollToLatestRequest += 1 }
                }
            }
        }
        .safeAreaInset(edge: .bottom) { composer }
        .sheet(item: $expansion.selectedStep) { step in
            ProcessStepSheet(step: step)
                .presentationDetents([.medium, .large])
                .presentationDragIndicator(.visible)
        }
        .photosPicker(isPresented: $choosingPhotos, selection: $picks, maxSelectionCount: 9, matching: .any(of: [.images, .videos]))
        .fileImporter(isPresented: $choosingFiles, allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
            if case let .success(urls) = result { attach(urls.compactMap(PickedFiles.item(from:))) }
        }
        .onChange(of: picks) { _, items in
            guard !items.isEmpty else { return }
            picks = []
            Task { attach(await PickedFiles.items(from: items)) }
        }
        .navigationBarTitleDisplayMode(.inline)
        .navigationTitle(chat.sessions.first { $0.id == sessionID }?.title ?? "")
        .toolbar(.visible, for: .navigationBar)
        //: 进了一条对话就是在说话:底下是输入框,不该再有分区栏抢位置、引人跳走。返回键回列表。
        .toolbarVisibility(.hidden, for: .tabBar)
        .task {
            guard let connection = session.connection else { return }
            await chat.open(connection: connection, sessionID: sessionID)
            await chat.resume(connection: connection, sessionID: sessionID)
            followsBottom = true
            await Task.yield()
            scrollToLatestRequest += 1
        }
        .onChange(of: session.network.reconnects) { _, _ in
            guard let connection = session.connection else { return }
            Task { await chat.open(connection: connection, sessionID: sessionID) }
        }
        .task(id: sessionID) {
            guard let connection = session.connection, let workspaceID else { return }
            while !Task.isCancelled {
                await confirmations.refresh(connection: connection, workspaceID: workspaceID, sessionID: sessionID)
                try? await Task.sleep(for: .seconds(2))
            }
        }
        .onChange(of: confirmations.failure) { _, message in
            guard let message else { return }
            toasts.show(message, style: .failure)
            confirmations.takeFailure()
        }
        .onChange(of: dictation.transcript) { _, text in
            guard let text, !text.isEmpty else { return }
            let separator = draft.isEmpty || draft.hasSuffix("\n") ? "" : " "
            draft += separator + text
            dictation.clearTranscript()
        }
        .onChange(of: dictation.failure) { _, message in
            guard let message else { return }
            toasts.show(message, style: .failure)
            dictation.clearFailure()
        }
        .onDisappear {
            if dictation.isRecording { dictation.cancel() }
        }
    }

    private static let liveID = "live-reply"
    private static let confirmationsID = "pending-confirmations"

    private var workspaceID: String? {
        chat.sessions.first { $0.id == sessionID }?.workspaceID ?? session.workspace?.id
    }

    /// 新的一句、或逐字流又长了一截:贴着最底下。逐字流每帧都来,不做动画(否则一直在抖)。
    private func scrollToEnd(_ proxy: ScrollViewProxy, animated: Bool = true) {
        let target: AnyHashable? = if !confirmations.cards.isEmpty {
            AnyHashable(Self.confirmationsID)
        } else if chat.live != nil {
            AnyHashable(Self.liveID)
        } else {
            chat.transcript.last.map { AnyHashable($0.id) }
        }
        guard let target else { return }
        if animated {
            withAnimation { proxy.scrollTo(target, anchor: .bottom) }
        } else {
            proxy.scrollTo(target, anchor: .bottom)
        }
    }

    /// 输入面板:附件一排(有才出现)、「+」(相册 / 文件)、输入框、发送。一块玻璃,浮在对话上面。
    private var composer: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            if !attachments.isEmpty || uploading > 0 {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: Spacing.block) {
                        ForEach(attachments) { attachment in
                            AttachmentTile(attachment: attachment, size: 52)
                                .previewOnTap(attachment.kind == "image" ? .asset(attachment.assetID) : nil)
                                .overlay(alignment: .topTrailing) {
                                    Button {
                                        attachments.removeAll { $0.id == attachment.id }
                                    } label: {
                                        Image(systemName: "xmark.circle.fill").symbolRenderingMode(.palette)
                                            .foregroundStyle(.white, .black.opacity(0.55))
                                    }
                                    .padding(2)
                                    .accessibilityLabel(Text("去掉这个附件", bundle: .module))
                                }
                        }
                        ForEach(0..<uploading, id: \.self) { _ in
                            ProgressView().frame(width: 52, height: 52)
                        }
                    }
                }
            }
            if dictation.isRecording {
                HStack(spacing: Spacing.inline) {
                    Circle().fill(.red).frame(width: 6, height: 6)
                    Text("正在听 \(dictation.elapsed)s / 120s · 再点一下麦克风结束", bundle: .module)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Spacer(minLength: 0)
                    AudioLevelBars(level: dictation.level)
                }
            }
            if !confirmations.cards.isEmpty, !followsBottom {
                Button {
                    scrollToLatestRequest += 1
                } label: {
                    HStack(spacing: Spacing.inline) {
                        Image(systemName: "exclamationmark.shield")
                        Text(confirmations.cards.count == 1
                             ? String(localized: "有 1 个操作待确认", bundle: .module)
                             : String(localized: "有 \(confirmations.cards.count) 个操作待确认", bundle: .module))
                        Spacer(minLength: 0)
                        Image(systemName: "chevron.right").font(.caption2)
                    }
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.orange)
                    .padding(.horizontal, Spacing.block)
                    .padding(.vertical, Spacing.inline)
                    .background(.orange.opacity(0.12), in: .rect(cornerRadius: 10))
                }
                .buttonStyle(.plain)
            }
            //: 输入区按 ChatGPT 移动端分两行:上面整行写字,下面一行放附件 / 语音 / 发送。
            //: 写长句时输入框自己长高,不会把动作按钮挤到屏幕外。
            TextField(String(localized: "说点什么…", bundle: .module), text: $draft, axis: .vertical)
                .lineLimit(1...6)
                .focused($typing)
                .padding(.horizontal, Spacing.inline)
                .padding(.vertical, 2)

            HStack(spacing: Spacing.block) {
                Menu {
                    Button { choosingPhotos = true } label: {
                        Label(String(localized: "照片或视频", bundle: .module), systemImage: "photo.on.rectangle")
                    }
                    Button { choosingFiles = true } label: {
                        Label(String(localized: "文件", bundle: .module), systemImage: "folder")
                    }
                } label: {
                    Image(systemName: "plus")
                        .font(.body.weight(.semibold))
                        .frame(width: 32, height: 32)
                        .foregroundStyle(.secondary)
                        .background(.quaternary, in: .circle)
                }
                .accessibilityLabel(Text("添加附件", bundle: .module))

                dictationButton
                Spacer(minLength: 0)
                Button(action: send) {
                    Image(systemName: "arrow.up")
                        .font(.body.weight(.semibold))
                        .frame(width: 32, height: 32)
                        .foregroundStyle(.white)
                        .background(canSend ? Color.mosaelAccent : Color.secondary.opacity(0.4), in: .circle)
                }
                .disabled(!canSend)
                .accessibilityLabel(Text("发送", bundle: .module))
            }
        }
        .padding(Spacing.section)
        .glassEffect(.regular, in: .rect(cornerRadius: 24))
        .padding(.horizontal, Spacing.section)
        .padding(.bottom, Spacing.block)
    }

    /// 麦克风:空闲时开始录,录音中变成停止,转写时转圈。录音只走一次临时文件,不产生素材。
    private var dictationButton: some View {
        Button {
            guard let connection = session.connection else { return }
            Task {
                await dictation.toggle { data in
                    try await Dictation.transcribe(client: connection.client, audio: data)
                }
            }
        } label: {
            Group {
                switch dictation.phase {
                case .transcribing:
                    ProgressView()
                        .controlSize(.small)
                case .recording:
                    Image(systemName: "stop.fill")
                        .font(.body.weight(.semibold))
                        .foregroundStyle(.white)
                        .frame(width: 32, height: 32)
                        .background(Color.red, in: .circle)
                case .idle:
                    Image(systemName: "mic.fill")
                        .font(.body.weight(.semibold))
                        .foregroundStyle(.secondary)
                        .frame(width: 32, height: 32)
                        .background(.quaternary, in: .circle)
                }
            }
            .frame(width: 32, height: 32)
        }
        .disabled(dictation.phase == .transcribing)
        .accessibilityLabel(Text(dictation.isRecording ? "结束录音" : "语音输入", bundle: .module))
    }

    private var canSend: Bool {
        !chat.replying && uploading == 0 && dictation.phase == .idle
            && (!draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !attachments.isEmpty)
    }

    private func send() {
        guard let connection = session.connection else { return }
        followsBottom = true
        scrollToLatestRequest += 1
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        let sending = attachments
        draft = ""
        attachments = []
        Task { await chat.send(connection: connection, sessionID: sessionID, text: text, attachments: sending) }
    }

    /// 挑好的文件逐个传进素材库;传好一个就排进附件一排。
    private func attach(_ items: [AssetUpload.Item]) {
        guard !items.isEmpty, let client = session.client, let workspace = session.workspace else { return }
        uploading += items.count
        Task {
            for item in items {
                defer { uploading -= 1 }
                do {
                    let asset = try await AssetUpload.upload(client: client, workspaceID: workspace.id, item: item)
                    attachments.append(ChatAttachment(asset: asset))
                } catch {
                    toasts.show(error.userMessage, style: .failure)
                }
            }
        }
    }
}

/// 一个附件的小方块:图片 / 视频是缩略图,其余是图标 + 文件名。
struct AttachmentTile: View {
    let attachment: ChatAttachment
    let size: CGFloat

    var body: some View {
        Group {
            if attachment.kind == "image" || attachment.kind == "video" {
                AssetImage(attachment.assetID)
                    .overlay(alignment: .bottomLeading) {
                        if attachment.kind == "video" {
                            Image(systemName: "play.fill").font(.caption2).foregroundStyle(.white).shadow(radius: 2).padding(4)
                        }
                    }
            } else {
                VStack(spacing: 2) {
                    Image(systemName: attachment.kind == "audio" ? "waveform" : "doc")
                        .font(.title3)
                    Text(attachment.name).font(.caption2).lineLimit(1).truncationMode(.middle)
                }
                .foregroundStyle(.secondary)
                .padding(Spacing.inline)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(.quaternary)
            }
        }
        .frame(width: size, height: size)
        .clipShape(.rect(cornerRadius: 10))
        .accessibilityLabel(Text(attachment.name))
    }
}

/// 「回复中」:和助手的气泡同一个形状、同一块底,里面三个点依次起伏 —— 一眼看出是它在打字,而不是一个空的气泡。
struct TypingBubble: View {
    var body: some View {
        HStack {
            TimelineView(.animation(minimumInterval: 1 / 30)) { timeline in
                let t = timeline.date.timeIntervalSinceReferenceDate
                HStack(spacing: 5) {
                    ForEach(0..<3, id: \.self) { index in
                        let phase = sin((t * 2 * .pi / 1.2) - Double(index) * 0.7)
                        Circle()
                            .frame(width: 7, height: 7)
                            .opacity(0.35 + 0.65 * max(0, phase))
                            .offset(y: -3 * max(0, phase))
                    }
                }
                .foregroundStyle(.secondary)
            }
            .frame(height: 20)
            .padding(.horizontal, Spacing.section + 2)
            .padding(.vertical, Spacing.block + 2)
            .background(.quaternary, in: .rect(cornerRadius: 18))
            Spacer(minLength: 48)
        }
        .accessibilityElement()
        .accessibilityLabel(Text("正在回复", bundle: .module))
    }
}

/// 对话里过程的展开状态与打开着的步骤详情。放在 `LazyVStack` 外面(`ConversationView` 持有):
///
/// - 行被回收、正在流的那一轮落库换成历史行,点开的过程都不会自己收回去(块的 id 两边一样,见 `TimelineItem`);
/// - 步骤详情面板挂在会话这一层,不挂在某一行上 —— 挂在行上时,那一行一被替换(流式这一轮落库)面板就被系统关掉。
@MainActor
@Observable
final class ChatExpansion {
    private var processes: [String: Bool] = [:]
    /// 正在看详情的那一步;`nil` 就是没开面板。
    var selectedStep: TurnStep?
    /// 用户点开 / 收起**已经结束**的过程时 +1。会话据此暂停贴底:流式输出还在长时,
    /// 点开上面一段过程不该被每一帧的贴底拽走。
    private(set) var historyToggles = 0

    /// 默认收着:没点过就按折叠画。
    func process(_ key: String) -> Bool {
        processes[key] ?? false
    }

    func toggleProcess(_ key: String, live: Bool) {
        processes[key] = !process(key)
        if !live { historyToggles += 1 }
    }
}

/// 气泡上不该出现机器码:重启中断已经有一条人话正文,`backend restarted mid-turn` 只是稳定标记。
private func shownError(_ message: ChatMessage) -> String? {
    guard let error = message.error else { return nil }
    if error == "backend restarted mid-turn" { return nil }
    return error
}

/// 一条对话消息:助手按时间线画(旁白、过程交替);用户消息只有气泡。
///
/// 过程不套进气泡的底色里 —— 它是「这一步做了什么」,不是回答本身(电脑端同一种排法)。
struct ChatTurnView: View {
    let message: ChatMessage
    let expansion: ChatExpansion

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            if message.role == .assistant, !message.blocks.isEmpty {
                TurnBlocksView(blocks: message.blocks, streaming: false, expansion: expansion)
                //: 时间线里没有正文(只有过程)时,正文 / 报错照旧画在后面。
                if message.blocks.contains(where: { $0.kind == .text }) {
                    if let error = shownError(message) {
                        Text(error).font(.footnote).foregroundStyle(.red)
                    }
                } else {
                    Bubble(message: message)
                }
            } else {
                //: 没有时间线的老消息:整轮过程一段,正文在下。
                if message.role == .assistant, !message.steps.isEmpty {
                    ProcessTimelineView(
                        key: TurnBlock.legacyKey(message.steps),
                        steps: message.steps,
                        live: false,
                        duration: message.durationSeconds,
                        expansion: expansion
                    )
                }
                Bubble(message: message)
            }
            MessageMetaFooter(message: message)
        }
    }
}

/// 正在流出来的这一轮。和落库后的 `ChatTurnView` 走**同一条**分支、同一套块 id:
/// 出第一个字、落库,版面都不换结构,点开的过程也不收回去。还什么都没有时是三个跳动的点。
struct LiveTurnView: View {
    let live: LiveReply
    let expansion: ChatExpansion

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            if !live.blocks.isEmpty {
                TurnBlocksView(blocks: live.blocks, streaming: true, expansion: expansion)
                if !live.blocks.contains(where: { $0.kind == .text }), !live.text.isEmpty {
                    Bubble(text: live.text, mine: false)
                }
            } else {
                if !live.steps.isEmpty {
                    ProcessTimelineView(
                        key: TurnBlock.legacyKey(live.steps),
                        steps: live.steps,
                        live: true,
                        duration: nil,
                        expansion: expansion
                    )
                }
                if live.text.isEmpty {
                    if live.steps.isEmpty { TypingBubble() }
                } else {
                    Bubble(text: live.text, mine: false)
                }
            }
        }
    }
}

/// 一轮的时间线:旁白留在工具之间(和电脑端 AgentTurnContent 同一顺序)。
private struct TurnBlocksView: View {
    let blocks: [TurnBlock]
    /// 这一轮还在流:只有**还有步骤在跑**的那一段画成「正在处理」,前面已经结束的段照常收成「已处理」。
    let streaming: Bool
    let expansion: ChatExpansion

    var body: some View {
        ForEach(blocks) { block in
            if block.kind == .text {
                MarkdownView(block.text)
                    .frame(maxWidth: .infinity, alignment: .leading)
            } else if !block.steps.isEmpty {
                ProcessTimelineView(
                    key: block.id,
                    steps: block.steps,
                    live: streaming && block.steps.contains(where: \.running),
                    duration: block.duration,
                    expansion: expansion
                )
            }
        }
    }
}

/// 一条消息的脚注:两侧都有,长得一样。助手这边是相对时间 / 耗时 / tokens / 花费,
/// 用户这边只有发出的时间。电脑端在 `messageUsage.tsx` 里也是这个顺序。
private struct MessageMetaFooter: View {
    let message: ChatMessage

    var body: some View {
        HStack(spacing: Spacing.block) {
            if message.role == .user { Spacer(minLength: 48) }
            HStack(spacing: Spacing.inline + 1) {
                Text(message.createdAt, style: .relative)
                    .accessibilityLabel(message.createdAt.formatted(date: .abbreviated, time: .shortened))
                if message.role == .assistant {
                    if let duration = message.durationSeconds {
                        Text("·")
                        Text(durationLabel(duration))
                    }
                    if let tokens = message.totalTokens, tokens > 0 {
                        Text("·")
                        Text("\(tokens.formatted()) tokens")
                            .accessibilityLabel(tokensAccessibility(tokens))
                    }
                    if let cost = costLabel {
                        Text("·")
                        Text(cost)
                    }
                }
            }
            .lineLimit(1)
            .minimumScaleFactor(0.8)
            if message.role != .user { Spacer(minLength: 48) }
        }
        .font(.caption2)
        .foregroundStyle(.tertiary)
        .padding(.horizontal, Spacing.inline)
    }

    private func durationLabel(_ seconds: Double) -> String {
        if seconds < 60 { return String(format: "%.1fs", seconds) }
        let total = Int(seconds.rounded())
        return "\(total / 60)m \(total % 60)s"
    }

    private func tokensAccessibility(_ total: Int) -> String {
        if let input = message.inputTokens, let output = message.outputTokens {
            return "\(total.formatted()) tokens, \(input.formatted()) in, \(output.formatted()) out"
        }
        return "\(total.formatted()) tokens"
    }

    private var costLabel: String? {
        guard let micros = message.costMicros, micros > 0, let currency = message.currency else { return nil }
        return (Double(micros) / 1_000_000).formatted(
            .currency(code: currency).precision(.fractionLength(4))
        )
    }
}

struct Bubble: View {
    let text: String
    let error: String?
    let mine: Bool

    init(message: ChatMessage) {
        text = message.content
        error = shownError(message)
        mine = message.role == .user
    }

    /// 正在逐字长出来的那一段:还没落库,只有正文。
    init(text: String, mine: Bool) {
        self.text = text
        error = nil
        self.mine = mine
    }

    var body: some View {
        if showsBubble {
            HStack {
                if mine { Spacer(minLength: 48) }
                VStack(alignment: .leading, spacing: Spacing.inline) {
                    let parts = ChatAttachment.split(text)
                    if !parts.attachments.isEmpty {
                        HStack(spacing: Spacing.inline) {
                            ForEach(parts.attachments) { attachment in
                                AttachmentTile(attachment: attachment, size: 88)
                                    .previewOnTap(attachment.kind == "image" ? .asset(attachment.assetID) : nil)
                            }
                        }
                    }
                    //: 失败的那一轮,正文往往就是那句报错:同一句话只说一遍(红字)。
                    if !parts.text.isEmpty, parts.text != error {
                        //: 助手的回复按 Markdown 画(和桌面端同一套 GFM);自己发的照原文,不把 `*`、`%` 当成格式。
                        if mine {
                            Text(verbatim: parts.text)
                        } else {
                            MarkdownView(parts.text)
                        }
                    }
                    if let error {
                        Text(error).font(.footnote).foregroundStyle(.red)
                    }
                }
                .padding(.horizontal, mine ? Spacing.section : 0)
                .padding(.vertical, mine ? Spacing.block : 0)
                .foregroundStyle(mine ? .white : .primary)
                .background {
                    if mine {
                        RoundedRectangle(cornerRadius: 18).fill(Color.mosaelAccent)
                    }
                }
                .textSelection(.enabled)
                if !mine { Spacer(minLength: 48) }
            }
        }
    }

    /// 只有过程、没有正文的那一轮:过程本身已经画在 `ChatTurnView` 里,不再补一个空气泡。
    private var showsBubble: Bool {
        let parts = ChatAttachment.split(text)
        return !parts.attachments.isEmpty || !parts.text.isEmpty || error != nil
    }
}

/// 三格电平:开口就动,静音或选错麦克风就一直是空的 —— 那正是要让人看见的事。
private struct AudioLevelBars: View {
    let level: Double

    var body: some View {
        HStack(alignment: .bottom, spacing: 2) {
            ForEach(Array([0.5, 0.78, 1.0].enumerated()), id: \.offset) { _, weight in
                Capsule()
                    .fill(Color.red)
                    .frame(width: 2.5, height: max(2, 12 * level * weight))
            }
        }
        .frame(width: 16, height: 12, alignment: .bottom)
        .accessibilityHidden(true)
    }
}

/// 一轮回复的过程。**只留一行摘要**;步骤收在摘要下面,点某一步打开详情面板。
///
/// 形制参考 Codex / Claude 的移动端:运行中只显示「正在处理 · 当前动作」,
/// 落库后收成「已处理 · N 步 · 3m 1s」;展开后是一列安静的任务步骤,
/// 每一步再点开是一个独立面板,不在行内层层展开(行内展开会改变滚动高度,也很难点中)。
struct ProcessTimelineView: View {
    let key: String
    let steps: [TurnStep]
    let live: Bool
    let duration: Double?
    let expansion: ChatExpansion

    private var expanded: Bool { expansion.process(key) }
    private var thinkingStep: TurnStep? {
        steps.count == 1 && steps[0].kind == .thinking ? steps[0] : nil
    }
    private var current: TurnStep? {
        steps.last(where: \.running) ?? steps.last
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                if let step = thinkingStep {
                    expansion.selectedStep = step
                } else {
                    withAnimation(.snappy) { expansion.toggleProcess(key, live: live) }
                }
            } label: {
                summary
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .padding(.vertical, Spacing.block)

            if expanded, thinkingStep == nil {
                ProcessDetailRail {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(steps) { step in
                            Button {
                                expansion.selectedStep = step
                            } label: {
                                ProcessStepRow(step: step)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
                .transition(.opacity)
            }
        }
    }

    private var summary: some View {
        HStack(spacing: Spacing.block) {
            if let step = thinkingStep {
                if step.running {
                    ProgressView().controlSize(.small).frame(width: 18, height: 18)
                } else {
                    Image(systemName: "brain")
                        .font(.system(size: 13))
                        .frame(width: 18, height: 18)
                }
                Text(step.running ? "思考中" : "已思考")
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.secondary)
                Spacer(minLength: Spacing.block)
                if let duration = step.duration {
                    Text(Self.format(duration))
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.tertiary)
                }
            } else {
                if live {
                    ProgressView().controlSize(.small).frame(width: 18, height: 18)
                } else {
                    Image(systemName: "checkmark.circle")
                        .font(.system(size: 14))
                        .frame(width: 18, height: 18)
                        .foregroundStyle(.tertiary)
                }
                VStack(alignment: .leading, spacing: 1) {
                    Text(live ? "正在处理" : "已处理 · \(steps.count) 步")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    if live, let current {
                        Text(current.kind == .thinking ? "思考中" : current.title)
                            .font(.caption)
                            .foregroundStyle(.tertiary)
                            .lineLimit(1)
                    }
                }
                Spacer(minLength: Spacing.block)
                if !live, let duration {
                    Text(Self.format(duration))
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.tertiary)
                } else if live {
                    Text("\(steps.count) 步")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.tertiary)
                }
            }
            Image(systemName: "chevron.right")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.tertiary)
                .rotationEffect(.degrees(expanded ? 90 : 0))
        }
    }

    fileprivate static func format(_ seconds: Double) -> String {
        if seconds < 60 {
            return "\(seconds.formatted(.number.precision(.fractionLength(seconds < 10 ? 1 : 0))))s"
        }
        let minutes = Int(seconds / 60)
        let rest = Int(seconds.rounded()) % 60
        return rest > 0 ? "\(minutes)m \(rest)s" : "\(minutes)m"
    }
}

/// 展开的步骤挂在一条从图标中线垂下来的竖线下;正文和上面的标题同一个起点。
private struct ProcessDetailRail<Content: View>: View {
    let content: Content

    init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            Rectangle()
                .fill(.separator)
                .frame(width: 1)
                .padding(.leading, 12)
            content
                .padding(.leading, Spacing.section)
                .padding(.bottom, Spacing.inline)
        }
    }
}

/// 摘要展开后的一个任务步骤。**自身不再展开**;点它打开独立面板。
private struct ProcessStepRow: View {
    let step: TurnStep

    var body: some View {
        HStack(spacing: Spacing.block) {
            marker
                .frame(width: 16, height: 16)
            Text(step.title)
                .font(step.kind == .thinking ? .footnote.weight(.medium) : .system(.footnote, design: .monospaced).weight(.medium))
                .lineLimit(1)
            Spacer(minLength: Spacing.block)
            if step.running {
                Text("进行中", bundle: .module)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else if step.failed {
                Text("失败", bundle: .module)
                    .font(.caption)
                    .foregroundStyle(.red)
            }
            if let duration = step.duration {
                Text(ProcessTimelineView.format(duration))
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.tertiary)
            }
            Image(systemName: "chevron.right")
                .font(.caption2.weight(.semibold))
                .foregroundStyle(.quaternary)
        }
        .padding(.vertical, 7)
        .contentShape(.rect)
    }

    @ViewBuilder
    private var marker: some View {
        if step.running {
            ProgressView().controlSize(.mini)
        } else if step.kind == .thinking {
            Image(systemName: "brain")
                .font(.system(size: 12))
                .foregroundStyle(.secondary)
        } else if step.failed {
            Image(systemName: "exclamationmark.circle")
                .font(.system(size: 12))
                .foregroundStyle(.red)
        } else {
            Image(systemName: "checkmark")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(.green)
        }
    }
}

/// 一步的完整输入 / 输出。独立面板有空间放长结果,也不会把对话行高撑开。
private struct ProcessStepSheet: View {
    let step: TurnStep
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Spacing.section) {
                    HStack(spacing: Spacing.block) {
                        if step.kind == .thinking {
                            Image(systemName: "brain").foregroundStyle(.secondary)
                        } else {
                            Image(systemName: step.failed ? "exclamationmark.circle" : "wrench.and.screwdriver")
                                .foregroundStyle(step.failed ? AnyShapeStyle(.red) : AnyShapeStyle(.secondary))
                        }
                        Text(step.title)
                            .font(.headline)
                            .lineLimit(2)
                        Spacer(minLength: Spacing.block)
                        if let duration = step.duration {
                            Text(ProcessTimelineView.format(duration))
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.tertiary)
                        }
                    }

                    if step.kind == .thinking {
                        Text(step.detail)
                            .font(.body)
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                    } else {
                        if let args = step.args {
                            DetailSection(label: "输入", text: args)
                        }
                        if let result = step.result {
                            DetailSection(label: "输出", text: result)
                        }
                        if step.args == nil, step.result == nil {
                            Text("这次调用没有留下输入或输出。", bundle: .module)
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
                .padding(Spacing.section)
            }
            .navigationTitle(Text("步骤详情", bundle: .module))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button(String(localized: "完成", bundle: .module)) { dismiss() }
                }
            }
        }
    }
}

private struct DetailSection: View {
    let label: LocalizedStringKey
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            Text(label)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            Text(text)
                .font(.system(.caption, design: .monospaced))
                .textSelection(.enabled)
                .padding(Spacing.section)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(.quaternary, in: .rect(cornerRadius: 8))
        }
    }
}

/// 打开一条对话、消息还没到时的骨架,照着真实的一轮画:
/// - 自己发的:右边一个强调色气泡的位置(一行正文 + 上下 8 的内边距),底下一行时间;
/// - 助手的:**不是气泡** —— 一行过程摘要(图标 + 「已处理 · N 步」)、几行正文、一行脚注。
struct TurnSkeleton: View {
    let mine: Bool

    var body: some View {
        VStack(alignment: mine ? .trailing : .leading, spacing: Spacing.block) {
            if mine {
                //: 气泡本身就是那一块骨架(一层);里面不再画一条字的骨架 —— 那是同一件事画两遍。
                Text(verbatim: " ")
                    .font(.body)
                    .hidden()
                    .frame(width: 160)
                    .padding(.horizontal, Spacing.section)
                    .padding(.vertical, Spacing.block)
                    .background { SkeletonBlock(cornerRadius: 18) }
                    .frame(maxWidth: .infinity, alignment: .trailing)
            } else {
                HStack(spacing: Spacing.block) {
                    SkeletonBlock(cornerRadius: 9).frame(width: 18, height: 18)
                    SkeletonText(.subheadline.weight(.medium), width: 96)
                    Spacer(minLength: Spacing.block)
                }
                .padding(.vertical, Spacing.block)
                VStack(alignment: .leading, spacing: Spacing.inline) {
                    SkeletonText(.body)
                    SkeletonText(.body)
                    SkeletonText(.body, width: 180)
                }
            }
            SkeletonText(.caption2, width: mine ? 48 : 120)
                .padding(.horizontal, Spacing.inline)
        }
        .accessibilityHidden(true)
    }
}
