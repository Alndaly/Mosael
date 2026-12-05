import MosaelCore
import MosaelUI
import PhotosUI
import SwiftUI

/// 素材(ADR 0114 §6 第 4 步):三列方格,上面按种类筛;右上角从相册传进来(和网页端「导入」同一个接口)。
public struct AssetsView: View {
    @Environment(SessionStore.self) private var session
    @State private var library = AssetLibrary()
    @State private var picks: [PhotosPickerItem] = []
    @State private var importing = false
    @State private var search = ""
    @State private var mediaAsset: AssetSummary?
    @Environment(ToastCenter.self) private var toasts

    public init() {}

    public var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Spacing.section) {
                    header
                    OfflineNotice(library.freshness)
                        .padding(.horizontal, Spacing.section)
                    controls
                    grid
                }
                .animation(SkeletonMotion.reveal, value: library.loaded)
                //: PageHeader 自己有一档顶部留白;这里再补同档容器留白,和创作 / 对话 / 我的保持同一条顶线。
                .padding(.top, Spacing.block)
                .padding(.bottom, 72)
            }
            .background(Color.mosaelPageBackground.ignoresSafeArea())
            .scrollDismissesKeyboard(.interactively)
            .toolbar(.hidden, for: .navigationBar)
            .refreshable { await refresh() }
            .onChange(of: picks) { _, items in importItems(items) }
            .fullScreenCover(item: $mediaAsset) { asset in
                LibraryMediaViewer(asset: asset)
            }
        }
        .tint(.mosaelAccent)
        .task(id: session.workspaces.map(\.id).joined(separator: ",")) { await refresh() }
        .onChange(of: session.network.reconnects) { _, _ in Task { await refresh() } }
        //: 输入时停 250ms 再问服务端;q 匹配名称 / 原始文件名 / 标签(后端 listing 的同一份)。
        .task(id: search) {
            let value = search.trimmingCharacters(in: .whitespacesAndNewlines)
            guard value != library.query else { return }
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled else { return }
            library.query = value
            library.resetForFilter()
            await refresh()
        }
        .onChange(of: library.failure) { _, failure in
            if failure != nil, let message = library.takeFailure() { toasts.show(message, style: .failure) }
        }
    }

    private var header: some View {
        PageHeader(
            String(localized: "素材", bundle: .module),
            subtitle: String(localized: "图片、视频和音频", bundle: .module)
        ) {
            PhotosPicker(selection: $picks, maxSelectionCount: 20, matching: .any(of: [.images, .videos])) {
                Label(String(localized: "导入", bundle: .module), systemImage: "plus")
                    .font(.subheadline.weight(.semibold))
                    .padding(.horizontal, Spacing.section)
                    .frame(height: 40)
            }
            .buttonStyle(.glass)
            .disabled(importing)
            .accessibilityLabel(Text("从相册导入", bundle: .module))
            .overlay {
                if importing { ProgressView().tint(.primary) }
            }
        }
        .padding(.horizontal, Spacing.section)
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            SearchField(String(localized: "搜索素材", bundle: .module), text: $search)
            HStack(spacing: Spacing.block) {
                kindChip(String(localized: "全部", bundle: .module), kind: nil)
                kindChip(String(localized: "图片", bundle: .module), kind: .image)
                kindChip(String(localized: "视频", bundle: .module), kind: .video)
                kindChip(String(localized: "音频", bundle: .module), kind: .audio)
            }
        }
        .padding(.horizontal, Spacing.section)
        .zIndex(2)
    }

    private func kindChip(_ title: String, kind: AssetSummary.Kind?) -> some View {
        FilterChip(title, isSelected: library.kind == kind) {
            guard library.kind != kind else { return }
            library.kind = kind
            library.resetForFilter()
            Task { await refresh() }
        }
    }

    @ViewBuilder
    private var grid: some View {
        if !library.loaded {
            SkeletonGrid()
                .padding(.horizontal, 2)
        } else if library.assets.isEmpty {
            emptyState
        } else {
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 2), count: 3), spacing: 2) {
                ForEach(library.assets) { asset in
                    AssetCell(asset: asset)
                        .previewOnTap(asset.kind == .image ? .asset(asset.id) : nil, gallery: imageGallery)
                        .onTapGesture {
                            if asset.kind != .image { mediaAsset = asset }
                        }
                }
            }

            if library.hasMore || library.loadingMore {
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 2), count: 3), spacing: 2) {
                    if library.loadingMore {
                        ForEach(0..<6, id: \.self) { _ in
                            //: 和 `SkeletonGrid` / `AssetCell` 同一个定高方式,否则在 LazyVGrid 里塌成 0。
                            Color.clear
                                .aspectRatio(1, contentMode: .fit)
                                .overlay { SkeletonBlock(cornerRadius: 0) }
                        }
                    } else {
                        Color.clear.frame(height: 1)
                    }
                }
                .onAppear {
                    guard !library.loadingMore else { return }
                    Task { await loadMore() }
                }
            }
        }
    }

    private var emptyState: some View {
        VStack(spacing: Spacing.block) {
            Image(systemName: library.query.isEmpty && library.kind == nil ? "photo.on.rectangle" : "magnifyingglass")
                .font(.title2)
                .foregroundStyle(.tertiary)
            Text(library.query.isEmpty && library.kind == nil
                 ? String(localized: "素材库是空的", bundle: .module)
                 : String(localized: "没有匹配的素材", bundle: .module))
                .font(.headline)
            Text(library.query.isEmpty && library.kind == nil
                 ? String(localized: "从相册传几张进来,或者去创作页生成。", bundle: .module)
                 : String(localized: "换个词,或者清除种类筛选。", bundle: .module))
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            if !library.query.isEmpty || library.kind != nil {
                Button(String(localized: "清除筛选", bundle: .module)) {
                    search = ""
                    library.query = ""
                    library.kind = nil
                    library.resetForFilter()
                    Task { await refresh() }
                }
                .font(.footnote.weight(.medium))
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.horizontal, Spacing.section + 8)
        .padding(.vertical, 48)
    }

    /// 全屏里上下滑翻的是**眼下这份素材清单里的图片**,不是整个工作区。
    private var imageGallery: [PreviewImage] {
        library.assets.compactMap { $0.kind == .image ? .asset($0.id) : nil }
    }

    private func refresh() async {
        guard let connection = session.connection, !session.workspaces.isEmpty else { return }
        await library.refresh(connection: connection, workspaces: session.workspaces)
    }

    private func loadMore() async {
        guard let connection = session.connection, !session.workspaces.isEmpty else { return }
        await library.loadMore(connection: connection, workspaces: session.workspaces)
    }

    /// 逐个传;传完说一声「导入了几个」(有失败的说失败的那句),不在页面上挂一行字。
    private func importItems(_ items: [PhotosPickerItem]) {
        guard !items.isEmpty, let client = session.client, let workspace = session.workspace else { return }
        picks = []
        importing = true
        Task {
            defer { importing = false }
            var imported = 0
            var lastFailure: String?
            for item in await PickedFiles.items(from: items) {
                do {
                    try await library.importFile(client: client, workspaceID: workspace.id, item: item)
                    imported += 1
                } catch {
                    lastFailure = error.userMessage
                }
            }
            if imported > 0 { await refresh() }
            if let lastFailure {
                toasts.show(imported > 0 ? String(localized: "导入了 \(imported) 个,有的没传上去:\(lastFailure)", bundle: .module) : lastFailure,
                            style: .failure)
            } else if imported > 0 {
                toasts.show(String(localized: "已导入 \(imported) 个", bundle: .module), style: .success)
            }
        }
    }
}

struct AssetCell: View {
    let asset: AssetSummary

    var body: some View {
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                if asset.kind == .audio {
                    ZStack {
                        Rectangle().fill(.quaternary)
                        Image(systemName: "waveform").font(.title2).foregroundStyle(.secondary)
                    }
                } else {
                    AssetImage(asset.id)
                }
            }
            .clipped()
            .contentShape(.rect)
            .overlay(alignment: .bottomLeading) {
                HStack(spacing: Spacing.inline) {
                    if asset.kind == .video { Image(systemName: "play.fill") }
                    if asset.aiGenerated { Image(systemName: "sparkles") }
                }
                .font(.caption2)
                .foregroundStyle(.white)
                .shadow(radius: 2)
                .padding(Spacing.inline + 2)
            }
            .accessibilityLabel(Text(asset.name))
            .accessibilityAddTraits(.isButton)
    }
}

/// 素材库里的视频 / 音频全屏。图片仍走 `ImageViewer`;这两种没有可缩放的静帧,
/// 直接给全屏播放器,而不是让它们变成不可点的格子。
private struct LibraryMediaViewer: View {
    @Environment(SessionStore.self) private var session
    @Environment(\.dismiss) private var dismiss
    let asset: AssetSummary

    @State private var url: URL?
    @State private var failed = false

    var body: some View {
        ZStack(alignment: .topLeading) {
            if let url {
                if asset.kind == .video {
                    FullscreenVideoPlayer(url: url, title: asset.name)
                } else {
                    FullscreenAudioPlayer(url: url, title: asset.name)
                }
            } else if failed {
                ZStack {
                    Color.black.ignoresSafeArea()
                    ContentUnavailableView {
                        Label(String(localized: "素材打不开", bundle: .module), systemImage: "exclamationmark.triangle")
                    } description: {
                        Text(asset.name)
                    } actions: {
                        Button(String(localized: "返回素材库", bundle: .module)) { dismiss() }
                            .buttonStyle(.borderedProminent)
                    }
                    .foregroundStyle(.white)
                }
            } else {
                ZStack {
                    Color.black.ignoresSafeArea()
                    VStack(spacing: Spacing.block) {
                        ProgressView().tint(.white)
                        Text("正在准备播放…", bundle: .module)
                            .font(.footnote)
                            .foregroundStyle(.white.opacity(0.7))
                    }
                }
            }

            //: 下载 / 转码可能很久,这一层必须随时能退:别让人卡在一块全屏黑底上。
            if url == nil {
                Button { dismiss() } label: {
                    Label(String(localized: "取消", bundle: .module), systemImage: "xmark")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(.white)
                        .padding(.horizontal, Spacing.block + 2)
                        .padding(.vertical, Spacing.inline + 2)
                        .background(.black.opacity(0.38), in: .capsule)
                }
                .buttonStyle(.plain)
                .padding(Spacing.section)
                .accessibilityLabel(Text("取消播放", bundle: .module))
            }
        }
        .task { await load() }
    }

    private func load() async {
        guard let connection = session.connection else {
            failed = true
            return
        }
        do {
            let detail = try await AssetBytes.shared.detail(connection: connection, assetID: asset.id)
            url = try await AssetBytes.shared.mediaFile(
                connection: connection, assetID: asset.id, detail: detail
            )
        } catch {
            failed = true
        }
    }
}
