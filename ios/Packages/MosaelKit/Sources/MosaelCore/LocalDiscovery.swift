import Foundation
import Network

/// 在本网段找自己那台电脑(ADR 0115 §4):主机用 Bonjour 宣告 `_mosael._tcp`,TXT 里的 `pk` 是它的公钥、`a` 是它的 `ip:端口`。
///
/// 只认公钥对得上的那一条 —— 同一个 Wi‑Fi 里可能有好几台开着 Mosael 的电脑。地址直接从 TXT 里读,不再把服务解析一遍:
/// 和主机同一台机器上(模拟器)解析会卡在回环网卡上,而 TXT 里的地址本来就是主机自己报的那几个。
enum LocalDiscovery {
    static let serviceType = "_mosael._tcp"

    /// 找公钥是 `publicKey` 的主机,回它报的 `ip:端口`;`limit` 内没找到回空。第一次用会触发系统的「本地网络」权限询问。
    static func find(publicKey: String, within limit: Duration) async -> [String] {
        await withTaskGroup(of: [String].self) { group in
            group.addTask { await browse(publicKey: publicKey) }
            group.addTask {
                try? await Task.sleep(for: limit)
                return []
            }
            defer { group.cancelAll() }
            return await group.next() ?? []
        }
    }

    private static func browse(publicKey: String) async -> [String] {
        let browser = NWBrowser(for: .bonjourWithTXTRecord(type: serviceType, domain: nil), using: .tcp)
        let found = OnceContinuation<[String]>()
        return await withTaskCancellationHandler {
            let addresses = await withCheckedContinuation { continuation in
                found.install(continuation)
                browser.browseResultsChangedHandler = { results, _ in
                    for result in results {
                        guard case let .bonjour(record) = result.metadata, record["pk"] == publicKey,
                              let listed = record["a"], !listed.isEmpty else { continue }
                        found.resume(listed.split(separator: ",").map(String.init))
                        return
                    }
                }
                browser.stateUpdateHandler = { state in
                    if case .failed = state { found.resume([]) }
                }
                browser.start(queue: .global(qos: .userInitiated))
            }
            browser.cancel()
            return addresses
        } onCancel: {
            browser.cancel()
            found.resume([])
        }
    }
}

/// 回调式接口(NWBrowser 的回调)接到 async 上:只续一次,之后的回调忽略;装上之前就到的结果先存着。
final class OnceContinuation<Value: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var continuation: CheckedContinuation<Value, Never>?
    private var early: Value?
    private var done = false

    func install(_ continuation: CheckedContinuation<Value, Never>) {
        lock.lock()
        if let early {
            lock.unlock()
            continuation.resume(returning: early)
            return
        }
        self.continuation = continuation
        lock.unlock()
    }

    func resume(_ value: Value) {
        lock.lock()
        guard !done else { return lock.unlock() }
        done = true
        if let continuation {
            self.continuation = nil
            lock.unlock()
            continuation.resume(returning: value)
        } else {
            early = value
            lock.unlock()
        }
    }
}
