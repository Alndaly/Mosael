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

/// 素材的图(缩略图 / 预览)要带登录态:`AsyncImage` 带不了请求头,也走不了远程通道,所以经 `Connection` 取,按地址缓存。
public actor AssetImageCache {
    public static let shared = AssetImageCache()

    public enum Variant: String, Sendable {
        case thumbnail, preview
    }

    private let cache = NSCache<NSString, NSData>()
    /// 视频 / 音频文件不能和图片一样无限缓存;这里只留最近几份,够翻回来看一眼。
    private let fileCache: NSCache<NSString, NSData> = {
        let cache = NSCache<NSString, NSData>()
        cache.countLimit = 6
        cache.totalCostLimit = 96 * 1024 * 1024
        return cache
    }()
    private var details: [String: AssetDetail] = [:]

    public func data(connection: Connection, assetID: String, variant: Variant) async throws -> Data {
        let path = "api/assets/\(assetID)/\(variant.rawValue)"
        let key = "\(connection.route.display)/\(path)" as NSString
        if let hit = cache.object(forKey: key) {
            return hit as Data
        }
        let data = try await connection.data(path: path)
        cache.setObject(data as NSData, forKey: key)
        return data
    }

    /// 正文里的 `mosael-asset:<id>` 先取详情:同一个 id 的图 / 视频 / 音频走三条渲染路。
    public func detail(connection: Connection, assetID: String) async throws -> AssetDetail {
        let key = "\(connection.route.display)/\(assetID)"
        if let hit = details[key] { return hit }
        //: 只要四个字段:正文引用不需要整份 `AssetOut`(它包含会随后端演进的必填字段),
        //: 用同一个 `/api/assets/{id}` 的 JSON 直接取,图片 / 视频 / 音频都走这一条。
        let data = try await connection.data(path: "api/assets/\(assetID)")
        guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let id = json["id"] as? String,
              let kind = json["kind"] as? String else {
            throw MosaelError.server(422, detail: nil)
        }
        let media = json["media_info"] as? [String: Any]
        let detail = AssetDetail(
            id: id,
            kind: AssetSummary.Kind(rawValue: kind),
            name: json["name"] as? String ?? "",
            filename: json["original_filename"] as? String ?? "",
            width: media?["width"] as? Int,
            height: media?["height"] as? Int
        )
        details[key] = detail
        return detail
    }

    /// 素材的视频 / 音频播放入口:优先用后端已经做好的代理,没有才退回原文件,落成临时文件交给 AVPlayer。
    /// 聊天引用和素材库共用这一条,临时文件名也统一成 `mosael-asset-<id>-<代理名>.<扩展名>`。
    public func mediaFile(connection: Connection, assetID: String, detail: AssetDetail) async throws -> URL {
        let preferred: String
        let preferredExtension: String
        switch detail.kind {
        case .video:
            preferred = "api/assets/\(assetID)/proxy"
            preferredExtension = "mp4"
        case .audio:
            preferred = "api/assets/\(assetID)/audio-proxy"
            preferredExtension = "m4a"
        default:
            throw CocoaError(.fileReadUnsupportedScheme)
        }
        let fallback = "api/assets/\(assetID)/file"
        let originalExtension = (detail.filename as NSString).pathExtension.lowercased()
        let data: Data
        let ext: String
        do {
            data = try await file(connection: connection, assetID: assetID, path: preferred)
            ext = preferredExtension
        } catch {
            data = try await file(connection: connection, assetID: assetID, path: fallback)
            ext = originalExtension.isEmpty ? preferredExtension : originalExtension
        }
        guard !data.isEmpty else { throw CocoaError(.fileReadCorruptFile) }
        let suffix = preferred.split(separator: "/").last.map(String.init) ?? "file"
        let url = FileManager.default.temporaryDirectory
            .appending(path: "mosael-asset-\(assetID)-\(suffix).\(ext)")
        if !FileManager.default.fileExists(atPath: url.path) {
            try data.write(to: url, options: .atomic)
        }
        return url
    }

    /// 取一份媒体文件(视频代理 / 音频代理 / 原文件)。调用方负责落临时文件后交给播放器。
    public func file(connection: Connection, assetID: String, path: String) async throws -> Data {
        let key = "\(connection.route.display)/\(path)" as NSString
        if let hit = fileCache.object(forKey: key) {
            return hit as Data
        }
        let data = try await connection.data(path: path)
        fileCache.setObject(data as NSData, forKey: key, cost: data.count)
        return data
    }
}
