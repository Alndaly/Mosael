import Foundation

/// 拆开之后的通知详情(ADR 0121 §2):是哪件事、发生了什么、来自哪台电脑哪个工作区、点开去哪儿。由电脑上的
/// `remote_access/notices.py` 写。
public struct NotificationDetail: Decodable, Sendable, Equatable {
    public struct Text: Decodable, Sendable, Equatable {
        public let title: String
        public let subtitle: String
        public let body: String
    }

    public let v: Int
    /// 用户写的内容两种语言一样,模板句子各写一份:`zh` / `en`。
    public let text: [String: Text]
    /// 通知中心里按它分组:一段对话一组(`chat:<id>`),一个工作区的任务一组。
    public let thread: String
    public let link: NotificationLink?
    /// 能在通知上直接定的确认卡是哪一张(只有确认卡、而且卡上没有要人拨的开关时才有)。
    public let decide: NotificationDecision?

    /// 按手机的语言挑一份:中文挑 `zh`,其余 `en`(电脑只写这两种)。
    public func text(for languages: [String]) -> Text? {
        let wanted = languages.first?.lowercased().hasPrefix("zh") == true ? "zh" : "en"
        return text[wanted] ?? text["en"] ?? text.values.first
    }
}

/// 点开通知去哪儿。经通知的 `userInfo` 从扩展交给 App(只放字符串,`userInfo` 要能进 plist)。
public enum NotificationLink: Sendable, Hashable {
    /// 一段对话。
    case conversation(workspace: String, id: String)
    /// 创作页上的一件作品(按做它的那个任务找)。
    case work(workspace: String, job: String)

    public var workspace: String {
        switch self {
        case let .conversation(workspace, _), let .work(workspace, _): workspace
        }
    }

    static let userInfoKey = "mosael.link"

    /// 放进 `userInfo` 的样子。
    public var userInfo: [String: String] {
        switch self {
        case let .conversation(workspace, id): ["to": "conversation", "workspace": workspace, "id": id]
        case let .work(workspace, job): ["to": "work", "workspace": workspace, "job": job]
        }
    }

    /// App 收到「点了通知」时从 `userInfo` 读回来;没有(拆不开的、旧通知)是 nil。
    public init?(userInfo: [AnyHashable: Any]) {
        guard let fields = userInfo[Self.userInfoKey] as? [String: String] else { return nil }
        self.init(fields: fields)
    }

    init?(fields: [String: String]) {
        guard let workspace = fields["workspace"], !workspace.isEmpty else { return nil }
        switch fields["to"] {
        case "conversation":
            guard let id = fields["id"], !id.isEmpty else { return nil }
            self = .conversation(workspace: workspace, id: id)
        case "work":
            guard let job = fields["job"], !job.isEmpty else { return nil }
            self = .work(workspace: workspace, job: job)
        default:
            return nil
        }
    }
}

extension NotificationLink: Decodable {
    public init(from decoder: any Decoder) throws {
        let fields = try decoder.singleValueContainer().decode([String: String].self)
        guard let link = NotificationLink(fields: fields) else {
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "unknown link"))
        }
        self = link
    }
}

/// 能在通知上直接批准 / 拒绝的那张确认卡(ADR 0121 拍板 4)。和 `NotificationLink` 一样经 `userInfo` 从扩展交给 App。
public struct NotificationDecision: Decodable, Sendable, Hashable {
    public let workspace: String
    public let card: String

    public init(workspace: String, card: String) {
        self.workspace = workspace
        self.card = card
    }

    static let userInfoKey = "mosael.decide"

    public var userInfo: [String: String] { ["workspace": workspace, "card": card] }

    /// App 收到「按了按钮」时从 `userInfo` 读回来;没有就是 nil。
    public init?(userInfo: [AnyHashable: Any]) {
        guard let fields = userInfo[Self.userInfoKey] as? [String: String],
              let workspace = fields["workspace"], !workspace.isEmpty,
              let card = fields["card"], !card.isEmpty else { return nil }
        self.init(workspace: workspace, card: card)
    }
}
