import Foundation

/// 一份列表此刻显示的是什么、是什么时候的(ADR 0120 §1「列表快照」):
///
/// - `empty`:手里什么都没有(第一次进、也没有快照)—— 界面画骨架;
/// - `live`:从服务器拿到的;
/// - `cached`:上次的快照,后台正在刷新 —— 不提示:刷新通常一两秒就回来,提示一闪而过反而像出了错;
/// - `offline`:手里有东西,而刷新因为连不上失败了(断网、通道断开)—— 界面明确写「未连接」和这份内容的时间,
///   也不再另弹一条「读取失败」的轻提示,同一件事不说两遍。
///
/// 快照里带着的实时字段(在跑、进度)在 `cached` / `offline` 时都可能已过时;实时状态本身不缓存。
public enum Freshness: Equatable, Sendable {
    case empty
    case live(asOf: Date)
    case cached(asOf: Date)
    case offline(asOf: Date)

    /// 界面要不要画「未连接」那一行;要的话是手里这份内容的时间。
    public var offlineSince: Date? {
        if case let .offline(asOf) = self { asOf } else { nil }
    }

    /// 手里有没有能显示的东西(服务器的或快照的)。
    public var hasContent: Bool { self != .empty }

    /// 是不是刚从服务器拿到的。拿列表去驱动别的东西(实时活动、通知)时只认这一种:快照里的「在跑」可能早就结束了。
    public var isLive: Bool {
        if case .live = self { true } else { false }
    }

    /// 这一轮刷新失败之后应该变成什么。连不上、且手里有东西 → `offline`;别的失败(服务器报错等)
    /// 不改说法,由调用方照旧弹提示。
    public func failed(_ error: Error) -> Freshness {
        guard error.isUnreachable else { return self }
        switch self {
        case .empty: return .empty
        case let .live(asOf), let .cached(asOf), let .offline(asOf): return .offline(asOf: asOf)
        }
    }
}

public extension Error {
    /// 这次失败是不是「连不上」(断网、服务器 / 电脑不在、通道断开),而不是对面回了一个错误。
    /// 列表据此决定写「未连接」还是弹「读取失败」。
    var isUnreachable: Bool {
        switch rootCause {
        case let error as URLError:
            [.notConnectedToInternet, .cannotConnectToHost, .cannotFindHost, .dnsLookupFailed, .timedOut,
             .networkConnectionLost, .internationalRoamingOff, .dataNotAllowed, .secureConnectionFailed]
                .contains(error.code)
        case let failure as HostChannel.Failure:
            switch failure {
            case .hostOffline, .dropped, .notOnLocalNetwork, .directUnavailable: true
            default: false
            }
        default:
            false
        }
    }
}
