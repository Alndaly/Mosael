import Foundation

/// STUN 的 Binding 询问(RFC 5389 的最小子集,ADR 0115 第 5 步):「我从外面看是哪个 `ip:端口`」。
///
/// 只做编码和解码,只认 IPv4。收发在 `HolePunch` 里:询问必须从之后跑 QUIC 的那个本地 UDP 口发出 ——
/// NAT 给那个口开的映射,才是要报给电脑的地址。
enum Stun {
    static let magicCookie: UInt32 = 0x2112_A442

    /// (事务号, 请求报文)。
    static func bindingRequest() -> (transaction: Data, message: Data) {
        let transaction = Data((0..<12).map { _ in UInt8.random(in: .min ... .max) })
        var message = Data([0x00, 0x01, 0x00, 0x00])
        message.append(contentsOf: bigEndian(magicCookie))
        message.append(transaction)
        return (transaction, message)
    }

    /// 成功回复里的 `ip:端口`(XOR-MAPPED-ADDRESS,老服务器的 MAPPED-ADDRESS 也认);不是这一次的回复、或读不出来,回 nil。
    static func mappedAddress(in response: Data, transaction: Data) -> String? {
        let bytes = [UInt8](response)
        guard bytes.count >= 20, bytes[0] == 0x01, bytes[1] == 0x01,
              Array(bytes[4..<8]) == bigEndian(magicCookie), Data(bytes[8..<20]) == transaction else { return nil }
        let length = Int(bytes[2]) << 8 | Int(bytes[3])
        let end = min(bytes.count, 20 + length)
        var offset = 20
        var plain: String?
        while offset + 4 <= end {
            let kind = Int(bytes[offset]) << 8 | Int(bytes[offset + 1])
            let size = Int(bytes[offset + 2]) << 8 | Int(bytes[offset + 3])
            let value = offset + 4
            offset = value + size + (4 - size % 4) % 4  // 属性按 4 字节对齐
            guard size >= 8, value + 8 <= end, bytes[value + 1] == 0x01 else { continue }
            var port = Int(bytes[value + 2]) << 8 | Int(bytes[value + 3])
            var ip = Array(bytes[(value + 4)..<(value + 8)])
            if kind == 0x0020 {
                port ^= Int(magicCookie >> 16)
                ip = zip(ip, bigEndian(magicCookie)).map { $0 ^ $1 }
                return "\(ip.map(String.init).joined(separator: ".")):\(port)"
            }
            if kind == 0x0001 { plain = "\(ip.map(String.init).joined(separator: ".")):\(port)" }
        }
        return plain
    }

    private static func bigEndian(_ value: UInt32) -> [UInt8] {
        [UInt8(value >> 24), UInt8(value >> 16 & 0xFF), UInt8(value >> 8 & 0xFF), UInt8(value & 0xFF)]
    }
}
