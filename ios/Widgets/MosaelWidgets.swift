import ActivityKit
import MosaelActivities
import MosaelUI
import SwiftUI
import WidgetKit

@main
struct MosaelWidgets: WidgetBundle {
    var body: some Widget {
        TaskLiveActivity()
    }
}

/// 一件在做的事在锁屏和灵动岛上的样子(ADR 0114 §5):记号(一圈进度 / 对勾 / 叹号)、名字、它自己的那句话、百分比 ——
/// 和 App 里任务行、macOS 灵动岛是同一个记号、同一组字段。
struct TaskLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: MosaelActivityAttributes.self) { context in
            LockScreenView(content: context.state)
                .padding(Spacing.section)
                .activityBackgroundTint(.black.opacity(0.6))
                .activitySystemActionForegroundColor(.white)
        } dynamicIsland: { context in
            let content = context.state
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    ActivityMark(content, size: 36).tint(.mosaelAccent)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    Percent(content: content).font(.title3.monospacedDigit())
                }
                DynamicIslandExpandedRegion(.center) {
                    Text(content.title).font(.headline).lineLimit(1)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: Spacing.block) {
                        if let detail = content.detail {
                            Text(detail).font(.footnote).foregroundStyle(.secondary).lineLimit(2)
                        }
                        if content.state == .ongoing, let progress = content.progress {
                            ProgressView(value: progress).tint(.mosaelAccent)
                        }
                    }
                }
            } compactLeading: {
                ActivityMark(content, size: 20).tint(.mosaelAccent)
            } compactTrailing: {
                Percent(content: content).font(.caption.monospacedDigit())
            } minimal: {
                ActivityMark(content, size: 20).tint(.mosaelAccent)
            }
            .keylineTint(.mosaelAccent)
        }
    }
}

struct LockScreenView: View {
    let content: LiveActivityContent

    var body: some View {
        HStack(spacing: Spacing.section) {
            ActivityMark(content, size: 40).tint(.mosaelAccent)
            VStack(alignment: .leading, spacing: Spacing.inline) {
                Text(content.title).font(.headline).lineLimit(1)
                if let detail = content.detail {
                    Text(detail).font(.footnote).foregroundStyle(.secondary).lineLimit(2)
                }
            }
            Spacer(minLength: Spacing.block)
            Percent(content: content).font(.title3.monospacedDigit())
        }
        .foregroundStyle(.white)
    }
}

/// 右边那一格:在做的是百分比(没报进度就不写,圈自己在转);做完 / 失败不写字,记号已经说了。
struct Percent: View {
    let content: LiveActivityContent

    var body: some View {
        if content.state == .ongoing, let progress = content.progress {
            Text(progress, format: .percent.precision(.fractionLength(0)))
        }
    }
}
