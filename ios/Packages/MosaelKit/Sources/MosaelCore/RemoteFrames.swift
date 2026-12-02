import Foundation

/// 远程通道里的帧(ADR 0115「通道里的帧」):`[类型 1 字节][流号 4 字节大端][载荷]`,一帧就是一条 Noise 明文。
/// 和后端 `backend/app/domain/remote_access/frames.py` 同一份定义。
public struct RemoteFrame: Sendable, Equatable {
    public enum Kind: UInt8, Sendable {
        case requestHead = 1, requestBody, requestEnd, responseHead, responseBody, responseEnd, reset
    }

    public static let headerSize = 5
    /// 一帧载荷最多这么多:Noise 明文上限扣掉帧头。请求体按它切块。
    public static let maxPayload = Noise.maxPlaintext - headerSize

    public let kind: Kind
    public let stream: UInt32
    public let payload: Data

    public init(_ kind: Kind, stream: UInt32, payload: Data = Data()) {
        self.kind = kind
        self.stream = stream
        self.payload = payload
    }

    public init(json kind: Kind, stream: UInt32, _ value: some Encodable) throws {
        self.init(kind, stream: stream, payload: try JSONEncoder().encode(value))
    }

    public func encoded() -> Data {
        var data = Data([kind.rawValue])
        withUnsafeBytes(of: stream.bigEndian) { data.append(contentsOf: $0) }
        return data + payload
    }

    public static func decode(_ data: Data) throws -> RemoteFrame {
        guard data.count >= headerSize, let kind = Kind(rawValue: data[data.startIndex]) else {
            throw HostChannel.Failure.protocolViolation
        }
        let stream = data.dropFirst().prefix(4).reduce(UInt32(0)) { $0 << 8 | UInt32($1) }
        return RemoteFrame(kind, stream: stream, payload: Data(data.dropFirst(headerSize)))
    }
}

/// 请求头 / 响应头帧的载荷。头是 `[[名, 值]]`,和后端同形。
struct RemoteRequestHead: Codable {
    let method: String
    let path: String
    let headers: [[String]]
}

struct RemoteResponseHead: Codable {
    let status: Int
    let headers: [[String]]
}
