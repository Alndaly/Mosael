import Foundation

/// 一个连接的本地缓存(ADR 0120):`Library/Caches/Mosael/<CacheScope.directoryName>/` 这一个目录。
///
/// 跟着 `Connection` 走(一次登录一份),各 Store 经 `connection.cache` 拿到它,不关心底下是直连还是通道。
/// 第一步只有不可变字节(`bytes`);列表快照(第二步)也落在这个目录下。
///
/// 放在 `Caches` 下:不进 iCloud 备份,系统空间紧张时可整体回收 —— 缓存丢了只是慢一次,不是错。
public final class LocalCache: Sendable {
    /// 所有连接的缓存都在这一个根目录下。
    public static let defaultRoot: URL = URL.cachesDirectory.appending(path: "Mosael", directoryHint: .isDirectory)

    public let directory: URL
    public let bytes: ByteStore

    public init(scope: CacheScope, root: URL = LocalCache.defaultRoot, limits: ByteStore.Limits = .standard) {
        directory = root.appending(path: scope.directoryName, directoryHint: .isDirectory)
        bytes = ByteStore(directory: directory.appending(path: "bytes", directoryHint: .isDirectory), limits: limits)
    }

    /// 占用,给「我的 → 清除缓存」显示。
    public func usage() async -> ByteStore.Usage {
        await bytes.usage()
    }

    /// 清空这个连接的缓存(「清除缓存」;退出登录、换了电脑时整份删掉)。
    public func clear() async {
        await bytes.removeAll()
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
