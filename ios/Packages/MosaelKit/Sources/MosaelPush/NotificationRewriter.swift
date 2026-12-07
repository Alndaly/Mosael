import Foundation
import UserNotifications

/// 通知扩展里那一步(ADR 0121 §1):载荷带着给这部手机的密文就拆开,把标题、subtitle、正文、分组、点开去哪儿换上;
/// 能直接定的确认卡再换成带按钮的类别(拍板 4)。
///
/// 拆不开(没钥匙、换了电脑、被改过、版本不认识)就**原样不动** —— 系统显示 Cloud 送来的明文层(任务种类 + 状态),
/// 不会是空白或半截。
public struct NotificationRewriter: Sendable {
    /// 载荷里放密文的那个键(Cloud `remote/push.py` 写)。
    public static let sealedKey = "sealed"
    static let supportedVersion = 1

    private let keys: any SealKeyStore
    private let languages: @Sendable () -> [String]

    public init(keys: any SealKeyStore = KeychainSealKeyStore(),
                languages: @escaping @Sendable () -> [String] = { Locale.preferredLanguages }) {
        self.keys = keys
        self.languages = languages
    }

    /// 改写成功回 true(调用方据此决定要不要记日志);失败时 `content` 一点没动。
    @discardableResult
    public func rewrite(_ content: UNMutableNotificationContent) -> Bool {
        guard let sealed = content.userInfo[Self.sealedKey] as? String,
              let key = keys.load(),
              let plaintext = try? PushSeal.open(sealed, key: key),
              let detail = try? JSONDecoder().decode(NotificationDetail.self, from: plaintext),
              detail.v == Self.supportedVersion,
              let text = detail.text(for: languages())
        else { return false }
        content.title = text.title
        content.subtitle = text.subtitle
        content.body = text.body
        content.threadIdentifier = detail.thread
        var userInfo = content.userInfo
        userInfo[Self.sealedKey] = nil
        if let link = detail.link { userInfo[NotificationLink.userInfoKey] = link.userInfo }
        //: 能在通知上直接定的卡:换成带「批准 / 拒绝」按钮的那一类(Cloud 看不见卡,这一类只能在这里换)。
        if let decide = detail.decide {
            userInfo[NotificationDecision.userInfoKey] = decide.userInfo
            content.categoryIdentifier = NotificationCategory.decision.rawValue
        }
        content.userInfo = userInfo
        return true
    }
}
