import Foundation
import MosaelAPI
import Observation
import OpenAPIRuntime

/// 画板清单上的一张(只读)。缩略图用后端给的 `preview`,不为了列表去拉整份画布。
public struct BoardSummary: Identifiable, Hashable, Codable, Sendable {
    public let id: String
    public let workspaceID: String
    public let workspaceName: String
    public let name: String
    public let revision: Int
    public let itemCount: Int
    public let updatedAt: Date
    public let preview: [BoardPreviewItem]
}

public struct BoardPreviewItem: Identifiable, Hashable, Codable, Sendable {
    public let id: String
    public let kind: String
    public let assetID: String?
    public let title: String?
    public let text: String?
}

/// 打开一张画板后的整份只读画布。字段名跟后端 canvas JSON 一致;画布里的未知字段不关心。
public struct BoardDocument: Identifiable, Sendable {
    public let id: String
    public let name: String
    public let workspaceName: String
    public let revision: Int
    public let canvas: BoardCanvas
}

public struct BoardCanvas: Decodable, Sendable {
    public let items: [BoardCanvasItem]
    public let edges: [BoardCanvasEdge]
    /// 画布上的书签 / 章节标记。老画布没有这一项;只读画布有就画出来。
    public let markers: [BoardMarker]?
}

public struct BoardMarker: Identifiable, Decodable, Hashable, Sendable {
    public let id: String
    public let name: String
    public let x: Double
    public let y: Double
    public let shortcut: String?
}

public struct BoardCanvasItem: Identifiable, Decodable, Hashable, Sendable {
    public let id: String
    public let kind: String
    public let x: Double
    public let y: Double
    public let width: Double?
    public let height: Double?
    public let assetID: String?
    public let title: String?
    public let text: String?

    enum CodingKeys: String, CodingKey {
        case id, kind, x, y, width, height, title, text
        case assetID = "asset_id"
    }
}

public struct BoardCanvasEdge: Decodable, Hashable, Sendable {
    public let source: String
    public let target: String
}

/// 画板的只读数据入口:清单合并所有工作区,打开时一次取整份画布。写入仍只在电脑端。
@MainActor
@Observable
public final class BoardStore {
    public private(set) var summaries: [BoardSummary] = []
    /// 清单到过了,或摆上了快照(之前空着是「还在取」,画骨架)。
    public private(set) var loaded = false
    /// 清单显示的是不是快照、连没连上(ADR 0120)。
    public private(set) var freshness: Freshness = .empty
    public private(set) var failure: String?
    public private(set) var document: BoardDocument?
    public private(set) var documentLoading = false

    public init() {}

    /// 取所有工作区的画板清单。手里还什么都没有时先摆上次的快照(ADR 0120);一个工作区都没取到时手里的原样留着。
    public func load(connection: Connection, workspaces: [Workspace]) async {
        let snapshots = connection.cache.snapshots
        if freshness == .empty, let snapshot = await snapshots.load([BoardSummary].self, for: .boards), freshness == .empty {
            summaries = snapshot.value
            freshness = .cached(asOf: snapshot.savedAt)
            loaded = true
        }
        failure = nil
        let fetchedAt = Date.now
        var found: [BoardSummary] = []
        var lastError: Error?
        var failedWorkspaces = 0
        for workspace in workspaces {
            do {
                let rows = try await connection.client.listAllApiBoardsGet(
                    .init(query: .init(workspaceId: workspace.id))
                ).ok.body.json
                found += rows.map { summary($0, workspace: workspace) }
            } catch {
                lastError = error
                failedWorkspaces += 1
            }
        }
        defer { loaded = true }
        if let lastError, failedWorkspaces == workspaces.count {
            freshness = freshness.failed(lastError)
            if freshness.offlineSince == nil { failure = lastError.userMessage }
            return
        }
        summaries = Dictionary(found.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
            .values
            .sorted { $0.updatedAt > $1.updatedAt }
        freshness = .live(asOf: fetchedAt)
        if let lastError {
            //: 有工作区没取到:清单是残缺的,照旧提示一句,也不存成快照。
            failure = lastError.userMessage
            return
        }
        await snapshots.save(summaries, for: .boards, savedAt: fetchedAt)
    }

    public func open(client: Client, summary: BoardSummary) async {
        documentLoading = true
        defer { documentLoading = false }
        do {
            let board = try await client.readApiBoardsBoardIdGet(
                .init(path: .init(boardId: summary.id), query: .init(workspaceId: summary.workspaceID))
            ).ok.body.json
            let data = try JSONEncoder().encode(board.canvas)
            document = BoardDocument(
                id: board.id,
                name: board.name,
                workspaceName: summary.workspaceName,
                revision: board.revision,
                canvas: try JSONDecoder().decode(BoardCanvas.self, from: data)
            )
            failure = nil
        } catch {
            document = nil
            failure = error.userMessage
        }
    }

    private func summary(_ row: Components.Schemas.BoardSummaryOut, workspace: Workspace) -> BoardSummary {
        BoardSummary(
            id: row.id,
            workspaceID: row.workspaceId,
            workspaceName: workspace.name,
            name: row.name.isEmpty ? String(localized: "未命名画板", bundle: .module) : row.name,
            revision: row.revision,
            itemCount: row.itemCount,
            updatedAt: row.updatedAt,
            preview: row.preview.items.map {
                BoardPreviewItem(id: $0.id, kind: $0.kind, assetID: $0.assetId, title: $0.title, text: $0.text)
            }
        )
    }
}
