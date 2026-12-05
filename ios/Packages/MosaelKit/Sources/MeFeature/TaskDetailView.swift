import MosaelActivities
import MosaelCore
import MosaelUI
import SwiftUI

/// 一个任务的详情(从「我的」页点一行打开的底部面板):在做什么、做到哪、为什么失败和怎么修、做出了什么、
/// 它下面的子任务;还在跑的可以停下。在跑时自己隔一会儿刷一次。
struct TaskDetailView: View {
    let jobID: String
    let feed: JobsFeed
    @Environment(SessionStore.self) private var session
    @Environment(ToastCenter.self) private var toasts
    @Environment(\.dismiss) private var dismiss
    @State private var detail: JobDetail?
    @State private var failure: String?
    @State private var stopping = false
    @State private var confirmingStop = false

    var body: some View {
        NavigationStack {
            Group {
                if let detail {
                    content(detail)
                } else if let failure {
                    ContentUnavailableView {
                        Label(String(localized: "读不到这个任务", bundle: .module), systemImage: "exclamationmark.triangle")
                    } description: {
                        Text(failure)
                    } actions: {
                        Button(String(localized: "重试", bundle: .module)) { Task { await load() } }
                    }
                } else {
                    skeleton
                }
            }
            .animation(SkeletonMotion.reveal, value: detail == nil)
            .navigationTitle(detail.map { feed.kind($0.snapshot.kind).label } ?? "")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button(String(localized: "完成", bundle: .module)) { dismiss() }
                }
            }
        }
        .task(id: jobID) {
            //: 在跑的跟着刷(和任务流同一个节奏);结束了就不再问。
            while !Task.isCancelled {
                await load()
                guard detail?.snapshot.status.isActive == true else { break }
                try? await Task.sleep(for: .milliseconds(1500))
            }
        }
    }

    /// 详情还没到:照着 `content` 的头两段画 —— 状态一段(记号 + 状态 + 说明),时间一段(三行左右对齐的标签)。
    private var skeleton: some View {
        List {
            Section {
                SkeletonRow(mark: .circle(28), title: .headline, titleWidth: 72, subtitleWidth: 180,
                            lineSpacing: Spacing.inline / 2)
            }
            Section {
                ForEach([56, 64, 40], id: \.self) { width in
                    HStack {
                        SkeletonText(.body, width: CGFloat(width))
                        Spacer()
                        SkeletonText(.body, width: 96)
                    }
                }
            }
        }
        .accessibilityHidden(true)
    }

    private func content(_ detail: JobDetail) -> some View {
        List {
            Section {
                HStack(spacing: Spacing.section) {
                    TaskMark(job: detail.snapshot, feed: feed)
                    VStack(alignment: .leading, spacing: Spacing.inline / 2) {
                        Text(statusText(detail.snapshot.status)).font(.headline)
                        if let message = detail.snapshot.message {
                            Text(message).font(.footnote).foregroundStyle(.secondary)
                        }
                    }
                }
                if detail.snapshot.status.isActive {
                    ProgressView(value: detail.snapshot.progress)
                        .tint(.mosaelAccent)
                }
            }
            if detail.snapshot.status == .failed {
                Section(String(localized: "为什么失败", bundle: .module)) {
                    if let summary = detail.errorSummary {
                        Label(summary, systemImage: "exclamationmark.triangle.fill")
                            .foregroundStyle(.red)
                            .textSelection(.enabled)
                    }
                    if let hint = detail.errorHint {
                        Label(hint, systemImage: "lightbulb").font(.callout).textSelection(.enabled)
                    }
                    if let raw = detail.errorDetail {
                        DisclosureGroup(String(localized: "原文", bundle: .module)) {
                            Text(raw).font(.footnote.monospaced()).foregroundStyle(.secondary).textSelection(.enabled)
                        }
                    }
                }
            }
            if !detail.resultAssetIDs.isEmpty {
                Section(String(localized: "做出来的", bundle: .module)) {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: Spacing.block), count: 3), spacing: Spacing.block) {
                        ForEach(detail.resultAssetIDs, id: \.self) { assetID in
                            Color.clear
                                .aspectRatio(1, contentMode: .fit)
                                .overlay { AssetImage(assetID) }
                                .clipShape(.rect(cornerRadius: 10))
                                .previewOnTap(.asset(assetID))
                        }
                    }
                    .padding(.vertical, Spacing.inline)
                }
            }
            if !detail.children.isEmpty {
                Section(String(localized: "子任务", bundle: .module)) {
                    ForEach(detail.children) { TaskRow(job: $0, feed: feed) }
                }
            }
            Section {
                LabeledContent(String(localized: "开始于", bundle: .module), value: detail.createdAt.formatted(date: .abbreviated, time: .shortened))
                LabeledContent(String(localized: "最近更新", bundle: .module),
                               value: detail.snapshot.updatedAt.formatted(.relative(presentation: .named)))
                if !detail.snapshot.status.isActive {
                    LabeledContent(String(localized: "用时", bundle: .module),
                                   value: Duration.seconds(max(0, detail.snapshot.updatedAt.timeIntervalSince(detail.createdAt)))
                                    .formatted(.units(allowed: [.hours, .minutes, .seconds], width: .abbreviated)))
                }
            }
            if detail.snapshot.status.isActive {
                Section {
                    Button(role: .destructive) { confirmingStop = true } label: {
                        HStack {
                            Label(String(localized: "停下这个任务", bundle: .module), systemImage: "stop.circle")
                            Spacer()
                            if stopping { ProgressView() }
                        }
                    }
                    .disabled(stopping)
                    //: 挂在按钮上:确认框从这颗按钮弹出来,而不是从面板顶上。
                    .confirmationDialog(String(localized: "停下这个任务?", bundle: .module), isPresented: $confirmingStop,
                                        titleVisibility: .visible) {
                        Button(String(localized: "停下", bundle: .module), role: .destructive) { stop() }
                    } message: {
                        Text("已经做出来的部分会留着,没做完的不再继续。", bundle: .module)
                    }
                }
            }
        }
    }

    private func load() async {
        guard let client = session.client else { return }
        do {
            detail = try await JobDetail.load(client: client, jobID: jobID)
            failure = nil
        } catch {
            if detail == nil { failure = error.userMessage }
        }
    }

    private func stop() {
        guard let client = session.client else { return }
        stopping = true
        Task {
            defer { stopping = false }
            do {
                try await JobDetail.cancel(client: client, jobID: jobID)
                toasts.show(String(localized: "已停下", bundle: .module), style: .success)
                await load()
            } catch {
                toasts.show(error.userMessage, style: .failure)
            }
        }
    }

    private func statusText(_ status: JobSnapshot.Status) -> String {
        switch status {
        case .queued: String(localized: "排队中", bundle: .module)
        case .running: String(localized: "进行中", bundle: .module)
        case .succeeded: String(localized: "已完成", bundle: .module)
        case .failed: String(localized: "失败了", bundle: .module)
        case .cancelled: String(localized: "已停下", bundle: .module)
        }
    }
}
