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

public enum GenerationKind: String, CaseIterable, Identifiable, Codable, Sendable {
    case image, video, audio
    public var id: String { rawValue }
}

/// 作品流里的一件:一次生成(后端 `GenerationJobOut`),和它那条任务的进度合在一起。
public struct GenerationItem: Identifiable, Hashable, Codable, Sendable {
    public enum Status: Hashable, Codable, Sendable {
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
    /// 这一条在生成历史里的位置;往上翻页时把最旧一条的 cursor 交给 `before`。
    public let cursor: String

    /// 还在做(作品流按它加快刷新,详情页按它收起「再来一次」)。
    public var isRunning: Bool {
        if case .running = status { true } else { false }
    }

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
    /// 作品流第一页到过了,或摆上了快照(之前空着是「还在取」,画骨架)。
    public private(set) var loaded = false
    /// 作品流显示的是不是快照、连没连上(ADR 0120)。
    public private(set) var freshness: Freshness = .empty
    /// 还有更早的作品可以往上翻(游标分页)。
    public private(set) var hasEarlier = false
    public private(set) var loadingEarlier = false

    private static let pageSize = 60
    private var newest: [GenerationItem] = []
    private var older: [GenerationItem] = []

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

    /// 进页(或换了工作区)时开始轮询。同一个工作区重新进页,手里的作品流原样留着接着刷;
    /// 换了工作区先摆那个工作区上次的快照(ADR 0120),没有快照才画骨架。
    public func start(connection: Connection, workspaceID: String) {
        loop?.cancel()
        if shownWorkspace != workspaceID {
            shownWorkspace = workspaceID
            //: 旧工作区的先撤掉,**同时把 loaded 拉回 false**:否则 items 已经空了而 loaded 还是 true,
            //: 界面会在新数据回来前先闪一下「还没有作品」。
            items = []
            newest = []
            older = []
            loaded = false
            hasEarlier = false
            freshness = .empty
        }
        loop = Task { [weak self] in
            await self?.restore(connection: connection, workspaceID: workspaceID)
            await self?.loadModels(client: connection.client)
            while !Task.isCancelled {
                await self?.refresh(connection: connection, workspaceID: workspaceID)
                //: 连不上时快照里的「在做」是过时的,不按 2 秒去撞。
                let busy = self?.freshness.offlineSince == nil
                    && self?.items.contains(where: \.isRunning) == true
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
                                  status: .running(progress: progress), createdAt: item.createdAt,
                                  repeatable: item.repeatable, cursor: item.cursor)
        }
    }

    private var jobIDs: [String: String] = [:]

    /// 某个任务做的那件作品(点开「任务完成」的通知时找它,ADR 0121 §4)。还没读到是 nil。
    public func item(forJob jobID: String) -> GenerationItem? {
        items.first { jobIDs[$0.id] == jobID }
    }
    /// 作品流此刻摆的是哪个工作区的。
    private var shownWorkspace: String?

    /// 手里还什么都没有时摆上这个工作区上次的快照。
    private func restore(connection: Connection, workspaceID: String) async {
        guard freshness == .empty,
              let snapshot = await connection.cache.snapshots.load([GenerationItem].self, for: .works(workspaceID: workspaceID)),
              freshness == .empty, shownWorkspace == workspaceID else { return }
        newest = snapshot.value
        rebuild()
        freshness = .cached(asOf: snapshot.savedAt)
        loaded = true
    }

    public func refresh(connection: Connection, workspaceID: String) async {
        let fetchedAt = Date.now
        do {
            let rows = try await connection.client.listGenerationJobsApiGenerationJobsGet(
                query: .init(workspaceId: workspaceID, limit: Self.pageSize + 1)
            ).ok.body.json
            guard shownWorkspace == workspaceID else { return }
            jobIDs = Dictionary(rows.compactMap { row in row.jobId.map { (row.id, $0) } }, uniquingKeysWith: { first, _ in first })
            //: 多要一条判断还有没有更早的;这一页只摆最新的 60 条,多出来的那条属于下一页。
            newest = Array(rows.suffix(Self.pageSize)).compactMap(item)
            if older.isEmpty { hasEarlier = rows.count > Self.pageSize }
            rebuild()
            failure = nil
            loaded = true
            freshness = .live(asOf: fetchedAt)
            await connection.cache.snapshots.save(newest, for: .works(workspaceID: workspaceID), savedAt: fetchedAt)
        } catch {
            guard shownWorkspace == workspaceID else { return }
            //: 第一次就没取到时不把 loaded 置真 —— 空列表在这里是「读取失败」,不是「真的没有」。
            //: 摆着快照而连不上时,页面上那行「未连接」已经说了,不再弹一遍。
            freshness = freshness.failed(error)
            if freshness.offlineSince == nil { failure = error.userMessage }
        }
    }

    /// 往上翻一页:把当前最旧一条的 cursor 交回后端,拿更早的一页接在后面。
    public func loadEarlier(connection: Connection, workspaceID: String) async {
        guard hasEarlier, !loadingEarlier, let cursor = items.last?.cursor else { return }
        loadingEarlier = true
        defer { loadingEarlier = false }
        do {
            let rows = try await connection.client.listGenerationJobsApiGenerationJobsGet(
                query: .init(workspaceId: workspaceID, before: cursor, limit: Self.pageSize + 1)
            ).ok.body.json
            let page = Array(rows.prefix(Self.pageSize))
            older = merge(older + page.compactMap(item))
            jobIDs.merge(rows.compactMap { row in row.jobId.map { (row.id, $0) } }) { first, _ in first }
            hasEarlier = rows.count > Self.pageSize
            rebuild()
            failure = nil
        } catch {
            failure = error.userMessage
        }
    }

    private func merge(_ items: [GenerationItem]) -> [GenerationItem] {
        var byID: [String: GenerationItem] = [:]
        for item in items { byID[item.id] = item }
        return byID.values.sorted { $0.createdAt < $1.createdAt }
    }

    private func rebuild() {
        var byID: [String: GenerationItem] = [:]
        for item in newest { byID[item.id] = item }
        for item in older { byID[item.id] = item }
        items = byID.values.sorted { $0.createdAt > $1.createdAt }
    }

    /// 下一单:提示词、模型、参考图(已经传进素材库的那几份)。
    public func generate(connection: Connection, workspaceID: String, prompt: String, model: GenerationModel, references: [String]) async throws {
        let body = Components.Schemas.GenerationCreate(
            workspaceId: workspaceID,
            providerProfileId: model.profileID,
            provider: model.provider,
            model: model.model,
            kind: model.kind.rawValue,
            prompt: prompt,
            sourceAssets: references.map { .init(assetId: $0, role: "reference_image") }
        )
        switch try await connection.client.createGenerationApiGenerationJobsPost(body: .json(body)) {
        case .ok:
            await refresh(connection: connection, workspaceID: workspaceID)
        case let .undocumented(statusCode, payload):
            throw MosaelError.server(statusCode, detail: await payload.detail())
        default:
            throw MosaelError.server(422, detail: nil)
        }
    }

    /// 同样的参数再来一次。
    public func again(connection: Connection, workspaceID: String, item: GenerationItem) async throws {
        switch try await connection.client.repeatGenerationApiGenerationJobsGenerationIdAgainPost(path: .init(generationId: item.id)) {
        case .ok:
            await refresh(connection: connection, workspaceID: workspaceID)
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
            repeatable: row.repeatable,
            cursor: row.cursor
        )
    }
}
