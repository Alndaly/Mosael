import Foundation
import MosaelActivities
#if canImport(ActivityKit) && os(iOS)
import ActivityKit
#endif

/// 把在跑的任务发布成实时活动(锁屏 / 灵动岛,ADR 0114 §5)。**只有任务列表知道哪个刚结束**,所以由它来发:
///
/// - 在跑的每一件:没开就开,开着就更新;
/// - 刚结束的那一件:在原地换成对勾 / 叹号,`dismissAfter` 后消失;
/// - 不在列表里了(被清掉、在别处结束而没被我们看见):直接收掉。
///
/// App 在后台时的更新靠推送(ADR 0115 §7):每件活动开的时候要一枚更新令牌,经 `onPushToken` 交出去(App 交给 Cloud),
/// 电脑上的任务进度由 Cloud 推过来。每次本地更新仍带 `staleDate`:推送没来(没经 Cloud 连、没给通知权限)时系统会标出过期,不假装还在实时。
@MainActor
public final class LiveActivityPublisher {
    /// 一件活动拿到(或换了)更新令牌:任务 id、令牌、活动此刻的内容(标题和图标随令牌交给 Cloud,远程更新要整份带上)。
    public typealias PushTokenHandler = @MainActor @Sendable (_ jobID: String, _ token: Data, _ content: LiveActivityContent) -> Void

    private let onPushToken: PushTokenHandler?

    public init(onPushToken: PushTokenHandler? = nil) {
        self.onPushToken = onPushToken
    }

    /// 结束的那一下在锁屏上留多久:比网页端岛上的 4 秒长 —— 手机上多半是锁屏时瞥一眼。
    nonisolated static let dismissAfter: TimeInterval = 30
    /// 后台拿不到更新:多久没更新就算过期。
    nonisolated static let staleAfter: TimeInterval = 60

    public func sync(active: [LiveActivityContent], settled: [LiveActivityContent]) {
        #if canImport(ActivityKit) && os(iOS)
        guard ActivityAuthorizationInfo().areActivitiesEnabled else { return }
        //: `Activity` 不是 Sendable:查、开、改、收在同一个非隔离的任务里做完,活动对象不跨隔离域;交进去的只有内容(Sendable)。
        let onPushToken = onPushToken
        Task.detached { await Self.apply(active: active, settled: settled, onPushToken: onPushToken) }
        #endif
    }

    #if canImport(ActivityKit) && os(iOS)
    nonisolated private static func apply(active: [LiveActivityContent], settled: [LiveActivityContent],
                                          onPushToken: PushTokenHandler?) async {
        let running = Dictionary(
            Activity<MosaelActivityAttributes>.activities.map { ($0.attributes.id, $0) },
            uniquingKeysWith: { first, _ in first }
        )
        let stale = Date.now.addingTimeInterval(staleAfter)
        for content in active {
            let state = ActivityContent(state: content, staleDate: stale)
            if let activity = running[content.id] {
                await activity.update(state)
            } else if let activity = request(content, state) {
                watchPushToken(activity, content: content, onPushToken: onPushToken)
            }
        }
        for content in settled {
            await running[content.id]?.end(
                ActivityContent(state: content, staleDate: nil),
                dismissalPolicy: .after(.now.addingTimeInterval(dismissAfter))
            )
        }
        let keep = Set(active.map(\.id)).union(settled.map(\.id))
        for (id, activity) in running where !keep.contains(id) && activity.activityState == .active {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
    }

    /// 开一件活动,要一枚推送更新令牌;要不到(没有推送权限的构建)就开一件只在前台更新的。
    nonisolated private static func request(_ content: LiveActivityContent,
                                            _ state: ActivityContent<LiveActivityContent>) -> Activity<MosaelActivityAttributes>? {
        let attributes = MosaelActivityAttributes(id: content.id)
        if let activity = try? Activity.request(attributes: attributes, content: state, pushType: .token) {
            return activity
        }
        return try? Activity.request(attributes: attributes, content: state)
    }

    /// 令牌是异步给的、还可能换:每来一枚就交出去,活动结束时这条流自己停下。
    nonisolated private static func watchPushToken(_ activity: Activity<MosaelActivityAttributes>, content: LiveActivityContent,
                                                   onPushToken: PushTokenHandler?) {
        guard let onPushToken, content.id.hasPrefix("job:") else { return }
        let jobID = String(content.id.dropFirst("job:".count))
        //: 活动对象不是 Sendable,不跨任务传:只传它的 id,在新任务里重新找到它。
        let activityID = activity.id
        Task.detached {
            guard let found = Activity<MosaelActivityAttributes>.activities.first(where: { $0.id == activityID }) else { return }
            for await token in found.pushTokenUpdates {
                await onPushToken(jobID, token, content)
            }
        }
    }
    #endif
}
