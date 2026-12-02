import Foundation

/// 对话里的一个附件:先传进素材库,再以一个标记写进这条消息的正文 —— 和网页端同一份约定
/// (`frontend/src/features/agent/userMessage.tsx` 的 `attachmentToken` / `parseUserContent`)。
/// 智能体读到的就是这个标记,要动手时按 `asset_id` 取素材;界面把标记拆回缩略图。
public struct ChatAttachment: Hashable, Sendable, Identifiable {
    public let assetID: String
    public let name: String
    /// 素材种类(image / video / audio / document …),照后端原样。
    public let kind: String

    public var id: String { assetID }

    public init(assetID: String, name: String, kind: String) {
        self.assetID = assetID
        self.name = name
        self.kind = kind
    }

    public init(asset: AssetSummary) {
        self.init(assetID: asset.id, name: asset.name, kind: asset.kind?.rawValue ?? "document")
    }

    /// 写进正文的标记。
    public var token: String { "\n[附件 asset_id=\(assetID) 名称=\(name) 类型=\(kind)]" }

    /// 把一条消息的正文拆成「说的话」和「附件」。
    public static func split(_ content: String) -> (text: String, attachments: [ChatAttachment]) {
        var attachments: [ChatAttachment] = []
        let text = content.replacing(pattern) { match in
            attachments.append(ChatAttachment(assetID: String(match.1), name: String(match.2), kind: String(match.3)))
            return ""
        }
        return (text.trimmingCharacters(in: .whitespacesAndNewlines), attachments)
    }

    nonisolated(unsafe) private static let pattern = /\n?\[附件 asset_id=(\S+) 名称=(.*?) 类型=([a-z]+)\]/
}
