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

    /// 下一页从哪儿接(后端的 `next_cursor`);nil 就是到底了。
    public private(set) var nextCursor: String?
    private var loadingMore = false

    /// 从头取第一页(换了筛选、下拉刷新时)。
    public func refresh(client: Client, workspaceID: String) async {
        await load(client: client, workspaceID: workspaceID, cursor: nil)
        loaded = true
    }

    /// 换了筛选:旧的那一种先撤掉,画骨架等新的一页。
    public func resetForFilter() {
        assets = []
        nextCursor = nil
        loaded = false
    }

    /// 把这次失败交出去(界面弹一次轻提示)并清掉。
    public func takeFailure() -> String? {
        defer { failure = nil }
        return failure
    }

    /// 滚到底时接着取下一页;已经在取、或者到底了就什么都不做。
    public func loadMore(client: Client, workspaceID: String) async {
        guard let cursor = nextCursor, !loadingMore else { return }
        loadingMore = true
        defer { loadingMore = false }
        await load(client: client, workspaceID: workspaceID, cursor: cursor)
    }

    private func load(client: Client, workspaceID: String, cursor: String?) async {
        do {
            let page = try await client.listAssetsApiAssetsGet(
                query: .init(workspaceId: workspaceID, kind: kind.map { [$0.rawValue] }, q: query, cursor: cursor)
            ).ok.body.json
            let rows = page.items.map {
                AssetSummary(id: $0.id, kind: AssetSummary.Kind(rawValue: $0.kind), name: $0.name, aiGenerated: $0.aiGenerated == true)
            }
            assets = cursor == nil ? rows : assets + rows.filter { row in !assets.contains { $0.id == row.id } }
            nextCursor = page.nextCursor
            failure = nil
        } catch {
            failure = error.userMessage
        }
    }

    /// 从相册 / 文件传一份进来,传完刷新列表。
    public func importFile(client: Client, workspaceID: String, item: AssetUpload.Item) async throws {
        _ = try await AssetUpload.upload(client: client, workspaceID: workspaceID, item: item)
        await refresh(client: client, workspaceID: workspaceID)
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
