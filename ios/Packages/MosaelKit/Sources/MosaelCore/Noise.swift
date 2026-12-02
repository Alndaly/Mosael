import CryptoKit
import Foundation

/// Noise IK 的发起方(ADR 0115):`Noise_IK_25519_ChaChaPoly_SHA256`,prologue `mosael-remote/1`。
///
/// 和后端 `backend/app/core/noise.py` 逐条对应,两边都对 `backend/tests/fixtures/noise_ik_vector.json` 那组固定密钥的向量
/// (见 `NoiseTests`)。手机只当发起方:它从 Cloud 的主机目录知道主机公钥,第一条消息里亮出自己的公钥,
/// 主机认得(或在桌面上点了「允许」)才回第二条。
public enum Noise {
    public static let protocolName = Data("Noise_IK_25519_ChaChaPoly_SHA256".utf8)
    public static let prologue = Data("mosael-remote/1".utf8)
    public static let maxMessage = 65535
    public static let tagLength = 16
    public static let maxPlaintext = maxMessage - tagLength

    public enum Failure: Error, Equatable {
        case badKey
        case shortMessage
        case decrypt
        case tooLarge
    }

    /// 一对 X25519 密钥。私钥只在本机(Keychain,随会话存)。
    public struct KeyPair: Sendable, Equatable {
        public let privateKey: Data
        public var publicKey: Data { (try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: privateKey))?.publicKey.rawRepresentation ?? Data() }

        public init(privateKey: Data) {
            self.privateKey = privateKey
        }

        public static func generate() -> KeyPair {
            KeyPair(privateKey: Curve25519.KeyAgreement.PrivateKey().rawRepresentation)
        }
    }

    /// 两端给人比对的六位数(「123 456」):`SHA256("mosael-pair" ‖ 主机公钥 ‖ 设备公钥)` 前 8 字节大端、对 10⁶ 取模。
    public static func pairingCode(host: Data, device: Data) -> String {
        let digest = Array(SHA256.hash(data: Data("mosael-pair".utf8) + host + device))
        let number = digest.prefix(8).reduce(UInt64(0)) { $0 << 8 | UInt64($1) } % 1_000_000
        return String(format: "%03llu %03llu", number / 1000, number % 1000)
    }

    // MARK: - 传输

    /// 一个方向的密钥 + 计数器。计数器只增不减,所以只能跑在有序、不丢的通道上(WebSocket 正是)。
    public struct CipherState: Sendable {
        var key: SymmetricKey?
        var counter: UInt64 = 0

        mutating func encrypt(_ plaintext: Data, ad: Data = Data()) throws -> Data {
            guard let key else { return plaintext }
            guard plaintext.count <= Noise.maxPlaintext else { throw Failure.tooLarge }
            let sealed = try ChaChaPoly.seal(plaintext, using: key, nonce: nonce(), authenticating: ad)
            counter += 1
            return sealed.ciphertext + sealed.tag
        }

        mutating func decrypt(_ ciphertext: Data, ad: Data = Data()) throws -> Data {
            guard let key else { return ciphertext }
            guard ciphertext.count >= Noise.tagLength else { throw Failure.shortMessage }
            do {
                let box = try ChaChaPoly.SealedBox(nonce: nonce(), ciphertext: ciphertext.dropLast(Noise.tagLength),
                                                   tag: ciphertext.suffix(Noise.tagLength))
                let opened = try ChaChaPoly.open(box, using: key, authenticating: ad)
                counter += 1
                return opened
            } catch {
                throw Failure.decrypt
            }
        }

        private func nonce() throws -> ChaChaPoly.Nonce {
            var bytes = Data(count: 4)
            withUnsafeBytes(of: counter.littleEndian) { bytes.append(contentsOf: $0) }
            return try ChaChaPoly.Nonce(data: bytes)
        }
    }

    /// 握完之后的一对:`send` 加密发出去的,`receive` 解开收到的。
    public struct Transport: Sendable {
        var send: CipherState
        var receive: CipherState

        public mutating func encrypt(_ plaintext: Data) throws -> Data { try send.encrypt(plaintext) }
        public mutating func decrypt(_ ciphertext: Data) throws -> Data { try receive.decrypt(ciphertext) }
    }

    // MARK: - 握手(发起方)

    public struct Initiator: Sendable {
        private let local: KeyPair
        private let remote: Data
        private let ephemeral: KeyPair
        private var chainingKey = Noise.protocolName
        private var handshakeHash = Noise.protocolName
        private var cipher = CipherState()

        /// `ephemeral` 只给测试向量用,平时每次握手现生成。
        public init(local: KeyPair, remoteStatic: Data, ephemeral: KeyPair = .generate()) {
            self.local = local
            self.remote = remoteStatic
            self.ephemeral = ephemeral
            mixHash(Noise.prologue)
            mixHash(remoteStatic)
        }

        /// `-> e, es, s, ss`
        public mutating func writeMessage(_ payload: Data = Data()) throws -> Data {
            let ephemeralPublic = ephemeral.publicKey
            mixHash(ephemeralPublic)
            try mixKey(dh(ephemeral.privateKey, remote))
            let sealedStatic = try encryptAndHash(local.publicKey)
            try mixKey(dh(local.privateKey, remote))
            return ephemeralPublic + sealedStatic + (try encryptAndHash(payload))
        }

        /// `<- e, ee, se`;回握完的那一对。
        public mutating func readMessage(_ message: Data) throws -> (payload: Data, transport: Transport) {
            guard message.count >= 32 + Noise.tagLength else { throw Failure.shortMessage }
            let remoteEphemeral = Data(message.prefix(32))
            mixHash(remoteEphemeral)
            try mixKey(dh(ephemeral.privateKey, remoteEphemeral))
            try mixKey(dh(local.privateKey, remoteEphemeral))
            let payload = try decryptAndHash(Data(message.dropFirst(32)))
            let (toResponder, toInitiator) = split()
            return (payload, Transport(send: CipherState(key: SymmetricKey(data: toResponder)),
                                       receive: CipherState(key: SymmetricKey(data: toInitiator))))
        }

        // MARK: 对称状态

        private mutating func mixHash(_ data: Data) {
            handshakeHash = Data(SHA256.hash(data: handshakeHash + data))
        }

        private mutating func mixKey(_ material: Data) throws {
            let (first, second) = Noise.hkdf(chainingKey: chainingKey, material: material)
            chainingKey = first
            cipher = CipherState(key: SymmetricKey(data: second))
        }

        private mutating func encryptAndHash(_ plaintext: Data) throws -> Data {
            let sealed = try cipher.encrypt(plaintext, ad: handshakeHash)
            mixHash(sealed)
            return sealed
        }

        private mutating func decryptAndHash(_ ciphertext: Data) throws -> Data {
            let opened = try cipher.decrypt(ciphertext, ad: handshakeHash)
            mixHash(ciphertext)
            return opened
        }

        private func split() -> (Data, Data) {
            Noise.hkdf(chainingKey: chainingKey, material: Data())
        }
    }

    static func hkdf(chainingKey: Data, material: Data) -> (Data, Data) {
        let temp = Data(HMAC<SHA256>.authenticationCode(for: material, using: SymmetricKey(data: chainingKey)))
        let first = Data(HMAC<SHA256>.authenticationCode(for: Data([1]), using: SymmetricKey(data: temp)))
        let second = Data(HMAC<SHA256>.authenticationCode(for: first + Data([2]), using: SymmetricKey(data: temp)))
        return (first, second)
    }

    static func dh(_ privateKey: Data, _ publicKey: Data) throws -> Data {
        do {
            let local = try Curve25519.KeyAgreement.PrivateKey(rawRepresentation: privateKey)
            let shared = try local.sharedSecretFromKeyAgreement(with: .init(rawRepresentation: publicKey))
            return shared.withUnsafeBytes { Data($0) }
        } catch {
            throw Failure.badKey
        }
    }
}
