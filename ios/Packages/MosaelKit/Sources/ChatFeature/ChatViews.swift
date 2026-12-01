import MosaelCore
import MosaelUI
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
                        Text("\(item.place) · \(item.updatedAt.formatted(.relative(presentation: .named)))")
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
        .safeAreaInset(edge: .bottom) {
            HStack(alignment: .bottom, spacing: Spacing.block) {
                TextField(String(localized: "说点什么…", bundle: .module), text: $draft, axis: .vertical)
                    .lineLimit(1...5)
                    .focused($typing)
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
            .padding(Spacing.section)
            .glassEffect(.regular, in: .rect(cornerRadius: 24))
            .padding(.horizontal, Spacing.section)
            .padding(.bottom, Spacing.block)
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

    private var canSend: Bool { !chat.replying && !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    private func send() {
        guard let client = session.client else { return }
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        draft = ""
        Task { await chat.send(client: client, sessionID: sessionID, text: text) }
    }
}

struct Bubble: View {
    let message: ChatMessage

    var body: some View {
        let mine = message.role == .user
        HStack {
            if mine { Spacer(minLength: 48) }
            VStack(alignment: .leading, spacing: Spacing.inline) {
                Text(LocalizedStringKey(message.content))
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
