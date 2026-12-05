import Foundation
import Testing
@testable import MosaelCore

/// 每个测试一个临时根目录,跑完删掉。
private func temporaryRoot() -> URL {
    FileManager.default.temporaryDirectory.appending(path: "mosael-cache-tests-\(UUID().uuidString)", directoryHint: .isDirectory)
}

private func bytes(_ count: Int, _ fill: UInt8 = 1) -> Data {
    Data(repeating: fill, count: count)
}

@Suite("缓存归属:一个连接一个目录(ADR 0120 §3)")
struct CacheScopeTests {
    private let server = ServerAddress("team.example.com")!

    @Test func sameIdentitySameDirectory() {
        #expect(CacheScope.server(server, username: "ana").directoryName
            == CacheScope.server(ServerAddress("https://team.example.com/api")!, username: "ana").directoryName)
        #expect(CacheScope.host(publicKey: "pk").directoryName == CacheScope.host(publicKey: "pk").directoryName)
    }

    @Test func differentAccountOrHostDifferentDirectory() {
        let names: Set = [
            CacheScope.server(server, username: "ana").directoryName,
            CacheScope.server(server, username: "bo").directoryName,
            CacheScope.server(ServerAddress("other.example.com")!, username: "ana").directoryName,
            CacheScope.host(publicKey: "pk-1").directoryName,
            CacheScope.host(publicKey: "pk-2").directoryName,
        ]
        #expect(names.count == 5)
    }

    @Test func directoryNameIsSixteenHex() {
        let name = CacheScope.host(publicKey: "pk").directoryName
        #expect(name.count == 16)
        #expect(name.allSatisfy { $0.isHexDigit })
    }

    @Test func sessionMapsToItsScope() {
        let session = StoredSession(route: .server(server, token: "t-1"), username: "ana", displayName: "Ana")
        let relogin = StoredSession(route: .server(server, token: "t-2"), username: "ana", displayName: "Ana")
        //: 同一个人重新登录(令牌换了)还是同一份缓存。
        #expect(CacheScope(session: session) == CacheScope(session: relogin))
    }
}

@Suite("不可变字节:命中、按架子淘汰、清空")
struct ByteStoreTests {
    @Test func missThenHit() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ByteStore(directory: root, limits: .standard)
        let key = ByteStore.Key(shelf: .media, name: "a-proxy.mp4")

        #expect(await store.url(for: key) == nil)
        #expect(await store.data(for: key) == nil)

        let url = try await store.store(bytes(8), for: key)
        #expect(url.lastPathComponent == "a-proxy.mp4")
        #expect(await store.url(for: key) == url)
        #expect(await store.data(for: key) == bytes(8))
    }

    @Test func usageIsPerShelf() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ByteStore(directory: root, limits: .standard)
        try await store.store(bytes(10), for: .init(shelf: .images, name: "a-thumbnail"))
        try await store.store(bytes(25), for: .init(shelf: .media, name: "a-file.mov"))

        let usage = await store.usage()
        #expect(usage == ByteStore.Usage(images: 10, media: 25))
        #expect(usage.total == 35)
    }

    @Test func evictsLeastRecentlyUsedOnTheSameShelfOnly() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ByteStore(directory: root, limits: .init(images: 30, media: 30))
        let a = ByteStore.Key(shelf: .images, name: "a-thumbnail")
        let b = ByteStore.Key(shelf: .images, name: "b-thumbnail")
        let c = ByteStore.Key(shelf: .images, name: "c-thumbnail")
        let d = ByteStore.Key(shelf: .images, name: "d-thumbnail")
        let video = ByteStore.Key(shelf: .media, name: "v-proxy.mp4")

        try await store.store(bytes(20), for: video)
        for key in [a, b, c] {
            try await store.store(bytes(10), for: key)
            try await Task.sleep(for: .milliseconds(20))
        }
        _ = await store.url(for: a) //: a 刚用过,b 成了最久没用的
        try await Task.sleep(for: .milliseconds(20))
        try await store.store(bytes(10), for: d)

        #expect(await store.url(for: b) == nil)
        #expect(await store.data(for: b) == nil) //: 内存热区也跟着淘汰
        for key in [a, c, d] { #expect(await store.url(for: key) != nil) }
        #expect(await store.url(for: video) != nil) //: 图片架的淘汰不碰媒体架
    }

    @Test func justStoredFileSurvivesEvenAboveTheLimit() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ByteStore(directory: root, limits: .init(images: 30, media: 30))
        let small = ByteStore.Key(shelf: .media, name: "s-proxy.mp4")
        let huge = ByteStore.Key(shelf: .media, name: "h-file.mov")
        try await store.store(bytes(10), for: small)
        try await Task.sleep(for: .milliseconds(20))
        try await store.store(bytes(50), for: huge)

        #expect(await store.url(for: huge) != nil) //: 播放器马上要读它
        #expect(await store.url(for: small) == nil)
    }

    @Test func removeAllEmptiesDiskAndMemory() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ByteStore(directory: root, limits: .standard)
        let image = ByteStore.Key(shelf: .images, name: "a-preview")
        try await store.store(bytes(10), for: image)
        #expect(await store.data(for: image) != nil)

        await store.removeAll()

        #expect(await store.data(for: image) == nil)
        #expect(await store.usage().total == 0)
        #expect(!FileManager.default.fileExists(atPath: root.path))
    }
}

@Suite("连接的缓存目录:清空与启动时收尾")
struct LocalCacheTests {
    @Test func cachesOfDifferentConnectionsAreIsolated() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let mine = LocalCache(scope: .host(publicKey: "pk-1"), root: root)
        let theirs = LocalCache(scope: .host(publicKey: "pk-2"), root: root)
        let key = ByteStore.Key(shelf: .images, name: "a-thumbnail")
        try await mine.bytes.store(bytes(10), for: key)

        #expect(await theirs.bytes.data(for: key) == nil)
        #expect(await mine.usage().images == 10)
    }

    @Test func clearRemovesTheWholeDirectory() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let cache = LocalCache(scope: .host(publicKey: "pk"), root: root)
        try await cache.bytes.store(bytes(10), for: .init(shelf: .media, name: "a-proxy.mp4"))

        await cache.clear()

        #expect(!FileManager.default.fileExists(atPath: cache.directory.path))
        #expect(await cache.usage().total == 0)
    }

    @Test func pruneKeepsOnlyTheCurrentConnection() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let kept = LocalCache(scope: .host(publicKey: "current"), root: root)
        let stale = LocalCache(scope: .host(publicKey: "forgotten"), root: root)
        let key = ByteStore.Key(shelf: .images, name: "a-thumbnail")
        try await kept.bytes.store(bytes(10), for: key)
        try await stale.bytes.store(bytes(10), for: key)

        await LocalCache.prune(keeping: kept, root: root)

        #expect(FileManager.default.fileExists(atPath: kept.directory.path))
        #expect(!FileManager.default.fileExists(atPath: stale.directory.path))
    }

    @Test func pruneWithoutSessionEmptiesTheRoot() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let stale = LocalCache(scope: .host(publicKey: "forgotten"), root: root)
        try await stale.bytes.store(bytes(10), for: .init(shelf: .images, name: "a-thumbnail"))

        await LocalCache.prune(keeping: nil, root: root)

        let left = (try? FileManager.default.contentsOfDirectory(atPath: root.path)) ?? []
        #expect(left.isEmpty)
    }
}

// MARK: - 素材字节经连接取、落盘(ADR 0120 第一步的验收:冷启动后不再重取)

/// 假的服务器:按路径回字节或状态码,并记下每条请求。
private final class StubServer: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var responses: [String: (status: Int, body: Data)] = [:]
    nonisolated(unsafe) static var requested: [String] = []
    static let lock = NSLock()

    static func reset(_ table: [String: (Int, Data)]) {
        lock.withLock {
            responses = table.mapValues { (status: $0.0, body: $0.1) }
            requested = []
        }
    }

    static func hits(_ path: String) -> Int {
        lock.withLock { requested.filter { $0 == path }.count }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let path = request.url!.path
        let reply = Self.lock.withLock {
            Self.requested.append(path)
            return Self.responses[path] ?? (status: 404, body: Data())
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: reply.status, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: reply.body)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}

@Suite("素材字节:冷启动后从磁盘取,不再经连接重取", .serialized)
struct AssetBytesTests {
    private static let session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubServer.self]
        return URLSession(configuration: configuration)
    }()

    /// 一次「启动」:新的连接、新的缓存对象、新的 `AssetBytes`,只有磁盘上的目录是同一个。
    private func launch(root: URL) -> (Connection, AssetBytes) {
        let server = ServerAddress("http://127.0.0.1:9")!
        let cache = LocalCache(scope: .server(server, username: "ana"), root: root)
        return (Connection(route: .server(server, token: "t"), cache: cache, urlSession: Self.session), AssetBytes())
    }

    @Test func thumbnailIsFetchedOnceAcrossLaunches() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        StubServer.reset(["/api/assets/a1/thumbnail": (200, bytes(12, 7))])

        let (first, firstAssets) = launch(root: root)
        #expect(try await firstAssets.data(connection: first, assetID: "a1", variant: .thumbnail) == bytes(12, 7))
        let (second, secondAssets) = launch(root: root)
        #expect(try await secondAssets.data(connection: second, assetID: "a1", variant: .thumbnail) == bytes(12, 7))

        #expect(StubServer.hits("/api/assets/a1/thumbnail") == 1)
    }

    @Test func failuresAreNotRemembered() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        StubServer.reset([:])
        let (connection, assets) = launch(root: root)

        await #expect(throws: MosaelError.self) {
            _ = try await assets.data(connection: connection, assetID: "a2", variant: .preview)
        }
        StubServer.reset(["/api/assets/a2/preview": (200, bytes(5))])
        #expect(try await assets.data(connection: connection, assetID: "a2", variant: .preview) == bytes(5))
    }

    @Test func playsTheOriginalUntilTheProxyExistsThenThePlayerGetsTheProxy() async throws {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let detail = AssetDetail(id: "v1", kind: .video, name: "clip", filename: "clip.MOV", width: 1920, height: 1080)
        StubServer.reset(["/api/assets/v1/file": (200, bytes(30, 3))])
        let (connection, assets) = launch(root: root)

        let original = try await assets.mediaFile(connection: connection, assetID: "v1", detail: detail)
        #expect(original.lastPathComponent == "v1-file.mov")
        #expect(original.path.hasPrefix(connection.cache.directory.path)) //: 播放器读的就是缓存文件,不另写 tmp/
        #expect(try Data(contentsOf: original) == bytes(30, 3))

        StubServer.reset(["/api/assets/v1/proxy": (200, bytes(20, 4))])
        let proxy = try await assets.mediaFile(connection: connection, assetID: "v1", detail: detail)
        #expect(proxy.lastPathComponent == "v1-proxy.mp4")

        let (relaunched, relaunchedAssets) = launch(root: root)
        _ = try await relaunchedAssets.mediaFile(connection: relaunched, assetID: "v1", detail: detail)
        #expect(StubServer.hits("/api/assets/v1/proxy") == 1)
    }
}
