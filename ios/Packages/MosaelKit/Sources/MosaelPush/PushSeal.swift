import CryptoKit
import Foundation

/// 通知详情的端到端封装(ADR 0121 §1):电脑封、Cloud 只转、这里拆。
///
/// 和后端 `remote_access/seal.py` 是同一种格式的两份实现,两边都跑 `contracts/push-seal-cases.json`:
///
///     seal_key = HKDF-SHA256(ikm = X25519(设备私钥, 主机公钥), salt = 空, info = "mosael/push-seal/v1", 32 字节)
///     密文     = base64url 无填充( nonce(12) ‖ ChaCha20-Poly1305(seal_key, nonce, 详情 JSON, aad = info) )
///
/// 不另交换密钥:两把 X25519 静态钥匙就是连那台电脑用的那两把,DH 两头算出同一份。
public enum PushSeal {
    static let info = Data("mosael/push-seal/v1".utf8)

    public enum Failure: Error, Equatable {
        case badKey
        case badText
    }

    /// 这部手机这次连接的私钥 × 那台电脑的主机公钥 → 拆通知用的那把钥匙(32 字节)。
    public static func key(devicePrivateKey: Data, hostPublicKey: Data) throws -> SymmetricKey {
        do {
            let local = try Curve25519.KeyAgreement.PrivateKey(rawRepresentation: devicePrivateKey)
            let remote = try Curve25519.KeyAgreement.PublicKey(rawRepresentation: hostPublicKey)
            let shared = try local.sharedSecretFromKeyAgreement(with: remote)
            return shared.hkdfDerivedSymmetricKey(using: SHA256.self, salt: Data(), sharedInfo: info, outputByteCount: 32)
        } catch {
            throw Failure.badKey
        }
    }

    /// 拆开一份密文。钥匙不对、被改过时抛错 —— 调用方退回明文层,不显示半截东西。
    public static func open(_ text: String, key: SymmetricKey) throws -> Data {
        guard let raw = Data(base64URL: text), raw.count > 12 + 16 else { throw Failure.badText }
        let box = try ChaChaPoly.SealedBox(combined: raw)
        return try ChaChaPoly.open(box, using: key, authenticating: info)
    }
}

extension Data {
    /// base64url(无填充)→ 字节。
    public init?(base64URL text: String) {
        var base64 = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        base64 += String(repeating: "=", count: (4 - base64.count % 4) % 4)
        self.init(base64Encoded: base64)
    }

    /// 字节 → base64url(无填充):设备公钥报给 Cloud 时用这个形状(和电脑、Cloud 一致)。
    public var base64URLString: String {
        base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}
