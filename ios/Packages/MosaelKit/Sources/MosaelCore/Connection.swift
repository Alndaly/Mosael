import Foundation
import MosaelAPI
import OpenAPIRuntime
import OpenAPIURLSession

/// 请求往哪儿去(随会话存):
/// - `server`:直连一台服务器(团队服务器;模拟器里的本机桌面版),带登录换来的 bearer 令牌;
/// - `host`:连自己的电脑(ADR 0115):同一 Wi‑Fi 直连,别处经 MosaelCloud 中转;身份是端到端加密通道本身,没有 bearer 令牌。
public enum Route: Codable, Sendable, Equatable {
    case server(ServerAddress, token: String)
    case host(HostChannel.Link)

    public var isHost: Bool {
        if case .host = self { true } else { false }
    }

    /// 给人看的「连着哪儿」。
    public var display: String {
        switch self {
        case let .server(server, _): server.display
        case let .host(link): link.hostName
        }
    }
}

/// 一次登录期间的连接:生成的客户端,取原始字节(缩略图、预览)的那一个口,和这个连接自己的本地缓存。
/// **各功能只认它**,不关心底下是直连还是通道。
///
/// 通道连接是有状态的(握过手、计数器在走),所以一个会话只建一份,由 `SessionStore` 持有。
/// `cache` 只是跟着连接走(一次登录一份、按连接隔离,ADR 0120 §3);连接自己不读不写它。
public final class Connection: Sendable {
    public let route: Route
    public let client: Client
    public let cache: LocalCache
    private let channel: HostChannel?
    private let urlSession: URLSession

    public init(route: Route, cache: LocalCache, urlSession: URLSession = .mosael) {
        self.route = route
        self.cache = cache
        self.urlSession = urlSession
        let configuration = Configuration(dateTranscoder: ServerDateTranscoder())
        switch route {
        case let .server(server, token):
            channel = nil
            client = Client(serverURL: server.url, configuration: configuration,
                            transport: URLSessionTransport(configuration: .init(session: urlSession)),
                            middlewares: [HeadersMiddleware(token: token)])
        case let .host(link):
            let channel = HostChannel(link: link, urlSession: urlSession,
                                      preference: HostChannel.savedTransportPreference(for: link.hostPublicKey))
            self.channel = channel
            //: 通道里的请求只认路径;这个根地址只是给生成的客户端拼路径用,不会被真的访问。
            client = Client(serverURL: URL(string: "https://remote.mosael.invalid")!, configuration: configuration,
                            transport: HostTransport(channel: channel), middlewares: [HeadersMiddleware(token: nil)])
        }
    }

    /// 第一次连电脑时用:握手。经中转的,电脑上点「允许」前 `onPairing` 报出配对码;扫码添加的带上二维码里的口令。
    /// 直连服务器什么都不做。
    public func pair(secret: String? = nil, onPairing: (@Sendable (String) -> Void)? = nil) async throws {
        try await channel?.connect(pairSecret: secret, onPairing: onPairing)
    }

    /// App 回到前台时调:连电脑的通道探一下还在不在,断了就拆掉,下一条请求重新连(直连服务器什么都不做)。
    public func revalidate() async {
        await channel?.checkAlive()
    }

    /// 连电脑时此刻走的是哪条路;直连服务器、或通道还没连上是 nil。
    public func via() async -> HostChannel.Via? {
        await channel?.via
    }

    /// 手动连接方式;直连服务器没有这一层。
    public func transportPreference() async -> HostChannel.TransportPreference? {
        await channel?.transportPreference
    }

    /// 切到另一条路并立刻握手;失败时 `HostChannel` 会回到原来的方式。
    public func setTransportPreference(_ preference: HostChannel.TransportPreference) async throws {
        guard let channel else { return }
        try await channel.setTransportPreference(preference)
    }

    /// GET 一条接口、交回原始字节(素材的缩略图 / 预览)。
    public func data(path: String) async throws -> Data {
        switch route {
        case let .server(server, token):
            var request = URLRequest(url: server.url.appending(path: path))
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            let (data, response) = try await urlSession.data(for: request)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            guard status == 200 else { throw MosaelError.server(status, detail: nil) }
            return data
        case .host:
            let reply = try await channel!.send(method: "GET", path: "/" + path, headers: [], body: nil)
            guard reply.status == 200 else { throw MosaelError.server(reply.status, detail: nil) }
            return try await reply.collect()
        }
    }

    /// GET 一条 SSE 接口(智能体回复的逐字流),一个个交回事件的 `data`。直连服务器和连电脑都是真的流式:
    /// 每来一帧交一帧;不再读了(流被丢下)就断开 —— 连电脑的会让电脑停掉那条请求。
    public func events(path: String) async throws -> AsyncThrowingStream<Data, Error> {
        let lines: AsyncThrowingStream<String, Error>
        switch route {
        case let .server(server, token):
            var request = URLRequest(url: server.url.appending(path: path))
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
            let (bytes, response) = try await urlSession.bytes(for: request)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            guard status == 200 else { throw MosaelError.server(status, detail: nil) }
            lines = Self.relay(bytes.lines)
        case .host:
            let reply = try await channel!.send(method: "GET", path: "/" + path, headers: [("accept", "text/event-stream")], body: nil)
            guard reply.status == 200 else { throw MosaelError.server(reply.status, detail: nil) }
            lines = Self.lines(of: reply.body)
        }
        return Self.relay(lines.compactMap(Self.payload(of:)))
    }

    /// SSE 的一行 → 事件的 `data`。后端每个事件只有一行 `data: {json}`;注释行、空行(事件之间的分隔)不要。
    static func payload(of line: String) -> Data? {
        line.hasPrefix("data:") ? Data(line.dropFirst(5).drop(while: { $0 == " " }).utf8) : nil
    }

    /// 字节块 → 一行一行(块的边界不一定落在换行上,半行留着等下一块)。
    static func lines(of chunks: AsyncThrowingStream<Data, Error>) -> AsyncThrowingStream<String, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                var buffer = Data()
                do {
                    for try await chunk in chunks {
                        buffer.append(chunk)
                        while let newline = buffer.firstIndex(of: UInt8(ascii: "\n")) {
                            let line = buffer[buffer.startIndex..<newline]
                            buffer.removeSubrange(buffer.startIndex...newline)
                            continuation.yield(String(decoding: line, as: UTF8.self).trimmingCharacters(in: .init(charactersIn: "\r")))
                        }
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    /// 任意异步序列 → 一条能被丢下的流:读的一方走了就取消底下的读取(连电脑的因此会通知电脑停掉请求)。
    private static func relay<S: AsyncSequence & Sendable>(_ source: S) -> AsyncThrowingStream<S.Element, Error>
    where S.Element: Sendable {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    for try await element in source { continuation.yield(element) }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    public func close() async {
        await channel?.close()
    }
}
