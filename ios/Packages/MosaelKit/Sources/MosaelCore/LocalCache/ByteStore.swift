import Foundation

/// 不可变字节的磁盘缓存(ADR 0120 §1、§4):素材的缩略图 / 预览 / 代理 / 原文件。
///
/// - 一个键一份文件,永久有效,只因空间回收而淘汰;**只存成功取到的字节**,不记「没有」;
/// - 图片与媒体两个架子,各自一个上限,按最近使用淘汰(命中时更新文件的修改时间,写入后按总量裁剪);
/// - 命中交出的就是缓存文件本身的 URL —— 播放器直接读它,不再另写临时文件;
/// - 图片架上刚用过的字节另在内存里留一层小热区,滚动网格时不反复读盘;清空时一起清。
///
/// 只认「名字 → 字节」,不知道素材、连接是什么;按连接隔离由上层给的目录负责(见 `LocalCache`)。
public actor ByteStore {
    /// 两个架子各有上限:翻几百张缩略图不该把刚看过的视频挤掉,反过来也一样。
    public enum Shelf: String, CaseIterable, Sendable {
        case images, media
    }

    /// 一份字节的键。`name` 就是文件名(含扩展名:播放器靠它认格式),只能是一段,不能带路径。
    public struct Key: Hashable, Sendable {
        public let shelf: Shelf
        public let name: String

        public init(shelf: Shelf, name: String) {
            precondition(!name.isEmpty && !name.contains("/") && name != "." && name != "..",
                         "ByteStore.Key.name 必须是单段文件名")
            self.shelf = shelf
            self.name = name
        }
    }

    public struct Limits: Sendable, Equatable {
        public let images: Int
        public let media: Int

        public init(images: Int, media: Int) {
            self.images = images
            self.media = media
        }

        /// ADR 0120「已拍板」第 1 条:图片 300MB、媒体 1GB。
        public static let standard = Limits(images: 300 * 1024 * 1024, media: 1024 * 1024 * 1024)

        func bytes(for shelf: Shelf) -> Int {
            switch shelf {
            case .images: images
            case .media: media
            }
        }
    }

    /// 占用(字节数),给「我的 → 清除缓存」显示。
    public struct Usage: Sendable, Equatable {
        public let images: Int
        public let media: Int

        public var total: Int { images + media }
    }

    private let directory: URL
    private let limits: Limits
    private let files = FileManager.default
    private let hot: NSCache<NSString, NSData> = {
        let cache = NSCache<NSString, NSData>()
        cache.totalCostLimit = 48 * 1024 * 1024
        return cache
    }()

    public init(directory: URL, limits: Limits = .standard) {
        self.directory = directory
        self.limits = limits
    }

    /// 命中就交出文件 URL,并把它记作「刚用过」;没有就是 nil。
    public func url(for key: Key) -> URL? {
        let url = location(of: key)
        guard files.fileExists(atPath: url.path) else { return nil }
        try? files.setAttributes([.modificationDate: Date()], ofItemAtPath: url.path)
        return url
    }

    /// 命中就读出字节(图片先看内存热区);没有是 nil。
    public func data(for key: Key) -> Data? {
        if key.shelf == .images, let warm = hot.object(forKey: key.name as NSString) { return warm as Data }
        guard let url = url(for: key), let data = try? Data(contentsOf: url) else { return nil }
        remember(data, for: key)
        return data
    }

    /// 存一份字节,交回它的文件 URL;随后把这个架子裁到上限以内(刚写的这份不会被裁掉,哪怕它自己就超过上限 ——
    /// 调用方马上要用它)。
    @discardableResult
    public func store(_ data: Data, for key: Key) throws -> URL {
        let url = location(of: key)
        try files.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try data.write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        remember(data, for: key)
        trim(key.shelf, keeping: url)
        return url
    }

    /// 两个架子各自的占用。
    public func usage() -> Usage {
        Usage(images: entries(on: .images).reduce(0) { $0 + $1.size },
              media: entries(on: .media).reduce(0) { $0 + $1.size })
    }

    /// 两个架子都裁到上限以内(启动时调一次:上限变小、或上一次写到一半被杀掉时收尾)。
    public func trimAll() {
        for shelf in Shelf.allCases { trim(shelf, keeping: nil) }
    }

    /// 全部清空(「清除缓存」、退出登录),内存热区一起。
    public func removeAll() {
        hot.removeAllObjects()
        try? files.removeItem(at: directory)
    }

    // MARK: - 内部

    private struct Entry {
        let url: URL
        let size: Int
        let lastUsed: Date
    }

    private func remember(_ data: Data, for key: Key) {
        guard key.shelf == .images else { return }
        hot.setObject(data as NSData, forKey: key.name as NSString, cost: data.count)
    }

    private func location(of key: Key) -> URL {
        directory.appending(path: key.shelf.rawValue, directoryHint: .isDirectory).appending(path: key.name)
    }

    private func entries(on shelf: Shelf) -> [Entry] {
        let folder = directory.appending(path: shelf.rawValue, directoryHint: .isDirectory)
        let keys: [URLResourceKey] = [.fileSizeKey, .contentModificationDateKey, .isRegularFileKey]
        guard let urls = try? files.contentsOfDirectory(at: folder, includingPropertiesForKeys: keys) else { return [] }
        return urls.compactMap { url in
            guard let values = try? url.resourceValues(forKeys: Set(keys)), values.isRegularFile == true else { return nil }
            return Entry(url: url, size: values.fileSize ?? 0, lastUsed: values.contentModificationDate ?? .distantPast)
        }
    }

    /// 超出上限就从最久没用过的删起,直到回到上限以内。
    private func trim(_ shelf: Shelf, keeping kept: URL?) {
        let limit = limits.bytes(for: shelf)
        var entries = entries(on: shelf)
        var total = entries.reduce(0) { $0 + $1.size }
        guard total > limit else { return }
        entries.sort { $0.lastUsed < $1.lastUsed }
        for entry in entries where total > limit {
            if entry.url.standardizedFileURL == kept?.standardizedFileURL { continue }
            if (try? files.removeItem(at: entry.url)) != nil {
                total -= entry.size
                hot.removeObject(forKey: entry.url.lastPathComponent as NSString)
            }
        }
    }
}
