import MosaelActivities
import MosaelCore
import MosaelUI
import PhotosUI
import SwiftUI

/// 创作(ADR 0114 §6):App 的首页。上面是作品流 —— 在做的那几件就地转着进度,做完了就是那张图 / 那段片;
/// 底下钉着一个输入面板:写一句、挑模型、从相册带参考图、发出去。和 AI Studio「创作」同一份数据。
///
/// 移动端 AI 创作类 App(LibTV、即梦、可灵)的共同形状:**创作是中心**,任务进度长在作品上,不另开一页去看。
public struct CreateView: View {
    @Environment(SessionStore.self) private var session
    @Environment(JobsFeed.self) private var jobs
    @State private var studio = StudioStore()
    @State private var creating = false

    public init() {}

    public var body: some View {
        NavigationStack {
            ScrollView {
                if let failure = studio.failure {
                    Label(failure, systemImage: "exclamationmark.triangle.fill")
                        .font(.callout)
                        .foregroundStyle(.red)
                        .padding(.horizontal, Spacing.section)
                }
                LazyVGrid(columns: [GridItem(.flexible(), spacing: Spacing.block), GridItem(.flexible(), spacing: Spacing.block)],
                          spacing: Spacing.block) {
                    ForEach(works) { item in
                        NavigationLink(value: item) { WorkCard(item: item) }
                            .buttonStyle(.plain)
                    }
                }
                .padding(Spacing.section)
            }
            .overlay {
                if works.isEmpty, studio.failure == nil {
                    ContentUnavailableView {
                        Label(String(localized: "写一句,出第一张", bundle: .module), systemImage: "sparkles")
                    } description: {
                        Text("点右下角的「创作」,描述你想要的画面、挑一个模型;做好的作品都会出现在这里。", bundle: .module)
                    }
                }
            }
            .navigationTitle(Text("创作", bundle: .module))
            .navigationDestination(for: GenerationItem.self) { item in
                WorkDetailView(item: item, studio: studio)
            }
            .navigationDestination(isPresented: $creating) { CreatePage(studio: studio) }
            //: 首页只放作品;写提示词在单独的创作页(一页一件事)。入口是右下角这一颗,浮在作品上面所以是玻璃。
            .safeAreaInset(edge: .bottom) {
                HStack {
                    Spacer()
                    Button {
                        creating = true
                    } label: {
                        Label(String(localized: "创作", bundle: .module), systemImage: "sparkles")
                            .font(.headline)
                            .padding(.horizontal, Spacing.inline)
                            .frame(height: 44)
                    }
                    .buttonStyle(.glassProminent)
                }
                .padding(.horizontal, Spacing.section)
                .padding(.bottom, Spacing.block)
            }
            .refreshable { await refresh() }
        }
        .task(id: session.workspace?.id) { start() }
        .onChange(of: jobs.jobs) { _, latest in studio.apply(jobs: latest) }
        .onDisappear { studio.stop() }
    }

    private var works: [GenerationItem] { studio.items }

    private func start() {
        guard let client = session.client, let workspace = session.workspace else { return }
        studio.start(client: client, workspaceID: workspace.id)
    }

    private func refresh() async {
        guard let client = session.client, let workspace = session.workspace else { return }
        await studio.refresh(client: client, workspaceID: workspace.id)
    }
}

/// 作品流里的一格:做完的是那张图 / 那段片;在做的是一块慢慢流动的品牌色(`Generating`),底下压着那句提示词和进度;
/// 失败的同一块底、去了色,底下说原因。圆角一档、没有描边 —— 一层只说一件事。
struct WorkCard: View {
    let item: GenerationItem

    var body: some View {
        ZStack(alignment: .bottomLeading) {
            switch item.status {
            case .done:
                if let cover = item.coverAssetID {
                    AssetImage(cover)
                }
            case let .running(progress):
                Generating()
                Caption(item.prompt, trailing: progress.map { $0.formatted(.percent.precision(.fractionLength(0))) }
                    ?? String(localized: "生成中", bundle: .module))
            case let .failed(reason):
                Generating(still: true)
                Caption(reason, symbol: "exclamationmark.circle.fill", tint: .red)
            case .stopped:
                Generating(still: true)
                Caption(String(localized: "已停止", bundle: .module), symbol: "stop.circle")
            }
        }
        .aspectRatio(item.kind == .image ? 3.0 / 4.0 : 9.0 / 16.0, contentMode: .fit)
        .overlay(alignment: .topTrailing) {
            if item.kind == .video, case .done = item.status {
                Image(systemName: "play.fill")
                    .font(.caption2)
                    .foregroundStyle(.white)
                    .padding(6)
                    .background(.black.opacity(0.35), in: .circle)
                    .padding(Spacing.block)
            }
        }
        .clipShape(.rect(cornerRadius: 16))
        .contentShape(.rect(cornerRadius: 16))
        .accessibilityElement(children: .combine)
        .accessibilityLabel(Text(item.prompt.isEmpty ? item.modelLabel : item.prompt))
    }
}

/// 「正在画」的底:品牌色的几块柔光慢慢挪动;失败 / 停下的是同一块底,不动、去了色。
struct Generating: View {
    var still = false

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30, paused: still)) { timeline in
            let t = still ? 0 : timeline.date.timeIntervalSinceReferenceDate
            MeshGradient(
                width: 3, height: 3,
                points: [
                    [0, 0], [0.5, 0], [1, 0],
                    [0, 0.5], [Float(0.5 + 0.18 * sin(t * 0.7)), Float(0.5 + 0.18 * cos(t * 0.5))], [1, 0.5],
                    [0, 1], [0.5, 1], [1, 1],
                ],
                colors: still
                    ? Array(repeating: Color.secondary.opacity(0.18), count: 9)
                    : [BrandPalette.indigo.opacity(0.45), BrandPalette.violet.opacity(0.3), BrandPalette.peach.opacity(0.25),
                       BrandPalette.indigo.opacity(0.3), BrandPalette.violet.opacity(0.45), BrandPalette.peach.opacity(0.3),
                       BrandPalette.violet.opacity(0.25), BrandPalette.peach.opacity(0.35), BrandPalette.peach.opacity(0.2)]
            )
        }
        .background(.background.secondary)
    }
}

/// 卡片底部的那一行字:提示词(或失败原因),右边是进度。
struct Caption: View {
    let text: String
    var trailing: String?
    var symbol: String?
    var tint: Color = .secondary

    init(_ text: String, trailing: String? = nil, symbol: String? = nil, tint: Color = .secondary) {
        self.text = text
        self.trailing = trailing
        self.symbol = symbol
        self.tint = tint
    }

    var body: some View {
        HStack(alignment: .lastTextBaseline, spacing: Spacing.inline + 2) {
            if let symbol {
                Image(systemName: symbol).foregroundStyle(tint)
            }
            Text(text).lineLimit(3)
            Spacer(minLength: Spacing.inline)
            if let trailing {
                Text(trailing).monospacedDigit().foregroundStyle(.secondary)
            }
        }
        .font(.footnote)
        .foregroundStyle(.primary)
        .padding(Spacing.section)
    }
}
