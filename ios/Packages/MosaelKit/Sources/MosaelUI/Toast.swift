import Observation
import SwiftUI
#if canImport(UIKit)
import UIKit
#endif

/// 轻提示:「已存到相册」「已导入 3 个」「没传上去」这类**说一声就够**的结果,浮在顶上两三秒自己走。
///
/// 此前这些都是页面里的一行红字 / 绿字:挤在列表或输入框上面,不点别处它一直在,下一次操作成功了也还挂着旧的那句。
/// 要人拿主意的(没有相册权限要不要去设置、退出登录)不用它,用系统的弹窗。
///
/// 全 App 一份(App 注入环境),同一时刻只有一条:新的一条顶掉旧的。全屏盖层(看大图)里也挂一份 `toastHost`,
/// 否则提示会落在被盖住的那一层下面。
@MainActor
@Observable
public final class ToastCenter {
    public enum Style: Sendable {
        case success, failure, info
    }

    public struct Toast: Identifiable, Equatable {
        public let id = UUID()
        public let message: String
        public let style: Style
    }

    public private(set) var current: Toast?
    private var dismissal: Task<Void, Never>?

    public init() {}

    public func show(_ message: String, style: Style = .info) {
        let toast = Toast(message: message, style: style)
        withAnimation(.smooth(duration: 0.25)) { current = toast }
        #if canImport(UIKit)
        switch style {
        case .success: UINotificationFeedbackGenerator().notificationOccurred(.success)
        case .failure: UINotificationFeedbackGenerator().notificationOccurred(.error)
        case .info: break
        }
        #endif
        dismissal?.cancel()
        //: 出错的那句多留一会儿:它往往要读完才知道下一步怎么办。
        let seconds = style == .failure ? 4.0 : 2.4
        dismissal = Task { [weak self] in
            try? await Task.sleep(for: .seconds(seconds))
            guard !Task.isCancelled, self?.current?.id == toast.id else { return }
            self?.dismiss()
        }
    }

    public func dismiss() {
        withAnimation(.smooth(duration: 0.25)) { current = nil }
    }
}

public extension View {
    /// 把轻提示画在这一层的顶上。
    func toastHost(_ center: ToastCenter) -> some View {
        overlay(alignment: .top) { ToastBanner(center: center) }
    }
}

private struct ToastBanner: View {
    let center: ToastCenter

    var body: some View {
        if let toast = center.current {
            Label {
                Text(toast.message).font(.subheadline).lineLimit(3)
            } icon: {
                Image(systemName: symbol(toast.style)).foregroundStyle(tint(toast.style))
            }
            .padding(.horizontal, Spacing.section + Spacing.inline)
            .padding(.vertical, Spacing.block + 2)
            .glassEffect(.regular, in: .capsule)
            .padding(.horizontal, Spacing.section)
            .padding(.top, Spacing.inline)
            .id(toast.id)
            .transition(.move(edge: .top).combined(with: .opacity))
            .onTapGesture { center.dismiss() }
            .accessibilityAddTraits(.isStaticText)
        }
    }

    private func symbol(_ style: ToastCenter.Style) -> String {
        switch style {
        case .success: "checkmark.circle.fill"
        case .failure: "exclamationmark.circle.fill"
        case .info: "info.circle.fill"
        }
    }

    private func tint(_ style: ToastCenter.Style) -> Color {
        switch style {
        case .success: .green
        case .failure: .red
        case .info: .mosaelAccent
        }
    }
}
