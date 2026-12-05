import Foundation

/// 取素材的字节:缩略图 / 预览、视频 / 音频的播放文件,以及正文引用素材时要的那份详情。
///
/// 这些请求都要带登录态(`AsyncImage` 带不了请求头,也走不了连电脑的通道),所以一律经 `Connection` 取;
/// 字节落进这个连接自己的 `LocalCache.bytes`(ADR 0120 第一步):素材字节按 id 生成一次、之后不原地重写,
/// 所以按 id 缓存是安全的,冷启动后不再重取。
public actor AssetBytes {
    public static let shared = AssetBytes()

    /// 素材的两种图。
    public enum Variant: String, Sendable {
        case thumbnail, preview
    }

    /// 同一份字节正在取时,后来的请求等前一个,不再各取一遍(预览页先预取、再显示同一张)。
    private var inFlight: [String: Task<Data, Error>] = [:]
    private var details: [String: AssetDetail] = [:]

    // MARK: - 图片

    public func data(connection: Connection, assetID: String, variant: Variant) async throws -> Data {
        let key = ByteStore.Key(shelf: .images, name: "\(assetID)-\(variant.rawValue)")
        if let hit = await connection.cache.bytes.data(for: key) { return hit }
        return try await fetch(key, from: "api/assets/\(assetID)/\(variant.rawValue)", connection: connection)
    }

    // MARK: - 视频 / 音频

    /// 播放入口:优先用后端已经做好的代理,没有才退回原文件。交出的就是缓存文件本身(扩展名按实际内容),
    /// 聊天引用、素材库、作品详情共用这一条。代理与原文件是两个键:代理后来生成好了,下一次播放自然取到代理。
    public func mediaFile(connection: Connection, assetID: String, detail: AssetDetail) async throws -> URL {
        let proxy: (path: String, key: ByteStore.Key)
        switch detail.kind {
        case .video:
            proxy = ("api/assets/\(assetID)/proxy", .init(shelf: .media, name: "\(assetID)-proxy.mp4"))
        case .audio:
            proxy = ("api/assets/\(assetID)/audio-proxy", .init(shelf: .media, name: "\(assetID)-audio-proxy.m4a"))
        default:
            throw CocoaError(.fileReadUnsupportedScheme)
        }
        do {
            return try await file(proxy.key, from: proxy.path, connection: connection)
        } catch {
            let original = (detail.filename as NSString).pathExtension.lowercased()
            let ext = original.isEmpty ? (proxy.key.name as NSString).pathExtension : original
            let key = ByteStore.Key(shelf: .media, name: "\(assetID)-file.\(ext)")
            return try await file(key, from: "api/assets/\(assetID)/file", connection: connection)
        }
    }

    // MARK: - 详情

    /// 正文里的 `mosael-asset:<id>` 先取详情:同一个 id 的图 / 视频 / 音频走三条渲染路。
    /// 详情里的名字会改,所以只留在内存里,不落盘。
    public func detail(connection: Connection, assetID: String) async throws -> AssetDetail {
        let key = "\(connection.cache.directory.lastPathComponent)/\(assetID)"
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

    // MARK: - 内部

    /// 磁盘命中就交出文件;否则经连接取、存进缓存后交出文件。
    private func file(_ key: ByteStore.Key, from path: String, connection: Connection) async throws -> URL {
        let store = connection.cache.bytes
        if let hit = await store.url(for: key) { return hit }
        _ = try await fetch(key, from: path, connection: connection)
        guard let url = await store.url(for: key) else { throw CocoaError(.fileNoSuchFile) }
        return url
    }

    /// 经连接取一份字节并落盘;同一份已经在取就等它。空响应当作失败,不进缓存。
    private func fetch(_ key: ByteStore.Key, from path: String, connection: Connection) async throws -> Data {
        let id = Self.identity(connection, key)
        if let running = inFlight[id] { return try await running.value }
        let task = Task {
            let data = try await connection.data(path: path)
            guard !data.isEmpty else { throw CocoaError(.fileReadCorruptFile) }
            //: 落盘失败(空间不够)不耽误这一次显示;只是下次还要再取。
            _ = try? await connection.cache.bytes.store(data, for: key)
            return data
        }
        inFlight[id] = task
        defer { inFlight[id] = nil }
        return try await task.value
    }

    private static func identity(_ connection: Connection, _ key: ByteStore.Key) -> String {
        "\(connection.cache.directory.lastPathComponent)/\(key.shelf.rawValue)/\(key.name)"
    }
}
