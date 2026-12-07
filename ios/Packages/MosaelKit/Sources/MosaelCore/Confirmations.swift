import Foundation
import MosaelAPI
import MosaelPush
import Observation

/// 一张等用户拍板的确认卡(智能体要跑一个会改数据 / 花钱 / 动本机的工具)。
public struct PendingConfirmation: Identifiable, Sendable, Equatable {
    public let id: String
    public let toolCallID: String?
    public let tool: String
    public let permission: String
    public let headline: String
    public let warning: String
    public let summary: String
    public let choices: [String: Bool]
    public let alwaysAsks: Bool

    public init(id: String, toolCallID: String?, tool: String, permission: String,
                headline: String, warning: String, summary: String,
                choices: [String: Bool], alwaysAsks: Bool) {
        self.id = id
        self.toolCallID = toolCallID
        self.tool = tool
        self.permission = permission
        self.headline = headline
        self.warning = warning
        self.summary = summary
        self.choices = choices
        self.alwaysAsks = alwaysAsks
    }
}

/// 当前对话的待确认卡。每张卡都拦着一轮智能体,所以按会话轮询,不和别的对话混在一起。
@MainActor
@Observable
public final class ConfirmationStore {
    public private(set) var cards: [PendingConfirmation] = []
    public private(set) var busyID: String?
    public private(set) var failure: String?

    public init() {}

    public func takeFailure() -> String? {
        defer { failure = nil }
        return failure
    }

    public func refresh(connection: Connection, workspaceID: String, sessionID: String) async {
        do {
            let rows = try await connection.client.listConfirmationsApiConfirmationsGet(
                query: .init(
                    workspaceId: workspaceID,
                    status: "pending",
                    limit: 30,
                    sessionId: sessionID,
                    decidable: true
                )
            ).ok.body.json
            cards = rows.map { row in
                PendingConfirmation(
                    id: row.id,
                    toolCallID: row.toolCallId,
                    tool: row.tool,
                    permission: row.permission,
                    headline: row.headline ?? row.summary,
                    warning: row.warning ?? "",
                    summary: row.summary,
                    choices: row.choices?.additionalProperties ?? [:],
                    alwaysAsks: row.alwaysAsks ?? false
                )
            }
            failure = nil
        } catch {
            //: 这是每两秒一次的轮询,不是用户动作。网络抖一下就把上一份卡清掉、再弹一条红字,
            //: 会让整段对话每隔两秒闪一次;保留上一份,下一次成功自然对齐。
        }
    }

    public func approve(connection: Connection, card: PendingConfirmation, choices: [String: Bool],
                        workspaceID: String, sessionID: String) async {
        busyID = card.id
        defer { busyID = nil }
        do {
            _ = try await connection.client.approveApiConfirmationsConfirmationIdApprovePost(
                path: .init(confirmationId: card.id),
                body: .json(.init(choices: .init(additionalProperties: choices)))
            ).ok
            await refresh(connection: connection, workspaceID: workspaceID, sessionID: sessionID)
        } catch {
            failure = error.userMessage
        }
    }

    public func reject(connection: Connection, card: PendingConfirmation,
                       workspaceID: String, sessionID: String) async {
        busyID = card.id
        defer { busyID = nil }
        do {
            _ = try await connection.client.rejectApiConfirmationsConfirmationIdRejectPost(
                path: .init(confirmationId: card.id)
            ).ok
            await refresh(connection: connection, workspaceID: workspaceID, sessionID: sessionID)
        } catch {
            failure = error.userMessage
        }
    }
}

/// 在通知上按下的「批准 / 拒绝」交给电脑(ADR 0121 拍板 4)。和对话页里按卡上的按钮走同一对接口;
/// 能在通知上定的卡都没有开关(电脑只给这种卡挂按钮),所以批准时不带 `choices`。
public enum NotificationDecisions {
    public static func apply(_ decision: NotificationRouter.Decision, connection: Connection) async throws {
        switch decision.verdict {
        case .approve:
            _ = try await connection.client.approveApiConfirmationsConfirmationIdApprovePost(
                path: .init(confirmationId: decision.card.card),
                body: .json(.init(choices: .init(additionalProperties: [:])))
            ).ok
        case .reject:
            _ = try await connection.client.rejectApiConfirmationsConfirmationIdRejectPost(
                path: .init(confirmationId: decision.card.card)
            ).ok
        }
    }
}
