import MosaelPush
import UserNotifications

/// 通知扩展(ADR 0121 §1):推送带着 `mutable-content` 和给这部手机的密文时,系统先把它交到这里。
///
/// 只做一件事:拆开密文、换上标题 / subtitle / 正文 / 分组 / 点开去哪儿(`NotificationRewriter`)。
/// 拆不开或超时就交回原样 —— 系统显示 Cloud 送来的明文层,不会是空白。
final class NotificationService: UNNotificationServiceExtension {
    private var pending: (handler: (UNNotificationContent) -> Void, content: UNMutableNotificationContent)?

    override func didReceive(_ request: UNNotificationRequest,
                             withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void) {
        guard let content = request.content.mutableCopy() as? UNMutableNotificationContent else {
            return contentHandler(request.content)
        }
        pending = (contentHandler, content)
        NotificationRewriter().rewrite(content)
        finish()
    }

    /// 系统给的时间快用完了:手上是什么就交什么(改写是同步的,走到这里时多半还没开始,就是明文层)。
    override func serviceExtensionTimeWillExpire() {
        finish()
    }

    private func finish() {
        guard let pending else { return }
        self.pending = nil
        pending.handler(pending.content)
    }
}
