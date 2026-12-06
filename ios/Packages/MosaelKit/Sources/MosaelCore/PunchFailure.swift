import Foundation
import Synchronization

/// 一次打洞停在了哪一步、为什么(ADR 0115 第 5 步)。「仅点对点直连」没打通时随 `HostChannel.Failure.directUnavailable` 交给界面。
public struct PunchFailure: Error, Equatable, Sendable {
    /// 打洞的四步,按先后。
    public enum Stage: Sendable {
        /// 向 Cloud 要 STUN 地址(`GET /remote/traversal`)。
        case askCloud
        /// 在手机当前的网络上开一个 UDP 口、问 STUN 外面看它是哪个地址。
        case openSocket
        /// 经 Cloud 和电脑交换候选地址(`POST /remote/punch/{host}`)。
        case exchange
        /// 朝电脑的候选地址起 QUIC、做 Noise 握手。
        case connect

        public var title: String {
            switch self {
            case .askCloud: String(localized: "向 Cloud 要 STUN 地址", bundle: .module)
            case .openSocket: String(localized: "在当前网络上开 UDP 口", bundle: .module)
            case .exchange: String(localized: "经 Cloud 和电脑交换地址", bundle: .module)
            case .connect: String(localized: "朝电脑的地址握手", bundle: .module)
            }
        }
    }

    public let stage: Stage
    /// 给人看的细节:系统报的错、到那一步时两头各报了哪些地址。
    public let detail: String

    public init(stage: Stage, detail: String) {
        self.stage = stage
        self.detail = detail
    }
}

/// 一次打洞走到了哪一步、那时已知些什么。整个过程有总时限,到点被掐断时靠它说出「停在哪」。
///
/// 最后一步朝电脑的每个地址各起一路,每一路最近一次的状态(从哪个本地地址、哪块网卡出去,停在了哪)也记在这里,
/// 失败时逐路列出来 —— 只看电脑这头的抓包,分不清是手机没发出去还是半路被丢了。
final class PunchTrace: Sendable {
    private let state = Mutex<(stage: PunchFailure.Stage, known: String?)>((.askCloud, nil))
    private let attempts = Mutex<[(target: String, status: String)]>([])

    /// 进入下一步;`known` 是走到这一步时已经知道、失败时值得一起说的事(比如两头的地址)。
    func enter(_ stage: PunchFailure.Stage, known: String? = nil) {
        state.withLock { $0 = (stage, known ?? $0.known) }
    }

    /// 朝 `target` 那一路现在怎样;同一路再记就覆盖,只留最近一次。
    func note(_ target: String, _ status: String) {
        attempts.withLock { list in
            if let index = list.firstIndex(where: { $0.target == target }) {
                list[index].status = status
            } else {
                list.append((target, status))
            }
        }
    }

    /// 当前这一步失败了,原因是 `reason`。
    func fail(_ reason: String) -> PunchFailure {
        let perTarget = attempts.withLock { list in
            list.isEmpty ? nil : list.map { "\($0.target) → \($0.status)" }.joined(separator: "; ")
        }
        return state.withLock { current in
            PunchFailure(stage: current.stage,
                         detail: [current.known, reason, perTarget].compactMap(\.self).joined(separator: " · "))
        }
    }

    /// 总时限到了,当前这一步还没走完。
    func timedOut() -> PunchFailure {
        fail(String(localized: "等到时限也没有结果", bundle: .module))
    }
}
