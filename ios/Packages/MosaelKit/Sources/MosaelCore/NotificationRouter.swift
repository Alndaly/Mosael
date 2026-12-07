import MosaelPush
import Observation

/// 点开通知去哪儿(ADR 0121 §4):App 委托收到「点了通知」交到这里,记下一条待去的地方;
/// App 外壳据此切分区、切工作区,对应的分区再把对话 / 作品压进自己的导航栈,然后 `finish()`。
///
/// 只记**一条**:连点两条通知,去后点的那条。没连上电脑、工作区还没读到时先存着,条件齐了各处自己再看一眼。
///
/// 在确认卡的通知上按了「批准 / 拒绝」(拍板 4)也记在这里(`decision`):App 连上电脑后由外壳去批,批完 `finishDecision()`。
@MainActor
@Observable
public final class NotificationRouter {
    /// 要去的分区。
    public enum Destination: Equatable, Sendable {
        case chat
        case create
    }

    public private(set) var pending: NotificationLink?
    /// 在通知上按下、还没交给电脑的那一下。
    public private(set) var decision: Decision?

    /// 对哪张卡按了哪个按钮。
    public struct Decision: Equatable, Sendable {
        public let card: NotificationDecision
        public let verdict: NotificationVerdict
    }

    public init() {}

    public func open(_ link: NotificationLink) {
        pending = link
    }

    /// 这条去哪个分区。
    public var destination: Destination? {
        switch pending {
        case .conversation: .chat
        case .work: .create
        case nil: nil
        }
    }

    /// 要打开的那段对话(在这个工作区里的话)。
    public func conversation(in workspaceID: String?) -> String? {
        guard case let .conversation(workspace, id) = pending, workspace == workspaceID else { return nil }
        return id
    }

    /// 要打开的那件作品是哪个任务做的(在这个工作区里的话)。
    public func workJob(in workspaceID: String?) -> String? {
        guard case let .work(workspace, job) = pending, workspace == workspaceID else { return nil }
        return job
    }

    /// 在通知上按了「批准 / 拒绝」。
    public func decide(_ card: NotificationDecision, _ verdict: NotificationVerdict) {
        decision = Decision(card: card, verdict: verdict)
    }

    /// 交给电脑了(成没成都清掉:结果已经告诉人,不再重放)。
    public func finishDecision() {
        decision = nil
    }

    /// 到了:清掉,免得回到那个分区时又被压一次。
    public func finish() {
        pending = nil
    }
}
