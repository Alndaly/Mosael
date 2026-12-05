import Foundation
import UserNotifications

/// 三类通知(ADR 0121 §2):Cloud 按事件种类写进 `aps.category`,类别名不含内容。
///
/// 注册它们是为了「隐藏预览」时的占位文案:锁着屏、预览设成「解锁时」(iOS 默认)时,系统显示「Mosael · 一条新回复」
/// 而不是笼统的「通知」。以后确认卡上的「批准 / 拒绝」按钮也挂在这里。
public enum NotificationCategory: String, CaseIterable, Sendable {
    case reply = "mosael.reply"
    case job = "mosael.job"
    case confirmation = "mosael.confirmation"

    /// 预览被隐藏时显示的那句话。
    public var hiddenPreviewPlaceholder: String {
        switch self {
        case .reply: String(localized: "一条新回复", bundle: .module)
        case .job: String(localized: "一个任务有了结果", bundle: .module)
        case .confirmation: String(localized: "一张确认卡等你批", bundle: .module)
        }
    }

    /// App 启动时注册一遍(注册是覆盖式的,重复调用无妨)。
    public static func register(on center: UNUserNotificationCenter = .current()) {
        center.setNotificationCategories(Set(allCases.map { category in
            UNNotificationCategory(identifier: category.rawValue, actions: [], intentIdentifiers: [],
                                   hiddenPreviewsBodyPlaceholder: category.hiddenPreviewPlaceholder, options: [])
        }))
    }
}
