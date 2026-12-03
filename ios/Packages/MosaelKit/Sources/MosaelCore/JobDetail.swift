import Foundation
import MosaelAPI
import OpenAPIRuntime

/// 一个任务的详情(`GET /api/jobs/{id}`):列表那一行没有的 —— 失败的原因与怎么修、做出了什么、它下面的子任务。
/// 「我的」页点一行任务时打开(维护者:「移动端任务没有详情界面」)。
public struct JobDetail: Sendable, Equatable {
    public let snapshot: JobSnapshot
    public let createdAt: Date
    /// 失败时最醒目的那一句、怎么修、原文(原文和那一句一样时是 nil)。和桌面端任务卡同一份(后端 FailureReadout)。
    public let errorSummary: String?
    public let errorHint: String?
    public let errorDetail: String?
    /// 它做出来的素材(结果里的 `asset_id` / `asset_ids`,按出现的顺序、去重)。
    public let resultAssetIDs: [String]
    public let children: [JobSnapshot]

    /// 读一个任务和它的子任务(子任务读不到不算失败:详情照样能看)。
    public static func load(client: Client, jobID: String) async throws -> JobDetail {
        let job = try await client.getJobApiJobsJobIdGet(path: .init(jobId: jobID)).ok.body.json
        let children = (try? await client.listJobChildrenApiJobsJobIdChildrenGet(path: .init(jobId: jobID)).ok.body.json) ?? []
        return JobDetail(
            snapshot: snapshot(id: job.id, kind: job.kind, status: job.status.rawValue, progress: job.progress,
                               message: job.message, updatedAt: job.updatedAt),
            createdAt: job.createdAt,
            errorSummary: job.errorSummary ?? job.error,
            errorHint: job.errorHint.map(hintText),
            errorDetail: job.errorDetail,
            resultAssetIDs: assetIDs(in: job.result.additionalProperties.value),
            children: children.map {
                snapshot(id: $0.id, kind: $0.kind, status: $0.status.rawValue, progress: $0.progress,
                         message: $0.message, updatedAt: $0.updatedAt)
            }
        )
    }

    /// 停下一个还在跑的任务(和桌面端任务中心的「停止」同一个接口)。
    public static func cancel(client: Client, jobID: String) async throws {
        _ = try await client.cancelJobRouteApiJobsJobIdCancelPost(path: .init(jobId: jobID)).ok
    }

    private static func snapshot(id: String, kind: String, status: String, progress: Double, message: String,
                                 updatedAt: Date) -> JobSnapshot {
        JobSnapshot(id: id, kind: kind, status: JobSnapshot.Status(rawValue: status) ?? .queued, progress: progress,
                    message: message.isEmpty ? nil : message, updatedAt: updatedAt)
    }

    /// 「为什么、怎么修」:原因一句,修的步骤一步一行(要敲的命令放在那一步后面)。
    private static func hintText(_ hint: Components.Schemas.FailureHintOut) -> String {
        let steps = (hint.steps ?? []).map { step in
            [step.text, step.command].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: "\n")
        }
        return ([hint.cause].compactMap { $0 } + steps).filter { !$0.isEmpty }.joined(separator: "\n")
    }

    /// 结果是各种任务各自的形状;做出来的素材统一叫 `…asset_id` / `…asset_ids`(生成、导出、转写都是),往里找一遍。
    static func assetIDs(in value: [String: (any Sendable)?]) -> [String] {
        var found: [String] = []
        func visit(_ key: String, _ item: (any Sendable)?) {
            switch item {
            case let text as String where key.hasSuffix("asset_id"):
                if !text.isEmpty, !found.contains(text) { found.append(text) }
            case let list as [(any Sendable)?]:
                for element in list { visit(key.hasSuffix("asset_ids") ? "asset_id" : key, element) }
            case let object as [String: (any Sendable)?]:
                for (inner, element) in object.sorted(by: { $0.key < $1.key }) { visit(inner, element) }
            default:
                break
            }
        }
        for (key, item) in value.sorted(by: { $0.key < $1.key }) { visit(key, item) }
        return found
    }
}
