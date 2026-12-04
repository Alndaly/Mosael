import Foundation
import MosaelAPI

/// App 与分享扩展之间的投递箱(共享 App Group)。扩展只把文件 / 链接放进目录;
/// 主 App 拿到已登录的连接后上传进素材库。扩展本身不碰 Keychain,不复制认证。
public enum SharedInbox {
    public static let appGroup = "group.dev.mosael.ios"

    public struct Entry: Codable, Identifiable, Sendable {
        public let id: String
        public let kind: String
        public let filename: String
        public let contentType: String
        public let storedName: String?
        public let url: String?

        public var fileURL: URL? {
            guard let storedName else { return nil }
            return SharedInbox.directory?.appending(path: storedName)
        }
    }

    public struct Report: Sendable {
        public let imported: Int
        public let failed: Int
        public let importedURLs: Int
    }

    private static var container: URL? {
        FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: appGroup)
    }

    public static var directory: URL? { container?.appending(path: "SharedInbox", directoryHint: .isDirectory) }

    private static var manifest: URL? { directory?.appending(path: "pending.json") }

    /// 扩展侧调用:把已经落进 App Group 的文件登记进 manifest。
    public static func stage(file storedName: String, filename: String, contentType: String) throws {
        try append(Entry(id: UUID().uuidString, kind: "file", filename: filename,
                         contentType: contentType, storedName: storedName, url: nil))
    }

    public static func stage(url: URL, title: String = "") throws {
        try append(Entry(id: UUID().uuidString, kind: "url", filename: title.isEmpty ? url.absoluteString : title,
                         contentType: "text/uri-list", storedName: nil, url: url.absoluteString))
    }

    public static func stagedFileURL(filename: String) -> URL? {
        guard let directory else { return nil }
        let safe = filename.replacingOccurrences(of: "/", with: "-")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return directory.appending(path: "\(UUID().uuidString)-\(safe.isEmpty ? "item" : safe)")
    }

    public static func pending() -> [Entry] {
        guard let manifest, let data = try? Data(contentsOf: manifest) else { return [] }
        return (try? JSONDecoder().decode([Entry].self, from: data)) ?? []
    }

    private static func append(_ entry: Entry) throws {
        guard let directory, let manifest else { throw CocoaError(.fileNoSuchFile) }
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        var entries = pending()
        entries.append(entry)
        let data = try JSONEncoder().encode(entries)
        try data.write(to: manifest, options: .atomic)
    }

    private static func kind(of url: URL) -> String {
        switch url.pathExtension.lowercased() {
        case "png", "jpg", "jpeg", "gif", "webp", "heic", "avif": return "image"
        case "mp3", "m4a", "wav", "aac", "flac", "ogg": return "audio"
        default: return "video"
        }
    }

    private static func remove(_ ids: Set<String>) {
        guard let directory, let manifest else { return }
        let entries = pending().filter { !ids.contains($0.id) }
        if entries.isEmpty {
            try? FileManager.default.removeItem(at: manifest)
        } else if let data = try? JSONEncoder().encode(entries) {
            try? data.write(to: manifest, options: .atomic)
        }
        // 清掉已经登记的孤儿文件。
        let known = Set(entries.compactMap(\.storedName))
        for url in (try? FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)) ?? [] {
            if url.lastPathComponent == "pending.json" { continue }
            if !known.contains(url.lastPathComponent) { try? FileManager.default.removeItem(at: url) }
        }
    }

    /// 主 App 调用:有连接和工作区时逐条导入;失败的留在投递箱,下次再试。
    @MainActor
    public static func importPending(session: SessionStore) async -> Report? {
        guard let connection = session.connection, let workspace = session.workspace else { return nil }
        let entries = pending()
        guard !entries.isEmpty else { return nil }
        var imported = 0
        var importedURLs = 0
        var failed: [String] = []
        for entry in entries {
            do {
                if entry.kind == "url", let raw = entry.url, let url = URL(string: raw), url.scheme == "http" || url.scheme == "https" {
                    let body = Components.Schemas.UrlImportRequest(
                        workspaceId: workspace.id,
                        items: [.init(url: raw, title: entry.filename)],
                        kind: Self.kind(of: url)
                    )
                    _ = try await connection.client.importFromUrlApiAssetsImportUrlPost(body: .json(body))
                    importedURLs += 1
                } else if let file = entry.fileURL {
                    let data = try Data(contentsOf: file, options: .mappedIfSafe)
                    _ = try await AssetUpload.upload(
                        client: connection.client,
                        workspaceID: workspace.id,
                        item: .init(data: data, filename: entry.filename, contentType: entry.contentType)
                    )
                    imported += 1
                } else {
                    failed.append(entry.id)
                }
            } catch {
                failed.append(entry.id)
            }
        }
        remove(Set(entries.map(\.id).filter { !failed.contains($0) }))
        return Report(imported: imported, failed: failed.count, importedURLs: importedURLs)
    }
}
