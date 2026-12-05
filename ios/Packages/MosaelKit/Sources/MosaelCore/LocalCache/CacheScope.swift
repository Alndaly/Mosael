import CryptoKit
import Foundation

/// 一份本地缓存属于谁(ADR 0120 §3):换一台电脑、换一个账号,看到的永远是那一边自己的缓存。
///
/// - 直连服务器:规范化后的服务器地址 + 用户名(同一台服务器上用户名唯一);
/// - 连电脑:电脑的公钥(通道的身份就是它,和这部手机用哪个 Cloud 账号无关)。
public enum CacheScope: Sendable, Equatable {
    case server(ServerAddress, username: String)
    case host(publicKey: String)

    /// 已登录的会话属于哪一份缓存。
    public init(session: StoredSession) {
        switch session.route {
        case let .server(server, _): self = .server(server, username: session.username)
        case let .host(link): self = .host(publicKey: link.hostPublicKey)
        }
    }

    /// 缓存根目录下这一份的目录名:身份的 SHA-256 取前 16 位十六进制。
    /// 不直接用地址 / 用户名做目录名 —— 既避开文件名里的特殊字符,也不把账号写在文件系统上。
    public var directoryName: String {
        let identity = switch self {
        case let .server(server, username): "server\n\(server.url.absoluteString)\n\(username)"
        case let .host(publicKey): "host\n\(publicKey)"
        }
        let digest = SHA256.hash(data: Data(identity.utf8))
        return digest.prefix(8).map { String(format: "%02x", $0) }.joined()
    }
}
