import SwiftUI

/// 音视频共用的播放控制:细进度条、已播 / 剩余时间、退后 / 播放 / 前进。
/// 视频把它压在画面底部,音频把它放在封面下面,两边的手势和数字读法保持一致。
struct MediaTransportControls: View {
    let progress: Double
    let duration: Double
    let isPlaying: Bool
    let isFinished: Bool
    let accent: Color
    let backSeconds: Double
    let forwardSeconds: Double
    let playDiameter: CGFloat
    let onToggle: () -> Void
    let onSeek: (Double) -> Void
    let onSkip: (Double) -> Void
    var onInteraction: () -> Void = {}

    @State private var draggingFraction: Double?

    private var total: Double { max(duration, 0.01) }
    private var shownProgress: Double { (draggingFraction ?? progress / total) * total }

    var body: some View {
        VStack(spacing: Spacing.block + 2) {
            MediaProgressBar(
                fraction: draggingFraction ?? progress / total,
                accent: accent,
                onChanged: { fraction in
                    draggingFraction = fraction
                    onInteraction()
                },
                onEnded: { fraction in
                    draggingFraction = nil
                    onSeek(fraction * total)
                    onInteraction()
                }
            )

            HStack {
                Text(time(shownProgress))
                Spacer(minLength: Spacing.block)
                Text(duration > 0 ? "-\(time(max(0, duration - shownProgress)))" : "--:--")
                    .foregroundStyle(.white.opacity(0.55))
            }
            .font(.caption2.monospacedDigit())
            .foregroundStyle(.white.opacity(0.82))

            HStack(spacing: playDiameter * 0.62) {
                skipButton(seconds: -backSeconds, symbol: "gobackward.\(Int(backSeconds))")
                playButton
                skipButton(seconds: forwardSeconds, symbol: "goforward.\(Int(forwardSeconds))")
            }
        }
    }

    private var playButton: some View {
        Button {
            onToggle()
            onInteraction()
        } label: {
            Image(systemName: isFinished ? "arrow.counterclockwise" : (isPlaying ? "pause.fill" : "play.fill"))
                .font(.system(size: playDiameter * 0.34, weight: .bold))
                .foregroundStyle(.black)
                .frame(width: playDiameter, height: playDiameter)
                .background(.white, in: .circle)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(isPlaying ? "暂停" : "播放", bundle: .module))
    }

    private func skipButton(seconds: Double, symbol: String) -> some View {
        Button {
            onSkip(seconds)
            onInteraction()
        } label: {
            Image(systemName: symbol)
                .font(.system(size: playDiameter * 0.28, weight: .semibold))
                .foregroundStyle(.white)
                //: 图标看起来只有 17pt,可点击区域给到 60×60:视频底部常压着画面里的社交 UI,
                //: 40 出头的小圆点很难一下点中。用透明的外框扩大命中区,图标本身大小不变。
                .frame(width: 60, height: 60)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(seconds < 0 ? "后退 \(Int(-seconds)) 秒" : "前进 \(Int(seconds)) 秒", bundle: .module))
    }

    private func time(_ seconds: Double) -> String {
        guard seconds.isFinite, seconds >= 0 else { return "0:00" }
        let total = Int(seconds.rounded())
        return String(format: "%d:%02d", total / 60, total % 60)
    }
}

/// 4pt 的进度轨 + 白色圆点;拖动时只改本地 fraction,松手才 seek,避免播放器回弹。
private struct MediaProgressBar: View {
    let fraction: Double
    let accent: Color
    let onChanged: (Double) -> Void
    let onEnded: (Double) -> Void

    var body: some View {
        GeometryReader { proxy in
            let width = max(proxy.size.width, 1)
            let value = min(max(fraction, 0), 1)
            ZStack(alignment: .leading) {
                Capsule().fill(.white.opacity(0.22)).frame(height: 4)
                Capsule().fill(accent).frame(width: width * value, height: 4)
                Circle()
                    .fill(.white)
                    .frame(width: 12, height: 12)
                    .shadow(color: .black.opacity(0.3), radius: 2, y: 1)
                    .offset(x: (width - 12) * value)
            }
            .frame(maxHeight: .infinity)
            .contentShape(Rectangle())
            .gesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { drag in onChanged(min(max(drag.location.x / width, 0), 1)) }
                    .onEnded { drag in onEnded(min(max(drag.location.x / width, 0), 1)) }
            )
            .accessibilityElement()
            .accessibilityLabel(Text("播放进度", bundle: .module))
            .accessibilityValue(Text("\(Int(value * 100))%", bundle: .module))
            .accessibilityAdjustableAction { direction in
                switch direction {
                case .increment: onEnded(min(value + 0.05, 1))
                case .decrement: onEnded(max(value - 0.05, 0))
                @unknown default: break
                }
            }
        }
        .frame(height: 28)
    }
}
