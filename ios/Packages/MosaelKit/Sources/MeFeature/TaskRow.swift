import MosaelActivities
import MosaelCore
import MosaelUI
import SwiftUI

/// 一行任务:记号、名字、它自己的那句话、多久之前。被停下的不画成「完成」也不画成「失败」—— 是人自己按的(ADR 0049)。
struct TaskRow: View {
    let job: JobSnapshot
    let feed: JobsFeed

    var body: some View {
        HStack(spacing: Spacing.section) {
            TaskMark(job: job, feed: feed)
            VStack(alignment: .leading, spacing: Spacing.inline / 2) {
                Text(feed.kind(job.kind).label).font(.body.weight(.medium))
                if let message = job.message {
                    Text(message)
                        .font(.footnote)
                        .foregroundStyle(job.status == .failed ? AnyShapeStyle(.red) : AnyShapeStyle(.secondary))
                        .lineLimit(2)
                }
            }
            Spacer(minLength: Spacing.block)
            VStack(alignment: .trailing, spacing: Spacing.inline / 2) {
                if job.status.isActive, job.progress > 0 {
                    Text(job.progress, format: .percent.precision(.fractionLength(0)))
                        .font(.footnote.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
                Text(job.updatedAt, format: .relative(presentation: .named))
                    .font(.caption)
                    .foregroundStyle(.tertiary)
            }
        }
        .padding(.vertical, Spacing.inline / 2)
    }
}

/// 任务的记号:和实时活动同一个(进度环、对勾、叹号);被停下的是一个灰的减号 —— 是人自己按的,不算成也不算败。
struct TaskMark: View {
    let job: JobSnapshot
    let feed: JobsFeed

    var body: some View {
        if job.status == .cancelled {
            Image(systemName: "minus.circle")
                .resizable()
                .foregroundStyle(.secondary)
                .frame(width: 28, height: 28)
        } else {
            ActivityMark(LiveActivityContent(job: job, feed: feed))
        }
    }
}
