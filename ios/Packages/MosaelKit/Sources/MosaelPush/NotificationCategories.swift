import Foundation
import UserNotifications

/// 通知的类别(ADR 0121 §2):Cloud 按事件种类写进 `aps.category`,类别名不含内容。
///
/// 注册它们一是为了「隐藏预览」时的占位文案:锁着屏、预览设成「解锁时」(iOS 默认)时,系统显示「Mosael · 一条新回复」
/// 而不是笼统的「通知」;二是确认卡上的「批准 / 拒绝」按钮(拍板 4)挂在 `decision` 上 ——
/// 这一类 Cloud 不写,是通知扩展拆开详情、看到 `decide` 之后换上的(见 `NotificationRewriter`)。
public enum NotificationCategory: String, CaseIterable, Sendable {
    case reply = "mosael.reply"
    case job = "mosael.job"
    case confirmation = "mosael.confirmation"
    /// 能在通知上直接定的确认卡:带「批准 / 拒绝」两个按钮。
    case decision = "mosael.confirmation.decide"

    /// 是不是一张确认卡(两类都是):App 在前台时照常弹横幅。
    public var isConfirmation: Bool { self == .confirmation || self == .decision }

    /// 预览被隐藏时显示的那句话。
    public var hiddenPreviewPlaceholder: String {
        switch self {
        case .reply: String(localized: "一条新回复", bundle: .module)
        case .job: String(localized: "一个任务有了结果", bundle: .module)
        case .confirmation, .decision: String(localized: "一张确认卡等你批", bundle: .module)
        }
    }

    /// 通知上的按钮。两个都要先解锁(`authenticationRequired`):锁屏上谁都按得到;
    /// 都打开 App(`foreground`)—— 由 App 用它自己的连接去批，结果当场告诉人，不在后台悄悄发一个可能失败的请求。
    var actions: [UNNotificationAction] {
        guard self == .decision else { return [] }
        return NotificationVerdict.allCases.map { verdict in
            UNNotificationAction(identifier: verdict.actionIdentifier, title: verdict.title,
                                 options: verdict == .reject ? [.authenticationRequired, .foreground, .destructive]
                                     : [.authenticationRequired, .foreground])
        }
    }

    /// App 启动时注册一遍(注册是覆盖式的,重复调用无妨)。
    public static func register(on center: UNUserNotificationCenter = .current()) {
        center.setNotificationCategories(Set(allCases.map { category in
            UNNotificationCategory(identifier: category.rawValue, actions: category.actions, intentIdentifiers: [],
                                   hiddenPreviewsBodyPlaceholder: category.hiddenPreviewPlaceholder, options: [])
        }))
    }
}

/// 在通知上对一张确认卡按了哪个按钮。
public enum NotificationVerdict: String, CaseIterable, Sendable {
    case approve
    case reject

    public var actionIdentifier: String { "mosael.confirmation.\(rawValue)" }

    /// 系统交来的按钮 id → 哪一个;不是这两个按钮(点了通知本身、划掉)回 nil。
    public init?(actionIdentifier: String) {
        guard let verdict = Self.allCases.first(where: { $0.actionIdentifier == actionIdentifier }) else { return nil }
        self = verdict
    }

    var title: String {
        switch self {
        case .approve: String(localized: "批准", bundle: .module)
        case .reject: String(localized: "拒绝", bundle: .module)
        }
    }
}
