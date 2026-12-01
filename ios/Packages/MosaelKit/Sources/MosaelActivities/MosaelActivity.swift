import Foundation
#if canImport(ActivityKit) && os(iOS)
import ActivityKit
#endif

/// 一件正在发生的事(ADR 0111 / 0114 §5):字段和网页端 `components/island/liveActivities.ts`、macOS 灵动岛
/// `native/macos-island/IslandModels.swift` 的线上形状一一对应 —— 同一件事在三处长得一样。
///
/// App 和 Widget 扩展都依赖这个 target;它不认识任务、不认识后端,只是那几格。
public struct LiveActivityContent: Codable, Hashable, Sendable, Identifiable {
    public enum State: String, Codable, Hashable, Sendable {
        case ongoing, done, failed
    }

    public var id: String
    public var state: State
    public var title: String
    public var detail: String?
    /// 0...1;不知道是 nil(画不确定的转圈)。
    public var progress: Double?
    public var priority: Int?
    /// 这件事的图标:SF Symbol 名。图标跨不过进程边界(Widget 扩展是另一个进程),所以传名字。
    public var symbol: String

    public init(id: String, state: State, title: String, detail: String? = nil, progress: Double? = nil, priority: Int? = nil, symbol: String) {
        self.id = id
        self.state = state
        self.title = title
        self.detail = detail
        self.progress = progress
        self.priority = priority
        self.symbol = symbol
    }
}

#if canImport(ActivityKit) && os(iOS)
/// 锁屏和灵动岛上的那一件:属性只有不变的 id,其余都在 `ContentState` 里随任务更新。
public struct MosaelActivityAttributes: ActivityAttributes {
    public typealias ContentState = LiveActivityContent

    public let id: String

    public init(id: String) {
        self.id = id
    }
}
#endif
