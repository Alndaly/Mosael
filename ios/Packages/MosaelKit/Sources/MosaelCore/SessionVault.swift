import Foundation
import Security

/// 登录换来的会话:服务器、bearer token、登录的人。**只存 token,不存密码**(和 Chrome 扩展同一条,ADR 0114 §1)。
public struct StoredSession: Codable, Sendable, Equatable {
    public let server: ServerAddress
    public let token: String
    public let username: String
    public let displayName: String

    public init(server: ServerAddress, token: String, username: String, displayName: String) {
        self.server = server
        self.token = token
        self.username = username
        self.displayName = displayName
    }
}

/// 会话存哪儿。App 里是 Keychain;测试里换成内存。
public protocol SessionVault: Sendable {
    func load() -> StoredSession?
    func save(_ session: StoredSession) throws
    func clear()
}

/// Keychain 里的一条通用密码:整份会话 JSON,仅本机、解锁后可读(不跟 iCloud 钥匙串同步)。
public struct KeychainSessionVault: SessionVault {
    private let service: String
    private let account = "session"

    public init(service: String = "dev.mosael.ios.session") {
        self.service = service
    }

    public func load() -> StoredSession? {
        var query = base
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess, let data = item as? Data else { return nil }
        return try? JSONDecoder().decode(StoredSession.self, from: data)
    }

    public func save(_ session: StoredSession) throws {
        let data = try JSONEncoder().encode(session)
        SecItemDelete(base as CFDictionary)
        var item = base
        item[kSecValueData as String] = data
        item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(item as CFDictionary, nil)
        guard status == errSecSuccess else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(status)) }
    }

    public func clear() {
        SecItemDelete(base as CFDictionary)
    }

    private var base: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: account]
    }
}

/// 测试用:只在内存里。
public final class MemorySessionVault: SessionVault, @unchecked Sendable {
    private let lock = NSLock()
    private var stored: StoredSession?

    public init(_ session: StoredSession? = nil) {
        stored = session
    }

    public func load() -> StoredSession? { lock.withLock { stored } }
    public func save(_ session: StoredSession) throws { lock.withLock { stored = session } }
    public func clear() { lock.withLock { stored = nil } }
}
