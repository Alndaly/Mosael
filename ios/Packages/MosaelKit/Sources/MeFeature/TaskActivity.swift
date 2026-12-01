import MosaelActivities
import MosaelCore

/// 一条任务 → 岛上 / 列表里的那一件(ADR 0114 §5)。列表行首、锁屏、灵动岛都从这一处取,长得一样。
/// 被停下的画成「完成」那一档只是为了有个终态;任务行自己画中性的记号,实时活动从不发被停下的(见 JobTransitions)。
extension LiveActivityContent {
    @MainActor
    public init(job: JobSnapshot, feed: JobsFeed) {
        let label = feed.kind(job.kind).label
        let state: State = switch job.status {
        case .queued, .running: .ongoing
        case .succeeded: .done
        case .failed: .failed
        case .cancelled: .done
        }
        self.init(
            id: "job:\(job.id)",
            state: state,
            title: label,
            detail: job.message,
            progress: job.status.isActive && job.progress > 0 ? job.progress : nil,
            priority: state == .ongoing ? 0 : 1,
            symbol: TaskSymbols.symbol(for: job.kind)
        )
    }
}
