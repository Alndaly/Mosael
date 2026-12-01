import MosaelActivities
import SwiftUI

/// 一件事的记号,三处同一个:任务列表的行首、锁屏、灵动岛(ADR 0114 §5,和 macOS 灵动岛、网页端岛同一个意思)。
///
/// - 进行中:图标外一圈进度;不知道进度就是一段转着的弧;
/// - 做完了:对勾;失败了:叹号。
public struct ActivityMark: View {
    private let content: LiveActivityContent
    private let size: CGFloat

    public init(_ content: LiveActivityContent, size: CGFloat = 28) {
        self.content = content
        self.size = size
    }

    public var body: some View {
        switch content.state {
        case .done:
            Image(systemName: "checkmark.circle.fill")
                .resizable()
                .foregroundStyle(.green)
                .frame(width: size, height: size)
                .accessibilityLabel(Text("已完成", bundle: .module))
        case .failed:
            Image(systemName: "exclamationmark.circle.fill")
                .resizable()
                .foregroundStyle(.red)
                .frame(width: size, height: size)
                .accessibilityLabel(Text("失败", bundle: .module))
        case .ongoing:
            ZStack {
                Circle().stroke(.tint.opacity(0.2), lineWidth: size / 12)
                ProgressArc(progress: content.progress, lineWidth: size / 12)
                Image(systemName: content.symbol)
                    .font(.system(size: size * 0.38, weight: .semibold))
                    .foregroundStyle(.tint)
            }
            .frame(width: size, height: size)
            .accessibilityElement()
            .accessibilityValue(content.progress.map { Text($0, format: .percent.precision(.fractionLength(0))) } ?? Text("进行中", bundle: .module))
        }
    }
}

/// 外圈:有进度就画到那里;没有就是一段一直转的弧(不画成 0%,那看着像卡住了)。
private struct ProgressArc: View {
    let progress: Double?
    let lineWidth: CGFloat
    @State private var spinning = false

    var body: some View {
        if let progress {
            Circle()
                .trim(from: 0, to: min(max(progress, 0), 1))
                .stroke(.tint, style: StrokeStyle(lineWidth: lineWidth, lineCap: .round))
                .rotationEffect(.degrees(-90))
                .animation(.smooth, value: progress)
        } else {
            Circle()
                .trim(from: 0, to: 0.28)
                .stroke(.tint, style: StrokeStyle(lineWidth: lineWidth, lineCap: .round))
                .rotationEffect(.degrees(spinning ? 270 : -90))
                .animation(.linear(duration: 1).repeatForever(autoreverses: false), value: spinning)
                .onAppear { spinning = true }
        }
    }
}
