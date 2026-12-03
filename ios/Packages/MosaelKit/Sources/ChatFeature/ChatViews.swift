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
    @State private var chat = ChatStore()
    @State private var path: [String] = []
    @State private var search = ""
    @State private var runningOnly = false
    @Environment(\.scenePhase) private var scenePhase

    public init() {}

    public var body: some View {
        NavigationStack(path: $path) {
            List {
                if !chat.sessionsLoaded {
                    //: 第一页还没到:画几行将要出现的样子,不是一片空白。
                    ForEach(0..<8, id: \.self) { _ in SkeletonRow() }
                }
                ForEach(visibleSessions) { item in
                    NavigationLink(value: item.id) {
                        VStack(alignment: .leading, spacing: Spacing.inline / 2) {
                            HStack {
                                Text(item.title).font(.body.weight(.medium)).lineLimit(1)
                                if item.running {
                                    ProgressView().controlSize(.mini)
                                }
                            }
                            Text([
                                session.workspaces.count > 1 ? item.workspaceName : nil,
                                item.place,
                                item.updatedAt.formatted(.relative(presentation: .named)),
                            ].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
            .overlay {
                if chat.sessionsLoaded, chat.sessions.isEmpty {
                    ContentUnavailableView {
                        Label(String(localized: "还没有对话", bundle: .module), systemImage: "bubble.left.and.bubble.right")
                    } description: {
                        Text("让智能体替你找素材、写脚本、出图出片;它做的事会出现在任务里。", bundle: .module)
                    } actions: {
                        Button(String(localized: "新对话", bundle: .module)) { newChat() }.buttonStyle(.borderedProminent)
                    }
                } else if chat.sessionsLoaded, visibleSessions.isEmpty {
                    ContentUnavailableView {
                        Label(String(localized: "没有匹配的对话", bundle: .module), systemImage: "magnifyingglass")
                    } description: {
                        Text("换个词,或者关掉「只看进行中」。", bundle: .module)
                    } actions: {
                        Button(String(localized: "清除筛选", bundle: .module)) {
                            search = ""
                            runningOnly = false
                        }
                    }
                }
            }
            .navigationTitle(Text("对话", bundle: .module))
            .searchable(text: $search, prompt: Text("搜索对话", bundle: .module))
            .navigationDestination(for: String.self) { id in
                ConversationView(sessionID: id, chat: chat)
            }
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Menu {
                        Toggle(isOn: $runningOnly) {
                            Label(String(localized: "只看进行中", bundle: .module), systemImage: "bolt.horizontal.circle")
                        }
                    } label: {
                        Image(systemName: runningOnly ? "line.3.horizontal.decrease.circle.fill" : "line.3.horizontal.decrease.circle")
                    }
                    .accessibilityLabel(Text("筛选对话", bundle: .module))
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        newChat()
                    } label: {
                        Image(systemName: "square.and.pencil")
                    }
                    .accessibilityLabel(Text("新对话", bundle: .module))
                }
            }
            .refreshable { await refresh() }
        }
        .tint(.mosaelAccent)
        .task(id: session.workspace?.id) { await refresh() }
        //: 从别的分区切回来时再看一眼机器上的历史:这里没有缓存,桌面端刚新建 / 改过的对话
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
    }

    private func refresh() async {
        guard let client = session.client, !session.workspaces.isEmpty else { return }
        await chat.refreshSessions(client: client, workspaces: session.workspaces)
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
    /// 自己发消息时强制回到最新一次;用户往上翻时的流式输出不碰它。
    @State private var scrollToLatestRequest = 0
    /// 过程 / 步骤的展开状态放在这一层:消息列表用的是 `LazyVStack`,行被回收时
    /// 不能把用户刚点开的东西又收回去。
    @State private var expansion = ChatExpansion()
    @State private var confirmations = ConfirmationStore()
    @Environment(ToastCenter.self) private var toasts

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: Spacing.block) {
                    if chat.openedSession != sessionID {
                        ForEach(0..<4, id: \.self) { index in BubbleSkeleton(mine: index % 2 == 1) }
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
            }
            .dismissesKeyboard()
            .onScrollPhaseChange { _, phase in
                userScrolling = phase != .idle
            }
            .onScrollGeometryChange(for: Bool.self) { geometry in
                //: 留 160pt 的余量:新来一段字、长一行过程不算“离开了底部”;
                //: 只有用户真的往上翻出这个范围,才停止自动跟随。
                let distance = geometry.contentSize.height - geometry.contentOffset.y - geometry.containerSize.height
                return distance < 160
            } action: { _, atBottom in
                followsBottom = atBottom
            }
            .overlay(alignment: .bottomTrailing) {
                if !followsBottom {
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
                if followsBottom, !userScrolling { scrollToEnd(proxy) }
            }
            .onChange(of: chat.live) { _, _ in
                if followsBottom, !userScrolling { scrollToEnd(proxy, animated: false) }
            }
            .onChange(of: confirmations.cards.count) { _, _ in
                if followsBottom, !userScrolling { scrollToEnd(proxy, animated: true) }
            }
            .onChange(of: scrollToLatestRequest) { _, _ in
                followsBottom = true
                scrollToEnd(proxy, animated: true)
            }
        }
        .safeAreaInset(edge: .bottom) { composer }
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
        //: 进了一条对话就是在说话:底下是输入框,不该再有分区栏抢位置、引人跳走。返回键回列表。
        .toolbarVisibility(.hidden, for: .tabBar)
        .toolbar {
            //: 多行输入框回车是换行;键盘上的「完成」是收起键盘的显式出口。
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button(String(localized: "完成", bundle: .module)) { typing = false }
            }
        }
        .task {
            guard let client = session.client else { return }
            await chat.open(client: client, sessionID: sessionID)
            if let connection = session.connection {
                await chat.resume(connection: connection, sessionID: sessionID)
            }
            followsBottom = true
            await Task.yield()
            scrollToLatestRequest += 1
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
            HStack(alignment: .bottom, spacing: Spacing.block) {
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
                TextField(String(localized: "说点什么…", bundle: .module), text: $draft, axis: .vertical)
                    .lineLimit(1...5)
                    .focused($typing)
                    .padding(.vertical, 6)
                dictationButton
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

/// 对话里过程 / 步骤的展开状态。放在 `LazyVStack` 外面,行被回收也不会把用户刚点开的又收回去。
@MainActor
@Observable
final class ChatExpansion {
    private var processes: [String: Bool] = [:]

    /// 默认收着:`nil` 就是没点过,按折叠画;点过之后跨 `LazyVStack` 回收也保持。
    func process(_ key: String) -> Bool {
        processes[key] ?? false
    }

    func setProcess(_ key: String, _ value: Bool) {
        processes[key] = value
    }
}

/// 一条对话消息:助手的过程在上、正文气泡在下;用户消息只有气泡。
///
/// 过程不套进气泡的底色里 —— 它是「这一步做了什么」,不是回答本身(电脑端同一种排法)。
struct ChatTurnView: View {
    let message: ChatMessage
    let expansion: ChatExpansion

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            if message.role == .assistant, !message.steps.isEmpty {
                ProcessTimelineView(
                    key: message.id,
                    steps: message.steps,
                    live: false,
                    duration: message.durationSeconds,
                    expansion: expansion
                )
            }
            Bubble(message: message)
        }
    }
}

/// 正在流出来的这一轮:过程和结果都按同一个顺序摆,结果还没出字时先画跳动的点。
struct LiveTurnView: View {
    let live: LiveReply
    let expansion: ChatExpansion

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            if !live.steps.isEmpty {
                ProcessTimelineView(
                    key: "live",
                    steps: live.steps,
                    live: true,
                    duration: nil,
                    expansion: expansion
                )
            }
            if live.text.isEmpty {
                TypingBubble()
            } else {
                Bubble(text: live.text, mine: false)
            }
        }
    }
}

struct Bubble: View {
    let text: String
    let error: String?
    let mine: Bool

    init(message: ChatMessage) {
        text = message.content
        error = message.error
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

    @State private var selectedStep: TurnStep?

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
                    selectedStep = step
                } else {
                    withAnimation(.snappy) { expansion.setProcess(key, !expanded) }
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
                                selectedStep = step
                            } label: {
                                ProcessStepRow(step: step)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
        }
        .sheet(item: $selectedStep) { step in
            ProcessStepSheet(step: step)
                .presentationDetents([.medium, .large])
                .presentationDragIndicator(.visible)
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

/// 打开一条对话、消息还没到时的几条骨架气泡(左右交替,和真气泡同一个形状)。
struct BubbleSkeleton: View {
    let mine: Bool

    var body: some View {
        HStack {
            if mine { Spacer(minLength: 96) }
            SkeletonBlock(cornerRadius: 18).frame(height: mine ? 40 : 64)
            if !mine { Spacer(minLength: 96) }
        }
        .accessibilityHidden(true)
    }
}
