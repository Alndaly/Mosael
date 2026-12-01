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
/// App 在后台时更新要靠推送(ADR 0114 §2 第 3 步),这一步之前每次更新都带 `staleDate`,过期了系统会标出来,不假装还在实时。
@MainActor
public final class LiveActivityPublisher {
    public init() {}

    /// 结束的那一下在锁屏上留多久:比网页端岛上的 4 秒长 —— 手机上多半是锁屏时瞥一眼。
    nonisolated static let dismissAfter: TimeInterval = 30
    /// 后台拿不到更新:多久没更新就算过期。
    nonisolated static let staleAfter: TimeInterval = 60

    public func sync(active: [LiveActivityContent], settled: [LiveActivityContent]) {
        #if canImport(ActivityKit) && os(iOS)
        guard ActivityAuthorizationInfo().areActivitiesEnabled else { return }
        //: `Activity` 不是 Sendable:查、开、改、收在同一个非隔离的任务里做完,活动对象不跨隔离域;交进去的只有内容(Sendable)。
        Task.detached { await Self.apply(active: active, settled: settled) }
        #endif
    }

    #if canImport(ActivityKit) && os(iOS)
    nonisolated private static func apply(active: [LiveActivityContent], settled: [LiveActivityContent]) async {
        let running = Dictionary(
            Activity<MosaelActivityAttributes>.activities.map { ($0.attributes.id, $0) },
            uniquingKeysWith: { first, _ in first }
        )
        let stale = Date.now.addingTimeInterval(staleAfter)
        for content in active {
            let state = ActivityContent(state: content, staleDate: stale)
            if let activity = running[content.id] {
                await activity.update(state)
            } else {
                _ = try? Activity.request(attributes: MosaelActivityAttributes(id: content.id), content: state)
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
    #endif
}
