import Foundation

/// 用户填的服务器地址 → 一个能用的根地址。
///
/// - 没写协议的:本机、局域网地址补 `http://`(桌面版后端就是 `http://127.0.0.1:8800`),其余补 `https://`;
/// - 去掉末尾的 `/` 和多写的 `/api`(网页端 `ServerPicker` 收的也是根地址,接口路径自己带 `/api`)。
public struct ServerAddress: Hashable, Sendable, Codable {
    public let url: URL

    public init?(_ input: String) {
        var text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return nil }
        if !text.contains("://") {
            text = (Self.isLocal(text) ? "http://" : "https://") + text
        }
        while text.hasSuffix("/") { text.removeLast() }
        if text.hasSuffix("/api") { text.removeLast(4) }
        guard let url = URL(string: text), let scheme = url.scheme, ["http", "https"].contains(scheme), url.host() != nil else {
            return nil
        }
        self.url = url
    }

    /// 给人看的那一串:去掉协议。
    public var display: String {
        url.absoluteString.replacingOccurrences(of: #"^https?://"#, with: "", options: .regularExpression)
    }

    private static func isLocal(_ text: String) -> Bool {
        let host = text.split(separator: "/").first.map(String.init)?.split(separator: ":").first.map(String.init) ?? ""
        if ["localhost", "127.0.0.1", "[::1]"].contains(host) || host.hasSuffix(".local") { return true }
        let parts = host.split(separator: ".").compactMap { Int($0) }
        guard parts.count == 4 else { return false }
        return parts[0] == 10 || (parts[0] == 192 && parts[1] == 168) || (parts[0] == 172 && (16...31).contains(parts[1]))
    }
}
