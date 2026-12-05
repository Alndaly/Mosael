import Foundation

/// 一个连接的本地缓存(ADR 0120):`Library/Caches/Mosael/<CacheScope.directoryName>/` 这一个目录。
///
/// 跟着 `Connection` 走(一次登录一份),各 Store 经 `connection.cache` 拿到它,不关心底下是直连还是通道。
/// 里面两样:不可变字节(`bytes/`,见 `ByteStore`)与列表快照(`snapshots/`,见 `SnapshotStore`)。
///
/// 放在 `Caches` 下:不进 iCloud 备份,系统空间紧张时可整体回收 —— 缓存丢了只是慢一次,不是错。
public final class LocalCache: Sendable {
    /// 所有连接的缓存都在这一个根目录下。
    public static let defaultRoot: URL = URL.cachesDirectory.appending(path: "Mosael", directoryHint: .isDirectory)

    /// 占用(字节数),给「我的 → 清除缓存」分三项显示。
    public struct Usage: Sendable, Equatable {
        public let images: Int
        public let media: Int
        public let lists: Int

        public var total: Int { images + media + lists }
    }

    public let directory: URL
    public let bytes: ByteStore
    public let snapshots: SnapshotStore

    public init(scope: CacheScope, root: URL = LocalCache.defaultRoot, limits: ByteStore.Limits = .standard,
                formatVersion: String = SnapshotStore.buildIdentity) {
        directory = root.appending(path: scope.directoryName, directoryHint: .isDirectory)
        bytes = ByteStore(directory: directory.appending(path: "bytes", directoryHint: .isDirectory), limits: limits)
        snapshots = SnapshotStore(directory: directory.appending(path: "snapshots", directoryHint: .isDirectory),
                                  formatVersion: formatVersion)
    }

    public func usage() async -> Usage {
        let bytes = await bytes.usage()
        return Usage(images: bytes.images, media: bytes.media, lists: await snapshots.usage())
    }

    /// 清空这个连接的缓存(「清除缓存」;退出登录、换了电脑时整份删掉)。
    public func clear() async {
        await bytes.removeAll()
        await snapshots.removeAll()
        try? FileManager.default.removeItem(at: directory)
    }

    /// 启动时收尾:根目录下不属于 `kept` 的目录都删掉(退出时正赶上 App 被杀、或删到一半的残留),
    /// `kept` 自己裁到上限以内。没登录时 `kept` 为 nil,整个根目录清空。
    public static func prune(keeping kept: LocalCache?, root: URL = LocalCache.defaultRoot) async {
        let files = FileManager.default
        let children = (try? files.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)) ?? []
        for child in children where child.lastPathComponent != kept?.directory.lastPathComponent {
            try? files.removeItem(at: child)
        }
        await kept?.bytes.trimAll()
    }
}
