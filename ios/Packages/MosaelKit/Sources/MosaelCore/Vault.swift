import Foundation
import Security

/// 跨启动留着的一份东西(登录换来的会话、Cloud 登录)存哪儿。App 里是 Keychain;测试里换成内存。
public protocol Vault<Value>: Sendable {
    associatedtype Value: Codable & Sendable

    func load() -> Value?
    func save(_ value: Value) throws
    func clear()
}

/// Keychain 里的一条通用密码:整份值的 JSON,仅本机、解锁后可读(不跟 iCloud 钥匙串同步)。一份值占一个 `account`。
public struct KeychainVault<Value: Codable & Sendable>: Vault {
    private let service: String
    private let account: String

    public init(account: String, service: String = "dev.mosael.ios.session") {
        self.account = account
        self.service = service
    }

    public func load() -> Value? {
        var query = base
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess, let data = item as? Data else { return nil }
        return try? JSONDecoder().decode(Value.self, from: data)
    }

    public func save(_ value: Value) throws {
        let data = try JSONEncoder().encode(value)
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
public final class MemoryVault<Value: Codable & Sendable>: Vault, @unchecked Sendable {
    private let lock = NSLock()
    private var stored: Value?

    public init(_ value: Value? = nil) {
        stored = value
    }

    public func load() -> Value? { lock.withLock { stored } }
    public func save(_ value: Value) throws { lock.withLock { stored = value } }
    public func clear() { lock.withLock { stored = nil } }
}
