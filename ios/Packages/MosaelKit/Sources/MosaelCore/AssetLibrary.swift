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
    public var kind: AssetSummary.Kind?

    public init() {}

    /// 下一页从哪儿接(后端的 `next_cursor`);nil 就是到底了。
    public private(set) var nextCursor: String?
    private var loadingMore = false

    /// 从头取第一页(换了筛选、下拉刷新时)。
    public func refresh(client: Client, workspaceID: String) async {
        await load(client: client, workspaceID: workspaceID, cursor: nil)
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
                query: .init(workspaceId: workspaceID, kind: kind.map { [$0.rawValue] }, cursor: cursor)
            ).ok.body.json
            let rows = page.items.map {
                AssetSummary(id: $0.id, kind: AssetSummary.Kind(rawValue: $0.kind), name: $0.name, aiGenerated: $0.aiGenerated == true)
            }
            assets = cursor == nil ? rows : assets + rows.filter { row in !assets.contains { $0.id == row.id } }
            nextCursor = page.nextCursor
            failure = nil
        } catch {
            failure = error.localizedDescription
        }
    }

    /// 传一个文件进素材库,交回新素材的 id(创作面板拿它当参考图)。
    @discardableResult
    public func importFile(client: Client, workspaceID: String, data: Data, filename: String, contentType: String) async throws -> String {
        let parts: MultipartBody<Components.Schemas.BodyImportAssetApiAssetsImportPost> = [
            .workspaceId(.init(payload: .init(body: HTTPBody(workspaceID)))),
            .file(.init(payload: .init(body: HTTPBody(data)), filename: filename)),
        ]
        switch try await client.importAssetApiAssetsImportPost(body: .multipartForm(parts)) {
        case let .ok(ok):
            let asset = try ok.body.json
            await refresh(client: client, workspaceID: workspaceID)
            return asset.id
        case let .undocumented(statusCode, payload):
            throw MosaelError.server(statusCode, detail: await payload.detail())
        default:
            throw MosaelError.server(422, detail: nil)
        }
    }
}

/// 素材的图(缩略图 / 预览)要带登录态:`AsyncImage` 带不了请求头,所以自己取,按地址缓存。
public actor AssetImageCache {
    public static let shared = AssetImageCache()

    public enum Variant: String, Sendable {
        case thumbnail, preview
    }

    private let cache = NSCache<NSString, NSData>()

    public func data(server: ServerAddress, token: String, assetID: String, variant: Variant) async throws -> Data {
        let url = server.url.appending(path: "api/assets/\(assetID)/\(variant.rawValue)")
        if let hit = cache.object(forKey: url.absoluteString as NSString) {
            return hit as Data
        }
        var request = URLRequest(url: url)
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
            throw MosaelError.server((response as? HTTPURLResponse)?.statusCode ?? 0, detail: nil)
        }
        cache.setObject(data as NSData, forKey: url.absoluteString as NSString)
        return data
    }
}
