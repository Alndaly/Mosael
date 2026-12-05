import Foundation
import Testing

// 几个测试文件共用的小工具:临时目录、假字节、假服务器。

/// 每个测试一个临时根目录,跑完删掉。
func temporaryRoot() -> URL {
    FileManager.default.temporaryDirectory.appending(path: "mosael-cache-tests-\(UUID().uuidString)", directoryHint: .isDirectory)
}

func bytes(_ count: Int, _ fill: UInt8 = 1) -> Data {
    Data(repeating: fill, count: count)
}

/// 用假服务器的套件都挂在这下面(`extension StubServerSuites { @Suite struct … }`):它的应答表是全局的,
/// 套件之间默认并行,各自 `.serialized` 管不到别的套件 —— 两套同时改表,一套就会读到另一套的应答。
@Suite("用假服务器的套件一个个跑", .serialized)
enum StubServerSuites {}

/// 假的服务器:按路径回字节或状态码,并记下每条请求。`offline` 打开时每条请求都像断网一样失败。
final class StubServer: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var responses: [String: (status: Int, body: Data)] = [:]
    nonisolated(unsafe) static var requested: [String] = []
    nonisolated(unsafe) static var offline = false
    static let lock = NSLock()

    /// 只走这个假服务器的会话。
    static let session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubServer.self]
        return URLSession(configuration: configuration)
    }()

    static func reset(_ table: [String: (Int, Data)], offline: Bool = false) {
        lock.withLock {
            responses = table.mapValues { (status: $0.0, body: $0.1) }
            requested = []
            self.offline = offline
        }
    }

    static func hits(_ path: String) -> Int {
        lock.withLock { requested.filter { $0 == path }.count }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let path = request.url!.path
        let (reply, offline) = Self.lock.withLock {
            Self.requested.append(path)
            return (Self.responses[path] ?? (status: 404, body: Data()), Self.offline)
        }
        if offline {
            client?.urlProtocol(self, didFailWithError: URLError(.notConnectedToInternet))
            return
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: reply.status, httpVersion: nil,
                                       headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: reply.body)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
