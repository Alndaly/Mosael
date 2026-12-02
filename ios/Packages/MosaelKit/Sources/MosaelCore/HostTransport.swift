import Foundation
import HTTPTypes
import OpenAPIRuntime

/// 生成的客户端经远程通道发请求(ADR 0115 §4 的接缝):实现 swift-openapi-runtime 的 `ClientTransport`,
/// 上层的 Store、生成的 `Client` 一行不改 —— 直连服务器用 `URLSessionTransport`,连自己的电脑用它。
struct HostTransport: ClientTransport {
    let channel: HostChannel
    /// 请求体最多收这么多(相册里的一段视频);再大的走不了中转,等局域网直连(ADR 0115 第 3 步)。
    static let maxBody = 512 * 1024 * 1024

    func send(_ request: HTTPRequest, body: HTTPBody?, baseURL: URL, operationID: String) async throws -> (HTTPResponse, HTTPBody?) {
        let data: Data? = if let body { try await Data(collecting: body, upTo: Self.maxBody) } else { nil }
        let headers = request.headerFields.map { ($0.name.canonicalName, $0.value) }
        let reply = try await channel.send(method: request.method.rawValue, path: request.path ?? "/", headers: headers, body: data)
        var fields = HTTPFields()
        for (name, value) in reply.headers {
            if let field = HTTPField.Name(name) { fields.append(HTTPField(name: field, value: value)) }
        }
        //: 响应体原样往上流(SSE 一帧一帧到);JSON 这类短响应由生成的客户端自己收齐。
        let body = HTTPBody(reply.body.map { ArraySlice($0) }, length: .unknown, iterationBehavior: .single)
        return (HTTPResponse(status: .init(code: reply.status), headerFields: fields), body)
    }
}
