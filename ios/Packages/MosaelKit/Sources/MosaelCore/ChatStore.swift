import Foundation
import MosaelAPI
import Observation

/// 一条对话(后端 `AgentSessionOut` 里要的那几格)。
public struct ChatSession: Identifiable, Hashable, Sendable {
    public let id: String
    public let title: String
    /// 它住在哪儿(AI Studio、某个项目、某块画板……,ADR 0044):列表上第二行。
    public let place: String
    public let running: Bool
    public let updatedAt: Date
}

/// 对话里的一句。
public struct ChatMessage: Identifiable, Hashable, Sendable {
    public enum Role: String, Sendable {
        case user, assistant, tool, system
    }

    public let id: String
    public let role: Role
    public let content: String
    public let error: String?
    public let createdAt: Date
}

/// 对话(ADR 0114 §6 第 3 步):会话列表、一条会话的消息、发一句。和 AI Studio「对话」同一份数据(`/api/agent/*`)。
///
/// 这一步先按「发出去 → 会话在跑就隔一会儿再取一次消息 → 跑完停」跟上回复;逐字流(SSE,`/stream`)是下一步,
/// 帧的形状已经在生成的类型里(`AgentStreamEvent`)。
@MainActor
@Observable
public final class ChatStore {
    public private(set) var sessions: [ChatSession] = []
    public private(set) var messages: [ChatMessage] = []
    public private(set) var replying = false
    public private(set) var failure: String?

    public init() {}

    public func refreshSessions(client: Client, workspaceID: String) async {
        do {
            let rows = try await client.listAgentSessionsApiAgentSessionsGet(query: .init(workspaceId: workspaceID)).ok.body.json
            sessions = rows.map {
                ChatSession(id: $0.id, title: $0.title.isEmpty ? $0.homeName : $0.title, place: $0.homeName,
                            running: $0.status == "running", updatedAt: $0.updatedAt)
            }
            failure = nil
        } catch {
            failure = error.localizedDescription
        }
    }

    /// 新开一条 AI Studio 里的对话。
    public func newSession(client: Client, workspaceID: String) async throws -> String {
        let body = Components.Schemas.AgentSessionCreate(workspaceId: workspaceID, home: .init(kind: .studio))
        let session = try await client.createAgentSessionApiAgentSessionsPost(body: .json(body)).ok.body.json
        await refreshSessions(client: client, workspaceID: workspaceID)
        return session.id
    }

    public func open(client: Client, sessionID: String) async {
        do {
            let rows = try await client.listAgentMessagesApiAgentSessionsSessionIdMessagesGet(path: .init(sessionId: sessionID)).ok.body.json
            messages = rows.compactMap { row in
                guard let role = ChatMessage.Role(rawValue: row.role), role == .user || role == .assistant else { return nil }
                return ChatMessage(id: row.id, role: role, content: row.content, error: row.error, createdAt: row.createdAt)
            }
            failure = nil
        } catch {
            failure = error.localizedDescription
        }
    }

    /// 发一句(可带附件,见 `ChatAttachment`),跟到这一轮跑完。
    public func send(client: Client, sessionID: String, text: String, attachments: [ChatAttachment] = []) async {
        let content = (text + attachments.map(\.token).joined()).trimmingCharacters(in: .whitespacesAndNewlines)
        do {
            _ = try await client.postAgentMessageApiAgentSessionsSessionIdMessagesPost(
                path: .init(sessionId: sessionID), body: .json(.init(content: content))
            ).ok
            replying = true
            defer { replying = false }
            await open(client: client, sessionID: sessionID)
            while !Task.isCancelled {
                try await Task.sleep(for: .seconds(1.5))
                let session = try await client.getAgentSessionApiAgentSessionsSessionIdGet(path: .init(sessionId: sessionID)).ok.body.json
                await open(client: client, sessionID: sessionID)
                if session.status != "running" { break }
            }
        } catch {
            failure = error.localizedDescription
        }
    }
}
