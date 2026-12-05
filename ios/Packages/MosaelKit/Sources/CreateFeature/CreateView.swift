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
    @Environment(NotificationRouter.self) private var notifications
    @State private var studio = StudioStore()
    @State private var path = NavigationPath()
    @State private var creating = false
    @State private var search = ""
    @State private var kindFilter: GenerationKind?
    @State private var showingBoards = false
    @Environment(ToastCenter.self) private var toasts

    public init() {}

    public var body: some View {
        NavigationStack(path: $path) {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Spacing.section) {
                    PageHeader(String(localized: "创作", bundle: .module),
                               subtitle: String(localized: "你的作品", bundle: .module)) {
                        Button { showingBoards = true } label: {
                            Label(String(localized: "画板", bundle: .module), systemImage: "rectangle.3.group")
                                .font(.subheadline.weight(.semibold))
                                .padding(.horizontal, Spacing.section)
                                .frame(height: 40)
                        }
                        .buttonStyle(.glass)
                        .accessibilityHint(Text("只读查看画板", bundle: .module))
                    }
                    .padding(.horizontal, Spacing.section)
                    OfflineNotice(studio.freshness)
                        .padding(.horizontal, Spacing.section)
                    if !studio.loaded {
                        //: 搜索与类型筛选先占着位(不可点),作品到了原地换上,版面不被往下推。
                        controls.disabled(true)
                        skeleton
                    } else if studio.items.isEmpty {
                        createEmpty(
                            icon: "sparkles",
                            title: String(localized: "写一句,出第一张", bundle: .module),
                            detail: String(localized: "点右下角「创作」,描述你想要的画面、挑一个模型;做好的作品都会出现在这里。", bundle: .module)
                        )
                    } else {
                        controls
                        if works.isEmpty {
                            createEmpty(
                                icon: "magnifyingglass",
                                title: String(localized: "没有匹配的作品", bundle: .module),
                                detail: String(localized: "换个词,或者切换作品类型。", bundle: .module)
                            ) {
                                Button(String(localized: "清除筛选", bundle: .module)) {
                                    search = ""
                                    kindFilter = nil
                                }
                                .font(.footnote.weight(.medium))
                            }
                        } else {
                            if studio.hasEarlier || studio.loadingEarlier {
                                Button {
                                    Task { await loadEarlier() }
                                } label: {
                                    HStack(spacing: Spacing.inline) {
                                        if studio.loadingEarlier { ProgressView().controlSize(.small) }
                                        Text(studio.loadingEarlier
                                             ? String(localized: "正在读取更早的作品…", bundle: .module)
                                             : String(localized: "显示更早的作品", bundle: .module))
                                    }
                                    .font(.footnote.weight(.medium))
                                    .frame(maxWidth: .infinity)
                                    .frame(height: 40)
                                }
                                .buttonStyle(.glass)
                                .disabled(studio.loadingEarlier)
                                .padding(.horizontal, Spacing.section)
                            }
                            //: 瀑布流:图(3:4)和片(9:16)高矮不一,两列各自往下排,每件放进当前更矮的那一列 —— 不按行对齐,也就没有错位和留白。
                            HStack(alignment: .top, spacing: Spacing.block) {
                                ForEach(Array(Self.columns(works).enumerated()), id: \.offset) { _, column in
                                    LazyVStack(spacing: Spacing.block) {
                                        ForEach(column) { item in
                                            NavigationLink(value: item) { WorkCard(item: item) }
                                                .buttonStyle(.plain)
                                        }
                                    }
                                }
                            }
                            .padding(.horizontal, Spacing.section)
                        }
                    }
                }
                .padding(.top, Spacing.block)
                .padding(.bottom, 72)
                .animation(SkeletonMotion.reveal, value: studio.loaded)
            }
            .background(Color.mosaelPageBackground.ignoresSafeArea())
            .scrollDismissesKeyboard(.interactively)
            .toolbar(.hidden, for: .navigationBar)
            .navigationDestination(for: GenerationItem.self) { item in
                WorkDetailView(item: item, studio: studio)
            }
            //: 点开了「任务完成」的通知(ADR 0121 §4):作品流读到那件作品就直接打开它。
            .onChange(of: openedWork, initial: true) { _, item in
                guard let item else { return }
                path = NavigationPath([item])
                notifications.finish()
            }
            .sheet(isPresented: $showingBoards) {
                BoardsView()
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
        //: 网络回来了:重新开始轮询,立刻刷一次(断网时轮询放慢到 20 秒)。
        .onChange(of: session.network.reconnects) { _, _ in start() }
        .onChange(of: jobs.jobs) { _, latest in studio.apply(jobs: latest) }
        .onChange(of: studio.failure) { _, failure in
            if failure != nil, let message = studio.takeFailure() { toasts.show(message, style: .failure) }
        }
        .onDisappear { studio.stop() }
    }

    /// 第一页还没到:两列高矮不一的骨架,和作品流同一个形状。单独拆出来,避免整个 body 的类型检查被这组
    /// 嵌套 ForEach 拖到超时(iOS CI 上编译器会直接放弃这个表达式)。
    private static let skeletonColumns: [[CGFloat]] = [
        [WorkCard.aspectRatio(of: .image), WorkCard.aspectRatio(of: .video)],
        [WorkCard.aspectRatio(of: .video), WorkCard.aspectRatio(of: .image)],
    ]

    private var skeleton: some View {
        HStack(alignment: .top, spacing: Spacing.block) {
            ForEach(Array(Self.skeletonColumns.enumerated()), id: \.offset) { _, column in
                VStack(spacing: Spacing.block) {
                    ForEach(Array(column.enumerated()), id: \.offset) { _, ratio in
                        //: 和 `WorkCard` 同一个定高方式与圆角(先占比例,再把骨架叠进去)。
                        Color.clear
                            .aspectRatio(ratio, contentMode: .fit)
                            .overlay { SkeletonBlock(cornerRadius: 16) }
                    }
                }
            }
        }
        .padding(.horizontal, Spacing.section)
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            SearchField(String(localized: "搜索作品", bundle: .module), text: $search)
            HStack(spacing: Spacing.block) {
                kindChip(String(localized: "全部", bundle: .module), kind: nil)
                kindChip(String(localized: "图片", bundle: .module), kind: .image)
                kindChip(String(localized: "视频", bundle: .module), kind: .video)
                kindChip(String(localized: "音频", bundle: .module), kind: .audio)
            }
        }
        .padding(.horizontal, Spacing.section)
    }

    private func kindChip(_ title: String, kind: GenerationKind?) -> some View {
        FilterChip(title, isSelected: kindFilter == kind) {
            kindFilter = kind
        }
    }

    private func createEmpty(icon: String, title: String, detail: String, @ViewBuilder action: () -> some View = { EmptyView() }) -> some View {
        VStack(spacing: Spacing.block) {
            Image(systemName: icon).font(.title2).foregroundStyle(.tertiary)
            Text(title).font(.headline)
            Text(detail)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            action()
        }
        .frame(maxWidth: .infinity)
        .padding(.horizontal, Spacing.section + 8)
        .padding(.vertical, 56)
    }

    /// 通知要打开的那件作品(在当前工作区、且作品流里已经有它)。
    private var openedWork: GenerationItem? {
        notifications.workJob(in: session.workspace?.id).flatMap { studio.item(forJob: $0) }
    }

    private var works: [GenerationItem] {
        let needle = search.trimmingCharacters(in: .whitespacesAndNewlines)
        return studio.items.filter { item in
            (kindFilter == nil || item.kind == kindFilter)
                && (needle.isEmpty
                    || item.prompt.localizedCaseInsensitiveContains(needle)
                    || item.modelLabel.localizedCaseInsensitiveContains(needle))
        }
    }

    /// 按顺序把作品分进两列:每件放进当前更矮的那一列(高度按卡片比例算,宽度两列一样)。
    static func columns(_ items: [GenerationItem]) -> [[GenerationItem]] {
        var columns: [[GenerationItem]] = [[], []]
        var heights: [Double] = [0, 0]
        for item in items {
            let shorter = heights[0] <= heights[1] ? 0 : 1
            columns[shorter].append(item)
            heights[shorter] += 1 / WorkCard.aspectRatio(of: item.kind)
        }
        return columns
    }

    private func start() {
        guard let connection = session.connection, let workspace = session.workspace else { return }
        studio.start(connection: connection, workspaceID: workspace.id)
    }

    private func refresh() async {
        guard let connection = session.connection, let workspace = session.workspace else { return }
        await studio.refresh(connection: connection, workspaceID: workspace.id)
    }

    private func loadEarlier() async {
        guard let connection = session.connection, let workspace = session.workspace else { return }
        await studio.loadEarlier(connection: connection, workspaceID: workspace.id)
    }
}

/// 作品流里的一格。四种状态一眼分得开,但外形一样(同一个比例、同一档圆角,没有描边 —— 一层只说一件事):
/// - **做完**:就是那张图 / 那段片(片在右上角带一个播放记号);
/// - **在做**:一块慢慢流动的品牌色,底下是那句提示词和一条细进度;
/// - **失败**:淡淡的红底,当中一个警告记号和「生成失败」,底下两行原因(点开看全文);
/// - **停下**:中性的灰底,停止记号和「已停止」—— 是人自己按的,不画成失败(ADR 0049)。
struct WorkCard: View {
    let item: GenerationItem

    /// 失败那一面的底:浅色下一层淡红就够,深色下要浓一点才看得出不是一块黑。
    static let failureTint = Color(uiColor: UIColor { traits in
        UIColor.systemRed.withAlphaComponent(traits.userInterfaceStyle == .dark ? 0.2 : 0.08)
    })

    static func aspectRatio(of kind: GenerationKind) -> Double {
        switch kind {
        case .image: 3.0 / 4.0
        case .video: 9.0 / 16.0
        case .audio: 1.0
        }
    }

    var body: some View {
        //: 先按比例占好位,内容叠上去、裁在圆角里:图片按自己的比例铺满(fill)也撑不大这一格。
        Color.clear
            .aspectRatio(Self.aspectRatio(of: item.kind), contentMode: .fit)
            .overlay { content }
            .clipShape(.rect(cornerRadius: 16))
            .contentShape(.rect(cornerRadius: 16))
            .accessibilityElement(children: .combine)
            .accessibilityLabel(Text(item.prompt.isEmpty ? item.modelLabel : item.prompt))
    }

    @ViewBuilder private var content: some View {
        switch item.status {
        case .done:
            if item.kind == .audio, item.coverAssetID != nil {
                AudioArtwork(prompt: item.prompt, modelLabel: item.modelLabel)
            } else if let cover = item.coverAssetID {
                AssetImage(cover)
                    .overlay(alignment: .topTrailing) {
                        if item.kind == .video {
                            Image(systemName: "play.fill")
                                .font(.caption2)
                                .foregroundStyle(.white)
                                .padding(6)
                                .background(.black.opacity(0.35), in: .circle)
                                .padding(Spacing.block)
                        }
                    }
            }
        case let .running(progress):
            Generating()
                .overlay(alignment: .bottom) { RunningCaption(prompt: item.prompt, progress: progress) }
        case let .failed(reason):
            StateFace(symbol: "exclamationmark.triangle.fill", tint: .red,
                      title: String(localized: "生成失败", bundle: .module), detail: reason)
                .background(Self.failureTint)
        case .stopped:
            StateFace(symbol: "stop.circle", tint: .secondary,
                      title: String(localized: "已停止", bundle: .module), detail: item.prompt)
                .background(.quaternary)
        }
    }
}

/// 音频作品的一格:没有可看的静帧,用一块品牌色 + 波形给「这是一段声音」一个明确的脸。
/// 播放留给详情页(素材代理要下载),这里不要把一张图假装成音频封面。
struct AudioArtwork: View {
    let prompt: String
    let modelLabel: String

    var body: some View {
        ZStack(alignment: .bottomLeading) {
            LinearGradient(
                colors: [Color.mosaelAccent.opacity(0.85), Color(red: 0.76, green: 0.50, blue: 0.94)],
                startPoint: .topLeading, endPoint: .bottomTrailing
            )
            Image(systemName: "waveform")
                .font(.system(size: 54, weight: .semibold))
                .foregroundStyle(.white.opacity(0.28))
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            VStack(alignment: .leading, spacing: Spacing.inline) {
                Text(prompt.isEmpty ? String(localized: "音频", bundle: .module) : prompt)
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.white)
                    .lineLimit(3)
                Text(modelLabel)
                    .font(.caption2)
                    .foregroundStyle(.white.opacity(0.72))
                    .lineLimit(1)
            }
            .padding(Spacing.block)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// 失败 / 停下的那一面:当中一个记号和一句结论,底下两行细节(原因,或那句提示词)。
struct StateFace: View {
    let symbol: String
    let tint: Color
    let title: String
    let detail: String

    var body: some View {
        VStack(spacing: Spacing.block) {
            Spacer(minLength: 0)
            Image(systemName: symbol).font(.title2).foregroundStyle(tint)
            Text(title).font(.subheadline.weight(.semibold))
            Spacer(minLength: 0)
            if !detail.isEmpty {
                Text(detail)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
                    .multilineTextAlignment(.center)
            }
        }
        .padding(Spacing.section)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// 在做的那一格底下:那句提示词(两行),和一条细进度 —— 报了进度就是实的,没报就是来回流动的一截。
struct RunningCaption: View {
    let prompt: String
    let progress: Double?

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            if !prompt.isEmpty {
                Text(prompt).font(.footnote).lineLimit(2)
            }
            HStack(spacing: Spacing.block) {
                if let progress {
                    ProgressView(value: progress).tint(.white)
                    Text(progress, format: .percent.precision(.fractionLength(0)))
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                } else {
                    IndeterminateBar()
                    Text("生成中", bundle: .module).font(.caption2).foregroundStyle(.secondary)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(Spacing.section)
    }
}

/// 没报进度时的那条:一截亮色在轨道上来回走 —— 说「在做」,而不是一条空轨道(那读起来像卡在 0%)。
struct IndeterminateBar: View {
    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30)) { timeline in
            let phase = (sin(timeline.date.timeIntervalSinceReferenceDate * 2.2) + 1) / 2
            GeometryReader { track in
                let width = track.size.width * 0.35
                Capsule().fill(.white.opacity(0.25))
                    .overlay(alignment: .leading) {
                        Capsule().fill(.white)
                            .frame(width: width)
                            .offset(x: (track.size.width - width) * phase)
                    }
            }
        }
        .frame(height: 4)
        .accessibilityHidden(true)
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
