import Foundation
import HTTPTypes
import MosaelAPI
import OpenAPIRuntime
import OpenAPIURLSession

/// 一台服务器的客户端:生成的 `Client`,配上后端的时间读法、bearer token 和界面语言。
public enum MosaelClient {
    public static func make(server: ServerAddress, token: String? = nil, session: URLSession = .shared) -> Client {
        Client(
            serverURL: server.url,
            configuration: Configuration(dateTranscoder: ServerDateTranscoder()),
            transport: URLSessionTransport(configuration: .init(session: session)),
            middlewares: [HeadersMiddleware(token: token)]
        )
    }
}

/// 每个请求带上 `Authorization: Bearer …`(登录之后)和 `Accept-Language`(后端按它说失败原因、目录名,
/// 和网页端同一条:中文界面读到中文)。
struct HeadersMiddleware: ClientMiddleware {
    let token: String?

    func intercept(
        _ request: HTTPRequest,
        body: HTTPBody?,
        baseURL: URL,
        operationID: String,
        next: @Sendable (HTTPRequest, HTTPBody?, URL) async throws -> (HTTPResponse, HTTPBody?)
    ) async throws -> (HTTPResponse, HTTPBody?) {
        var request = request
        if let token {
            request.headerFields[.authorization] = "Bearer \(token)"
        }
        request.headerFields[.acceptLanguage] = Locale.preferredLanguages.first?.hasPrefix("zh") == true ? "zh-CN" : "en-US"
        return try await next(request, body, baseURL)
    }
}
