import Foundation
import MosaelAPI
import Observation
import OpenAPIRuntime

/// 生成目录里的一个模型(后端 `GenerationOptionOut`):出图、出片挑的就是它。
public struct GenerationModel: Identifiable, Hashable, Sendable {
    public let id: String
    public let label: String
    /// 第二行:哪个连接(「Evolink」「ComfyUI · 192.168.5.8」)。
    public let source: String
    public let kind: GenerationKind
    public let provider: String
    public let model: String
    public let profileID: String
    public let isDefault: Bool
    /// 收不收参考图(能力里声明了 `reference_image`)。
    public let takesReferences: Bool
}

public enum GenerationKind: String, CaseIterable, Identifiable, Sendable {
    case image, video
    public var id: String { rawValue }
}

/// 作品流里的一件:一次生成(后端 `GenerationJobOut`),和它那条任务的进度合在一起。
public struct GenerationItem: Identifiable, Hashable, Sendable {
    public enum Status: Hashable, Sendable {
        /// 还在做;进度来自它那条任务(任务中心同一份),没报就是 nil。
        case running(progress: Double?)
        case done(assetIDs: [String])
        case failed(String)
        case stopped
    }

    public let id: String
    public let kind: GenerationKind
    public let prompt: String
    public let modelLabel: String
    public let status: Status
    public let createdAt: Date
    public let repeatable: Bool

    /// 封面:第一张结果。
    public var coverAssetID: String? {
        if case let .done(ids) = status { ids.first } else { nil }
    }
}

/// 创作(ADR 0114 §6):生成目录、作品流、下单、再来一次 —— 和 AI Studio「创作」同一份数据(`/api/generation/*`)。
///
/// 作品流只在有东西在做时勤快地刷(2 秒);做完的不会再变。进度不另查:一次生成的进度就是它那条任务的进度,
/// 由 App 级的 `JobsFeed` 提供(任务中心、实时活动用的也是它),这里只按 `job_id` 对上。
@MainActor
@Observable
public final class StudioStore {
    public private(set) var models: [GenerationModel] = []
    public private(set) var items: [GenerationItem] = []
    public private(set) var failure: String?
    /// 作品流第一页到过了(之前空着是「还在取」,画骨架)。
    public private(set) var loaded = false

    /// 把这次失败交出去(界面弹一次轻提示)并清掉,不在作品流上面一直挂着。
    public func takeFailure() -> String? {
        defer { failure = nil }
        return failure
    }
    private var loop: Task<Void, Never>?
    private var progressByJob: [String: Double] = [:]
    private var labels: [String: String] = [:]

    public init() {}

    public func models(for kind: GenerationKind) -> [GenerationModel] { models.filter { $0.kind == kind } }

    /// 这一种默认用哪个:他设的默认,没有就第一个。
    public func defaultModel(for kind: GenerationKind) -> GenerationModel? {
        let usable = models(for: kind)
        return usable.first(where: \.isDefault) ?? usable.first
    }

    public func start(client: Client, workspaceID: String) {
        loop?.cancel()
        //: 换工作区 / 重新进页时先把旧的清掉,但**同时把 loaded 拉回 false**:
        //: 否则 items 已经空了而 loaded 还是 true,界面会在新数据回来前先闪一下「还没有作品」。
        items = []
        loaded = false
        loop = Task { [weak self] in
            await self?.loadModels(client: client)
            while !Task.isCancelled {
                await self?.refresh(client: client, workspaceID: workspaceID)
                let busy = self?.items.contains { if case .running = $0.status { true } else { false } } == true
                try? await Task.sleep(for: busy ? .seconds(2) : .seconds(20))
            }
        }
    }

    public func stop() {
        loop?.cancel()
        loop = nil
    }

    /// App 级任务流的最新进度(`job_id` → 0...1):在做的那几件跟着动,不另外轮询。
    public func apply(jobs: [JobSnapshot]) {
        progressByJob = Dictionary(jobs.map { ($0.id, $0.progress) }, uniquingKeysWith: { _, last in last })
        items = items.map { item in
            guard case .running = item.status, let job = jobIDs[item.id], let progress = progressByJob[job], progress > 0 else { return item }
            return GenerationItem(id: item.id, kind: item.kind, prompt: item.prompt, modelLabel: item.modelLabel,
                                  status: .running(progress: progress), createdAt: item.createdAt, repeatable: item.repeatable)
        }
    }

    private var jobIDs: [String: String] = [:]

    public func refresh(client: Client, workspaceID: String) async {
        do {
            let rows = try await client.listGenerationJobsApiGenerationJobsGet(query: .init(workspaceId: workspaceID, limit: 60)).ok.body.json
            jobIDs = Dictionary(rows.compactMap { row in row.jobId.map { (row.id, $0) } }, uniquingKeysWith: { first, _ in first })
            items = rows.compactMap(item).sorted { $0.createdAt > $1.createdAt }
            failure = nil
            loaded = true
        } catch {
            //: 第一次就没取到时不把 loaded 置真 —— 空列表在这里是「读取失败」,不是「真的没有」。
            failure = error.userMessage
        }
    }

    /// 下一单:提示词、模型、参考图(已经传进素材库的那几份)。
    public func generate(client: Client, workspaceID: String, prompt: String, model: GenerationModel, references: [String]) async throws {
        let body = Components.Schemas.GenerationCreate(
            workspaceId: workspaceID,
            providerProfileId: model.profileID,
            provider: model.provider,
            model: model.model,
            kind: model.kind.rawValue,
            prompt: prompt,
            sourceAssets: references.map { .init(assetId: $0, role: "reference_image") }
        )
        switch try await client.createGenerationApiGenerationJobsPost(body: .json(body)) {
        case .ok:
            await refresh(client: client, workspaceID: workspaceID)
        case let .undocumented(statusCode, payload):
            throw MosaelError.server(statusCode, detail: await payload.detail())
        default:
            throw MosaelError.server(422, detail: nil)
        }
    }

    /// 同样的参数再来一次。
    public func again(client: Client, workspaceID: String, item: GenerationItem) async throws {
        switch try await client.repeatGenerationApiGenerationJobsGenerationIdAgainPost(path: .init(generationId: item.id)) {
        case .ok:
            await refresh(client: client, workspaceID: workspaceID)
        case let .undocumented(statusCode, payload):
            throw MosaelError.server(statusCode, detail: await payload.detail())
        default:
            throw MosaelError.server(422, detail: nil)
        }
    }

    private func loadModels(client: Client) async {
        var found: [GenerationModel] = []
        for kind in GenerationKind.allCases {
            guard let options = try? await client.listGenerationOptionsApiGenerationOptionsGet(query: .init(kind: kind.rawValue)).ok.body.json else { continue }
            for option in options where option.adapterAvailable != false {
                let keys = (option.capabilities?.additionalProperties.value["parameter_keys"] as? [any Sendable])?.compactMap { $0 as? String } ?? []
                found.append(GenerationModel(
                    id: option.id,
                    label: option.modelLabel,
                    source: option.profileName,
                    kind: kind,
                    provider: option.provider,
                    model: option.model,
                    profileID: option.providerProfileId,
                    isDefault: option.isDefault == true,
                    takesReferences: keys.contains("reference_image")
                ))
            }
        }
        models = found
        labels = Dictionary(found.map { ($0.model, $0.label) }, uniquingKeysWith: { first, _ in first })
    }

    private func item(_ row: Components.Schemas.GenerationJobOut) -> GenerationItem? {
        guard let kind = GenerationKind(rawValue: row.kind) else { return nil }
        let prompt = (row.request.additionalProperties.value["prompt"] as? String) ?? ""
        let results = row.resultAssetIds?.isEmpty == false ? row.resultAssetIds! : (row.resultAssetId.map { [$0] } ?? [])
        let status: GenerationItem.Status =
            if row.stopped { .stopped }
            else if let failure = row.errorSummary ?? row.error { .failed(failure) }
            else if !results.isEmpty, row.resultDeletedAt == nil { .done(assetIDs: results) }
            else { .running(progress: row.jobId.flatMap { progressByJob[$0] }.flatMap { $0 > 0 ? $0 : nil }) }
        return GenerationItem(
            id: row.id,
            kind: kind,
            prompt: prompt,
            modelLabel: labels[row.model] ?? row.model,
            status: status,
            createdAt: row.createdAt,
            repeatable: row.repeatable
        )
    }
}
