import Foundation
import HTTPTypes
import MosaelAPI
import Observation
import OpenAPIRuntime

/// 素材库里的一份(后端 `AssetOut` 里要的那几格)。
public struct AssetSummary: Identifiable, Hashable, Sendable {
    public enum Kind: String, CaseIterable, Identifiable, Sendable {
        case image, video, audio
        public var id: String { rawValue }
    }

    public let id: String
    public let kind: Kind?
    public let name: String
    public let aiGenerated: Bool
    public let createdAt: Date?
}

/// 素材库(ADR 0114 §6 第 4 步):浏览、按种类筛、从相册 / 相机传进来。上传走和网页端同一个接口(`/api/assets/import`)。
@MainActor
@Observable
public final class AssetLibrary {
    public private(set) var assets: [AssetSummary] = []
    public private(set) var failure: String?
    /// 第一页到过了(之前空着是「还在取」,画骨架)。换筛选时重新算。
    public private(set) var loaded = false
    public var kind: AssetSummary.Kind?
    /// 服务端搜索词(名称、原始文件名、标签;见 domain/assets/listing)。和 kind 一起构成筛选。
    public var query = ""

    public init() {}

    /// 每个工作区各自的下一页游标;有值就是还没到底。
    private var cursors: [String: String] = [:]
    public private(set) var loadingMore = false
    public var hasMore: Bool { !cursors.isEmpty }

    /// 从头取所有工作区的第一页(换了筛选、下拉刷新时)。
    public func refresh(client: Client, workspaces: [Workspace]) async {
        assets = []
        cursors = [:]
        loaded = false
        for workspace in workspaces {
            do {
                let page = try await fetch(client: client, workspaceID: workspace.id, cursor: nil)
                merge(page.items)
                if let cursor = page.nextCursor { cursors[workspace.id] = cursor }
            } catch {
                failure = error.userMessage
            }
        }
        loaded = true
    }

    /// 换了筛选:旧的那一种先撤掉,画骨架等新的一页。
    public func resetForFilter() {
        assets = []
        cursors = [:]
        loaded = false
        loadingMore = false
    }

    /// 把这次失败交出去(界面弹一次轻提示)并清掉。
    public func takeFailure() -> String? {
        defer { failure = nil }
        return failure
    }

    /// 滚到底时每个还没到底的工作区各取下一页;已经在取、或者都到底了就什么都不做。
    public func loadMore(client: Client, workspaces: [Workspace]) async {
        guard !cursors.isEmpty, !loadingMore else { return }
        loadingMore = true
        defer { loadingMore = false }
        for workspace in workspaces {
            guard let cursor = cursors[workspace.id] else { continue }
            do {
                let page = try await fetch(client: client, workspaceID: workspace.id, cursor: cursor)
                merge(page.items)
                if let next = page.nextCursor { cursors[workspace.id] = next } else { cursors[workspace.id] = nil }
            } catch {
                failure = error.userMessage
            }
        }
    }

    private struct Page {
        let items: [AssetSummary]
        let nextCursor: String?
    }

    private func fetch(client: Client, workspaceID: String, cursor: String?) async throws -> Page {
        let page = try await client.listAssetsApiAssetsGet(
            query: .init(workspaceId: workspaceID, kind: kind.map { [$0.rawValue] }, q: query, cursor: cursor)
        ).ok.body.json
        return Page(
            items: page.items.map {
                AssetSummary(
                    id: $0.id, kind: AssetSummary.Kind(rawValue: $0.kind), name: $0.name,
                    aiGenerated: $0.aiGenerated == true, createdAt: $0.createdAt
                )
            },
            nextCursor: page.nextCursor
        )
    }

    private func merge(_ rows: [AssetSummary]) {
        let known = Set(assets.map(\.id))
        assets += rows.filter { !known.contains($0.id) }
        assets.sort { ($0.createdAt ?? .distantPast) > ($1.createdAt ?? .distantPast) }
    }

    /// 从相册 / 文件传一份进来。列表由调用方在整批传完后刷新 —— 素材页现在合并所有工作区,
    /// 这里不能只刷新上传目标那一个。
    public func importFile(client: Client, workspaceID: String, item: AssetUpload.Item) async throws {
        _ = try await AssetUpload.upload(client: client, workspaceID: workspaceID, item: item)
    }
}

/// 一份素材的详情(正文里引用素材时先认它是图 / 视频 / 音频,再画对应的东西)。
public struct AssetDetail: Sendable, Equatable {
    public let id: String
    public let kind: AssetSummary.Kind?
    public let name: String
    public let filename: String
    public let width: Int?
    public let height: Int?

    /// 视频播放器的画面比例;旧素材没有探针信息时按横屏 16:9 兜底。
    public var aspectRatio: CGFloat {
        guard let width, let height, width > 0, height > 0 else { return 16.0 / 9.0 }
        return CGFloat(width) / CGFloat(height)
    }
}
