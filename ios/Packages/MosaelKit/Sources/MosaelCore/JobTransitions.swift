import Foundation

/// 一条顶层任务在列表里的样子(后端 `JobSummaryOut` 里我们要的那几格)。
public struct JobSnapshot: Identifiable, Hashable, Codable, Sendable {
    public enum Status: String, Codable, Sendable {
        case queued, running, succeeded, failed, cancelled

        public var isActive: Bool { self == .queued || self == .running }
    }

    public let id: String
    public let kind: String
    public let status: Status
    public let progress: Double
    public let message: String?
    public let updatedAt: Date

    public init(id: String, kind: String, status: Status, progress: Double, message: String?, updatedAt: Date) {
        self.id = id
        self.kind = kind
        self.status = status
        self.progress = progress
        self.message = message
        self.updatedAt = updatedAt
    }
}

/// 一种任务做完了说不说(后端任务目录的 `announce`):总说、只说失败、不说。
public enum Announce: String, Sendable {
    case always, failures, never
}

/// 「哪个任务刚结束」的判法,和网页端任务中心同一条(`components/jobs/TaskCenter.tsx`):
///
/// - 第一次看到的列表只记作基线,不说 —— 打开 App 不该把历史任务挨个说一遍;
/// - 这一轮是终态、上一轮在跑(或这一轮才第一次出现 —— 两次轮询之间建出来又做完的):说;
/// - 被停下的不说(停是人自己按的);按目录只说失败的,成功了不说;
/// - 一个任务最多说一次。
public struct JobTransitions: Sendable {
    private var previous: [String: JobSnapshot.Status]?
    private var announced: Set<String> = []

    public init() {}

    /// 这一轮新结束、该说的那几条。
    public mutating func settled(in jobs: [JobSnapshot], announce: (String) -> Announce) -> [JobSnapshot] {
        defer { previous = Dictionary(jobs.map { ($0.id, $0.status) }, uniquingKeysWith: { _, last in last }) }
        guard let previous else { return [] }
        var out: [JobSnapshot] = []
        for job in jobs where !job.status.isActive {
            if let before = previous[job.id], !before.isActive { continue }
            guard job.status != .cancelled, !announced.contains(job.id) else { continue }
            switch announce(job.kind) {
            case .never: continue
            case .failures where job.status != .failed: continue
            default: break
            }
            announced.insert(job.id)
            out.append(job)
        }
        return out
    }
}
