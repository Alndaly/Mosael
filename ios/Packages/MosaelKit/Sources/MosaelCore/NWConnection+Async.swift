import Foundation
import Network

/// `NWConnection` 的几个 async 包装(打洞直连用)。
///
/// **为什么不用 iOS 26 的 `NetworkConnection`**:打洞要求 QUIC 从问 STUN 的那个本地口出去(`localPort` + 复用),
/// 而 `NetworkConnection<QUIC>` 一旦固定本地口,`openStream()` 就报 ENOTCONN(iOS 26.5 模拟器实测;不固定口正常,
/// macOS 26 上固定口也正常)。同样的参数用 `NWConnection` + `requiredLocalEndpoint` 一切正常。等系统修好再换回去。
///
/// `ready` 和 `receive(exactly:)` 响应取消:任务被取消就 `cancel()` 掉连接。
extension NWConnection {
    /// 开始并等到 ready;失败(或一直 waiting)抛错。`observe` 看得到途中每一次状态变化(诊断用)。
    func ready(observing observe: (@Sendable (NWConnection.State) -> Void)? = nil) async throws {
        let gate = Once()
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
                stateUpdateHandler = { state in
                    observe?(state)
                    switch state {
                    case .ready: gate.run { continuation.resume() }
                    case let .failed(error), let .waiting(error): gate.run { continuation.resume(throwing: error) }
                    case .cancelled: gate.run { continuation.resume(throwing: CancellationError()) }
                    default: break
                    }
                }
                start(queue: .global())
            }
        } onCancel: {
            cancel()
        }
    }

    func send(_ data: Data) async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            send(content: data, completion: .contentProcessed { error in
                if let error { continuation.resume(throwing: error) } else { continuation.resume() }
            })
        }
    }

    /// 字节流上正好 `count` 个字节(QUIC 流);对面结束了还没凑够就抛错。
    func receive(exactly count: Int) async throws -> Data {
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Data, Error>) in
                receive(minimumIncompleteLength: count, maximumLength: count) { data, _, _, error in
                    if let error { return continuation.resume(throwing: error) }
                    guard let data, data.count == count else { return continuation.resume(throwing: NWError.posix(.ENODATA)) }
                    continuation.resume(returning: data)
                }
            }
        } onCancel: {
            cancel()
        }
    }

    /// 下一个数据报(UDP);`limit` 内没来回 nil。到点不取消连接(问 STUN 的那条要一直占着这个口),晚到的数据报丢掉。
    func receiveDatagram(within limit: Duration) async -> Data? {
        let gate = Once()
        return await withCheckedContinuation { (continuation: CheckedContinuation<Data?, Never>) in
            receiveMessage { data, _, _, error in
                gate.run { continuation.resume(returning: error == nil ? data : nil) }
            }
            DispatchQueue.global().asyncAfter(deadline: .now() + limit.timeInterval) {
                gate.run { continuation.resume(returning: nil) }
            }
        }
    }

    /// 本地口(连上之后才有)。
    var localPort: NWEndpoint.Port? {
        guard case let .hostPort(_, port)? = currentPath?.localEndpoint else { return nil }
        return port
    }
}

private extension Duration {
    var timeInterval: TimeInterval {
        let (seconds, attoseconds) = components
        return TimeInterval(seconds) + TimeInterval(attoseconds) / 1e18
    }
}

/// 只放行第一次:状态回调会来好几次,续体只能恢复一次。
private final class Once: @unchecked Sendable {
    private let lock = NSLock()
    private var done = false

    func run(_ body: () -> Void) {
        lock.lock()
        defer { lock.unlock() }
        guard !done else { return }
        done = true
        body()
    }
}
