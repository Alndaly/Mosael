import Foundation
import Network
import Observation

/// 手机的网络「从没有到有」的那一刻(ADR 0120 验收:连上后几秒内刷新为最新)。
///
/// 只数「恢复了几次」:各页把 `reconnects` 当作刷新的触发(`onChange`),不关心具体是哪种网络。
/// 断网时各列表照旧显示快照、标「未连接」;这里不判断「能不能连到服务器 / 电脑」—— 那由每次请求的成败说了算,
/// 有网但对面不在时靠各自的轮询与下拉刷新。
@MainActor
@Observable
public final class NetworkMonitor {
    /// 网络恢复的次数。启动时那一次「有网」不算。
    public private(set) var reconnects = 0

    @ObservationIgnored private let monitor = NWPathMonitor()
    @ObservationIgnored private var satisfied: Bool?

    public init() {
        monitor.pathUpdateHandler = { [weak self] path in
            let now = path.status == .satisfied
            Task { @MainActor in self?.observe(satisfied: now) }
        }
        monitor.start(queue: DispatchQueue(label: "dev.mosael.network-monitor", qos: .utility))
    }

    deinit {
        monitor.cancel()
    }

    func observe(satisfied now: Bool) {
        defer { satisfied = now }
        if satisfied == false, now { reconnects += 1 }
    }
}
