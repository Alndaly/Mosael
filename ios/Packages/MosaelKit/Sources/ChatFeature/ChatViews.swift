import MosaelCore
import MosaelUI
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
    @Environment(ToastCenter.self) private var toasts

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: Spacing.block) {
                    if chat.openedSession != sessionID {
                        ForEach(0..<4, id: \.self) { index in BubbleSkeleton(mine: index % 2 == 1) }
                    }
                    ForEach(chat.transcript) { Bubble(message: $0).id($0.id) }
                    //: 正在回复的这一段:还没出字是跳动的三个点,出字了就是一个边长边变长的气泡(逐字流)。
                    if let live = chat.live {
                        if !live.steps.isEmpty {
                            ProcessTimelineView(steps: live.steps, live: true)
                        }
                        Group {
                            if live.text.isEmpty {
                                TypingBubble()
                            } else {
                                Bubble(text: live.text, mine: false)
                            }
                        }
                        .id(Self.liveID)
                    }
                }
                .padding(Spacing.section)
            }
            .dismissesKeyboard($typing)
            .onChange(of: chat.transcript.count) { _, _ in scrollToEnd(proxy) }
            .onChange(of: chat.live) { _, _ in scrollToEnd(proxy, animated: false) }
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
        .task {
            guard let client = session.client else { return }
            await chat.open(client: client, sessionID: sessionID)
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

    /// 新的一句、或逐字流又长了一截:贴着最底下。逐字流每帧都来,不做动画(否则一直在抖)。
    private func scrollToEnd(_ proxy: ScrollViewProxy, animated: Bool = true) {
        let target: AnyHashable? = chat.live != nil ? AnyHashable(Self.liveID) : chat.transcript.last.map { AnyHashable($0.id) }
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

struct Bubble: View {
    let text: String
    let error: String?
    let mine: Bool
    let steps: [TurnStep]

    init(message: ChatMessage) {
        text = message.content
        error = message.error
        mine = message.role == .user
        steps = message.steps
    }

    /// 正在逐字长出来的那一段:还没落库,只有正文。
    init(text: String, mine: Bool) {
        self.text = text
        error = nil
        self.mine = mine
        steps = []
    }

    var body: some View {
        HStack {
            if mine { Spacer(minLength: 48) }
            VStack(alignment: .leading, spacing: Spacing.inline) {
                if !steps.isEmpty {
                    ProcessTimelineView(steps: steps, live: false)
                }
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
            .padding(.horizontal, Spacing.section)
            .padding(.vertical, Spacing.block)
            .foregroundStyle(mine ? .white : .primary)
            .background(mine ? AnyShapeStyle(Color.mosaelAccent) : AnyShapeStyle(.quaternary), in: .rect(cornerRadius: 18))
            .textSelection(.enabled)
            if !mine { Spacer(minLength: 48) }
        }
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

/// 一轮回复的过程:思考、工具调用、工具结果。实时时展开并带背景;落库后默认折叠,点开回看。
struct ProcessTimelineView: View {
    let steps: [TurnStep]
    let live: Bool
    @State private var expanded: Bool

    init(steps: [TurnStep], live: Bool) {
        self.steps = steps
        self.live = live
        _expanded = State(initialValue: live)
    }

    private var working: Bool { steps.contains(where: \.running) }

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.inline) {
            Button {
                withAnimation(.snappy) { expanded.toggle() }
            } label: {
                HStack(spacing: Spacing.inline) {
                    if live, working {
                        ProgressView().controlSize(.mini)
                    } else {
                        Image(systemName: live ? "ellipsis.circle" : "list.bullet.rectangle")
                            .font(.caption)
                    }
                    Text(live ? "处理中" : String(localized: "过程 · \(steps.count) 步", bundle: .module))
                        .font(.caption.weight(.medium))
                    Spacer(minLength: 0)
                    Image(systemName: "chevron.down")
                        .font(.caption2)
                        .rotationEffect(.degrees(expanded ? 180 : 0))
                }
                .foregroundStyle(.secondary)
                .contentShape(.rect)
            }
            .buttonStyle(.plain)

            if expanded {
                VStack(alignment: .leading, spacing: Spacing.inline) {
                    ForEach(steps) { step in
                        HStack(alignment: .top, spacing: Spacing.inline) {
                            Image(systemName: step.kind == .thinking ? "brain" : "wrench.and.screwdriver")
                                .font(.caption)
                                .foregroundStyle(step.running ? AnyShapeStyle(Color.mosaelAccent) : AnyShapeStyle(.secondary))
                                .frame(width: 14)
                            VStack(alignment: .leading, spacing: 2) {
                                HStack(spacing: 4) {
                                    Text(step.title).font(.caption.weight(.medium)).lineLimit(1)
                                    if let duration = step.duration {
                                        Text("· \(duration.formatted(.number.precision(.fractionLength(1))))s")
                                            .font(.caption2.monospacedDigit())
                                            .foregroundStyle(.tertiary)
                                    }
                                }
                                Text(step.detail)
                                    .font(.caption2)
                                    .foregroundStyle(step.detail == "失败" ? AnyShapeStyle(.red) : AnyShapeStyle(.secondary))
                                    .lineLimit(step.kind == .thinking ? 3 : 1)
                            }
                            Spacer(minLength: 0)
                        }
                    }
                }
            }
        }
        .padding(live ? Spacing.inline : 0)
        .background {
            if live {
                RoundedRectangle(cornerRadius: 12).fill(.quaternary)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text(live ? "处理中" : String(localized: "过程 · \(steps.count) 步", bundle: .module)))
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
