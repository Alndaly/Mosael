import Foundation
import Network

/// 一条「一来一回递整条消息」的管子(ADR 0115 §4):`HostChannel` 只认它,不管字节走的是哪条路。每条消息是一条 Noise 消息。
///
/// - 中转、局域网:一条 WebSocket,一帧一条(`WebSocketPipe`);
/// - 打洞直连:一条 QUIC 流,消息自己按长度分开(`QUICPipe`)。
///
/// 对面带着关闭码关掉时(4403 拒绝、4410 撤销……),`receive` 抛对应的 `HostChannel.Failure`。
protocol MessagePipe: Sendable {
    func send(_ message: Data) async throws
    func receive() async throws -> Data
    /// 看看对面还在不在(App 从后台回来时用):`limit` 内收不到回应就抛。
    func ping(within limit: Duration) async throws
    /// 关掉:输掉的尝试、用户断开。
    func close()
}

/// 一条 WebSocket(中转、局域网口)。文本帧不是通道里的东西,跳过(中转的 `ready` 在交给管子之前就读掉了)。
struct WebSocketPipe: MessagePipe {
    let task: URLSessionWebSocketTask

    func send(_ message: Data) async throws {
        do { try await task.send(.data(message)) } catch { throw Self.failure(of: task, error) }
    }

    func receive() async throws -> Data {
        while true {
            let message: URLSessionWebSocketTask.Message
            do { message = try await task.receive() } catch { throw Self.failure(of: task, error) }
            if case let .data(data) = message { return data }
        }
    }

    func ping(within limit: Duration) async throws {
        try await withThrowingTaskGroup(of: Void.self) { group in
            group.addTask {
                try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
                    task.sendPing { error in
                        if let error { continuation.resume(throwing: error) } else { continuation.resume() }
                    }
                }
            }
            group.addTask {
                try await Task.sleep(for: limit)
                throw HostChannel.Failure.dropped
            }
            defer { group.cancelAll() }
            try await group.next()
        }
    }

    func close() {
        task.cancel(with: .normalClosure, reason: nil)
    }

    /// 断开的原因:对面给了关闭码就按码说,没给就是「断了」。
    static func failure(of task: URLSessionWebSocketTask, _ error: Error) -> Error {
        if error is HostChannel.Failure { return error }
        let code = task.closeCode.rawValue
        return code != 0 ? HostChannel.Failure(closeCode: code) : HostChannel.Failure.dropped
    }
}

/// 一条 QUIC 流(打洞直连):`[长度 2 字节大端][消息]`;长度 0 后面跟 2 字节关闭码,表示电脑带着这个码关了。
///
/// 用 `NWConnection` 而不是 iOS 26 的 `NetworkConnection`:后者固定本地口时 QUIC 开不了流(见 `NWConnection+Async`)。
/// 一条 QUIC 的 `NWConnection` 就是一条双向流。
struct QUICPipe: MessagePipe {
    let connection: NWConnection

    func send(_ message: Data) async throws {
        var framed = Data(capacity: message.count + 2)
        framed.append(UInt8(message.count >> 8))
        framed.append(UInt8(message.count & 0xFF))
        framed.append(message)
        do { try await connection.send(framed) } catch { throw HostChannel.Failure.dropped }
    }

    func receive() async throws -> Data {
        do {
            let length = try await readLength()
            if length == 0 { throw HostChannel.Failure(closeCode: try await readLength()) }
            return try await connection.receive(exactly: length)
        } catch let failure as HostChannel.Failure {
            throw failure
        } catch {
            throw HostChannel.Failure.dropped
        }
    }

    /// QUIC 自己有空闲超时与保活,连接死了 `NWConnection` 会进 failed、收发随即抛错 —— 不另发探测。
    func ping(within limit: Duration) async throws {
        if case .failed = connection.state { throw HostChannel.Failure.dropped }
        if case .cancelled = connection.state { throw HostChannel.Failure.dropped }
    }

    func close() {
        connection.cancel()
    }

    private func readLength() async throws -> Int {
        let bytes = [UInt8](try await connection.receive(exactly: 2))
        return Int(bytes[0]) << 8 | Int(bytes[1])
    }
}
