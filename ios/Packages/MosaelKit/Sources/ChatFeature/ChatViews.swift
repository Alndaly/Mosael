import MosaelCore
import MosaelUI
import PhotosUI
import SwiftUI

/// 对话(ADR 0114 §6 第 3 步):会话列表 → 一条会话。和 AI Studio「对话」同一份数据;
/// 智能体在做的事(生成、导出)照常进任务中心、上灵动岛,这里只说话。
public struct ChatListView: View {
    @Environment(SessionStore.self) private var session
    @State private var chat = ChatStore()
    @State private var path: [String] = []

    public init() {}

    public var body: some View {
        NavigationStack(path: $path) {
            List(chat.sessions) { item in
                NavigationLink(value: item.id) {
                    VStack(alignment: .leading, spacing: Spacing.inline / 2) {
                        HStack {
                            Text(item.title).font(.body.weight(.medium)).lineLimit(1)
                            if item.running {
                                ProgressView().controlSize(.mini)
                            }
                        }
                        Text([item.place, item.updatedAt.formatted(.relative(presentation: .named))]
                            .filter { !$0.isEmpty }.joined(separator: " · "))
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .overlay {
                if chat.sessions.isEmpty {
                    ContentUnavailableView {
                        Label(String(localized: "还没有对话", bundle: .module), systemImage: "bubble.left.and.bubble.right")
                    } description: {
                        Text("让智能体替你找素材、写脚本、出图出片;它做的事会出现在任务里。", bundle: .module)
                    }
                }
            }
            .navigationTitle(Text("对话", bundle: .module))
            .navigationDestination(for: String.self) { id in
                ConversationView(sessionID: id, chat: chat)
            }
            .toolbar {
                Button {
                    newChat()
                } label: {
                    Image(systemName: "square.and.pencil")
                }
                .accessibilityLabel(Text("新对话", bundle: .module))
            }
            .refreshable { await refresh() }
        }
        .tint(.mosaelAccent)
        .task(id: session.workspace?.id) { await refresh() }
    }

    private func refresh() async {
        guard let client = session.client, let workspace = session.workspace else { return }
        await chat.refreshSessions(client: client, workspaceID: workspace.id)
    }

    private func newChat() {
        guard let client = session.client, let workspace = session.workspace else { return }
        Task {
            if let id = try? await chat.newSession(client: client, workspaceID: workspace.id) {
                path.append(id)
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
    @State private var attachFailure: String?

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: Spacing.block) {
                    ForEach(chat.messages) { Bubble(message: $0).id($0.id) }
                    if chat.replying {
                        HStack {
                            ProgressView()
                            Text("正在想…", bundle: .module).font(.footnote).foregroundStyle(.secondary)
                            Spacer()
                        }
                        .id("replying")
                    }
                }
                .padding(Spacing.section)
            }
            .dismissesKeyboard($typing)
            .onChange(of: chat.messages.count) { _, _ in
                withAnimation { proxy.scrollTo(chat.replying ? "replying" : chat.messages.last?.id, anchor: .bottom) }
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
        .task {
            guard let client = session.client else { return }
            await chat.open(client: client, sessionID: sessionID)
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
            if let attachFailure {
                Text(attachFailure).font(.footnote).foregroundStyle(.red)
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

    private var canSend: Bool {
        !chat.replying && uploading == 0
            && (!draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !attachments.isEmpty)
    }

    private func send() {
        guard let client = session.client else { return }
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        let sending = attachments
        draft = ""
        attachments = []
        Task { await chat.send(client: client, sessionID: sessionID, text: text, attachments: sending) }
    }

    /// 挑好的文件逐个传进素材库;传好一个就排进附件一排。
    private func attach(_ items: [AssetUpload.Item]) {
        guard !items.isEmpty, let client = session.client, let workspace = session.workspace else { return }
        attachFailure = nil
        uploading += items.count
        Task {
            for item in items {
                defer { uploading -= 1 }
                do {
                    let asset = try await AssetUpload.upload(client: client, workspaceID: workspace.id, item: item)
                    attachments.append(ChatAttachment(asset: asset))
                } catch {
                    attachFailure = error.localizedDescription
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

struct Bubble: View {
    let message: ChatMessage

    var body: some View {
        let mine = message.role == .user
        HStack {
            if mine { Spacer(minLength: 48) }
            VStack(alignment: .leading, spacing: Spacing.inline) {
                let parts = ChatAttachment.split(message.content)
                if !parts.attachments.isEmpty {
                    HStack(spacing: Spacing.inline) {
                        ForEach(parts.attachments) { AttachmentTile(attachment: $0, size: 88) }
                    }
                }
                //: 失败的那一轮,正文往往就是那句报错:同一句话只说一遍(红字)。
                if !parts.text.isEmpty, parts.text != message.error {
                    Text(LocalizedStringKey(parts.text))
                }
                if let error = message.error {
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
