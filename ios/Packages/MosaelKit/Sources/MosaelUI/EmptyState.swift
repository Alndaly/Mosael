import SwiftUI

/// 空状态(列表里还什么都没有、或者筛完是空的):一个淡记号、一句结论、一句该怎么办,可选一个动作。
///
/// 全 App 只有这一种写法,外观一处定。两种摆法:
/// - `.page`:一页的主内容是空的(作品流、素材库、画板、对话列表)。在页头以下、底部浮层以上**剩下的那块可见区域里上下居中**,
///   不是顶在页头下面、下半屏空着。所在的 `ScrollView` 要挂上 `.measuresPageViewport()`,让它知道可见区域到哪里为止;
/// - `.inline`:一页里的一段是空的(「我的」里的任务)。只占自己那么高,在那一段里居中。
public struct EmptyState<Action: View>: View {
    public enum Placement: Sendable {
        case page
        case inline
    }

    private let symbol: String
    private let title: String?
    private let detail: String?
    private let placement: Placement
    private let action: Action

    @Environment(\.pageViewportBottom) private var viewportBottom
    @State private var top: CGFloat?

    public init(symbol: String, title: String?, detail: String?, placement: Placement = .page,
                @ViewBuilder action: () -> Action = { EmptyView() }) {
        self.symbol = symbol
        self.title = title
        self.detail = detail
        self.placement = placement
        self.action = action()
    }

    public var body: some View {
        switch placement {
        case .inline:
            content.padding(.vertical, Spacing.section)
        case .page:
            content
                .frame(height: pageHeight)
                .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).minY } action: { top = $0 }
        }
    }

    private var content: some View {
        VStack(spacing: Spacing.block) {
            Image(systemName: symbol).font(.title2).foregroundStyle(.tertiary)
            if let title {
                Text(title).font(.headline)
            }
            if let detail {
                Text(detail).font(.footnote).foregroundStyle(.secondary)
            }
            action
        }
        .multilineTextAlignment(.center)
        .padding(.horizontal, Spacing.section)
        .frame(maxWidth: .infinity)
    }

    /// 从自己的顶边到可见区域底边这么高(内容自己居中在里面);量到之前、或者剩下的太矮时,给一个够放下内容的高度。
    private var pageHeight: CGFloat? {
        guard let top, let viewportBottom else { return nil }
        return max(viewportBottom - top, minimumPageHeight)
    }
}

/// 页面型空状态至少这么高:页头很高、剩下的可见区域不够时,也不挤成一团。
private let minimumPageHeight: CGFloat = 200

public extension View {
    /// 挂在一页的 `ScrollView` 上:量出可见区域的底边(底部浮层、分区栏以上),交给里面的 `EmptyState(.page)` 居中用。
    func measuresPageViewport() -> some View {
        modifier(PageViewportReader())
    }
}

private struct PageViewportReader: ViewModifier {
    @State private var bottom: CGFloat?

    func body(content: Content) -> some View {
        content
            //: 可见区域的底边就是这个 `ScrollView` 自己的底边:它的布局框已经停在分区栏和底部浮层(`safeAreaInset`)上方,
            //: 内容滚到那些浮层底下靠的是内容边距,不算进框里 —— 所以这里**不再**扣安全区(扣了就多扣一次,空状态偏上)。
            //: 和 `EmptyState` 量自己顶边用同一个坐标系(屏幕),两边才对得上。
            .onGeometryChange(for: CGFloat.self) { proxy in
                proxy.frame(in: .global).maxY
            } action: { value in
                bottom = value
            }
            .environment(\.pageViewportBottom, bottom)
    }
}

private extension EnvironmentValues {
    /// 所在页面可见区域的底边,屏幕坐标。没挂 `measuresPageViewport()` 时是 nil。
    @Entry var pageViewportBottom: CGFloat?
}
