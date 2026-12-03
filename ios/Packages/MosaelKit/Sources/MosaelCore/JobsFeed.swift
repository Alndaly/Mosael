import Foundation
import MosaelAPI
import Observation

/// 一种任务叫什么、做完了说不说(后端任务目录 `GET /api/jobs/kinds`)。
public struct JobKindInfo: Sendable, Hashable {
    public let label: String
    public let announce: Announce
}

/// 任务中心的那份列表(`GET /api/jobs/center`):顶层任务里还在跑的,加上我的水位线之后结束的(ADR 0050)。
///
/// 轮询节奏和网页端任务中心一样 —— 有任务在跑 1.5 秒一次,没有 15 秒一次;App 回到前台立刻刷一次。
/// 「刚结束」的判法见 `JobTransitions`;谁要知道(实时活动)就读 `settledEvents`。
@MainActor
@Observable
public final class JobsFeed {
    public private(set) var jobs: [JobSnapshot] = []
    public private(set) var failure: String?
    /// 第一轮到过了(之前空着是「还在取」,画骨架)。
    public private(set) var loaded = false
    /// 这一轮新结束、该说的那几条(下一轮会被覆盖):实时活动据此把那一件换成对勾 / 叹号。
    public private(set) var settledEvents: [JobSnapshot] = []
    private var kinds: [String: JobKindInfo] = [:]
    private var fallback = JobKindInfo(label: "任务", announce: .always)
    private var transitions = JobTransitions()
    private var loop: Task<Void, Never>?

    public init() {}

    public var active: [JobSnapshot] { jobs.filter(\.status.isActive) }
    public var finished: [JobSnapshot] { jobs.filter { !$0.status.isActive } }

    public func kind(_ kind: String) -> JobKindInfo { kinds[kind] ?? fallback }

    /// 开始(或换一个工作区重新开始)轮询。
    public func start(client: Client, workspaceID: String) {
        loop?.cancel()
        transitions = JobTransitions()
        jobs = []
        loaded = false
        loop = Task { [weak self] in
            await self?.loadKinds(client: client)
            while !Task.isCancelled {
                await self?.refresh(client: client, workspaceID: workspaceID)
                let busy = self?.active.isEmpty == false
                try? await Task.sleep(for: busy ? .milliseconds(1500) : .seconds(15))
            }
        }
    }

    public func stop() {
        loop?.cancel()
        loop = nil
    }

    public func refresh(client: Client, workspaceID: String) async {
        do {
            let output = try await client.jobCenterPanelApiJobsCenterGet(query: .init(workspaceId: workspaceID))
            let panel = try output.ok.body.json
            jobs = panel.jobs.map { job in
                JobSnapshot(
                    id: job.id,
                    kind: job.kind,
                    status: JobSnapshot.Status(rawValue: job.status.rawValue) ?? .queued,
                    progress: job.progress,
                    message: job.message.isEmpty ? nil : job.message,
                    updatedAt: job.updatedAt
                )
            }
            settledEvents = transitions.settled(in: jobs) { self.kind($0).announce }
            failure = nil
        } catch {
            failure = error.userMessage
        }
        loaded = true
    }

    private func loadKinds(client: Client) async {
        guard let catalog = try? await client.listJobKindsApiJobsKindsGet().ok.body.json else { return }
        func info(_ kind: Components.Schemas.JobKindOut) -> JobKindInfo {
            JobKindInfo(label: kind.label, announce: Announce(rawValue: kind.announce.rawValue) ?? .always)
        }
        kinds = Dictionary(catalog.kinds.map { ($0.kind, info($0)) }, uniquingKeysWith: { first, _ in first })
        fallback = info(catalog.fallback)
    }
}
