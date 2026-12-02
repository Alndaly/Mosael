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

/// 一次登录期间的连接:生成的客户端,和取原始字节(缩略图、预览)的那一个口。**各功能只认它**,不关心底下是直连还是通道。
///
/// 通道连接是有状态的(握过手、计数器在走),所以一个会话只建一份,由 `SessionStore` 持有。
public final class Connection: Sendable {
    public let route: Route
    public let client: Client
    private let channel: HostChannel?
    private let urlSession: URLSession

    public init(route: Route, urlSession: URLSession = .shared) {
        self.route = route
        self.urlSession = urlSession
        let configuration = Configuration(dateTranscoder: ServerDateTranscoder())
        switch route {
        case let .server(server, token):
            channel = nil
            client = Client(serverURL: server.url, configuration: configuration,
                            transport: URLSessionTransport(configuration: .init(session: urlSession)),
                            middlewares: [HeadersMiddleware(token: token)])
        case let .host(link):
            let channel = HostChannel(link: link, urlSession: urlSession)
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

    /// 连电脑时此刻走的是哪条路;直连服务器、或通道还没连上是 nil。
    public func via() async -> HostChannel.Via? {
        await channel?.via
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
            return reply.body
        }
    }

    public func close() async {
        await channel?.close()
    }
}
