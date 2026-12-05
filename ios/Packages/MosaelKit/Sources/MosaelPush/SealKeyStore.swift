import CryptoKit
import Foundation
import Security

/// 拆通知用的那把钥匙存哪儿:App 连上电脑时算好写进来,通知扩展只读它(ADR 0121 §1)。
///
/// App 和扩展是两个进程,钥匙放在共用的钥匙串访问组里(App Group 的 id 也是一个钥匙串访问组,不用另开权限)。
/// 只存算好的那把对称钥匙 —— 设备私钥不进扩展。仅本机、首次解锁后可读:锁着屏收到通知也要能拆。
public protocol SealKeyStore: Sendable {
    func load() -> SymmetricKey?
    func save(_ key: SymmetricKey) throws
    func clear()
}

public struct KeychainSealKeyStore: SealKeyStore {
    /// App 与扩展共用的 App Group,同时是钥匙串访问组。
    public static let accessGroup = "group.dev.mosael.ios"
    private let service = "dev.mosael.ios.push-seal"
    private let account = "seal-key"
    private let accessGroup: String?

    /// `accessGroup` 为 nil 时用进程自己的默认访问组(单元测试里没有 App Group 权限)。
    public init(accessGroup: String? = KeychainSealKeyStore.accessGroup) {
        self.accessGroup = accessGroup
    }

    public func load() -> SymmetricKey? {
        var query = base
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess, let data = item as? Data, data.count == 32
        else { return nil }
        return SymmetricKey(data: data)
    }

    public func save(_ key: SymmetricKey) throws {
        SecItemDelete(base as CFDictionary)
        var item = base
        item[kSecValueData as String] = key.withUnsafeBytes { Data($0) }
        item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(item as CFDictionary, nil)
        guard status == errSecSuccess else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(status)) }
    }

    public func clear() {
        SecItemDelete(base as CFDictionary)
    }

    private var base: [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        if let accessGroup { query[kSecAttrAccessGroup as String] = accessGroup }
        return query
    }
}

/// 测试用:只在内存里。
public final class MemorySealKeyStore: SealKeyStore, @unchecked Sendable {
    private let lock = NSLock()
    private var stored: SymmetricKey?

    public init(_ key: SymmetricKey? = nil) {
        stored = key
    }

    public func load() -> SymmetricKey? { lock.withLock { stored } }
    public func save(_ key: SymmetricKey) throws { lock.withLock { stored = key } }
    public func clear() { lock.withLock { stored = nil } }
}
