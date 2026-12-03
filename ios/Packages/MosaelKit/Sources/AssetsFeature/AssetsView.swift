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
    @Environment(ToastCenter.self) private var toasts

    public init() {}

    public var body: some View {
        NavigationStack {
            ScrollView {
                if !library.loaded {
                    SkeletonGrid()
                }
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 2), count: 3), spacing: 2) {
                    ForEach(library.assets) { asset in
                        AssetCell(asset: asset)
                            .previewOnTap(asset.kind == .image ? .asset(asset.id) : nil, gallery: imageGallery)
                    }
                }
                //: 下一页的触发器和骨架都在网格底部:内容不够一屏会自动接着取,
                //: 取的时候看到的是下一排格子,而不是一个不动的「到底了」。
                if library.hasMore || library.loadingMore {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 2), count: 3), spacing: 2) {
                        if library.loadingMore {
                            ForEach(0..<6, id: \.self) { _ in
                                SkeletonBlock(cornerRadius: 0).aspectRatio(1, contentMode: .fit)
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
            .overlay {
                if library.loaded, library.assets.isEmpty {
                    if library.query.isEmpty, library.kind == nil {
                        ContentUnavailableView {
                            Label(String(localized: "素材库是空的", bundle: .module), systemImage: "photo.on.rectangle")
                        } description: {
                            Text("从相册传几张进来,或者去创作页生成。", bundle: .module)
                        }
                    } else {
                        ContentUnavailableView {
                            Label(String(localized: "没有匹配的素材", bundle: .module), systemImage: "magnifyingglass")
                        } description: {
                            Text("换个词,或者清除种类筛选。", bundle: .module)
                        } actions: {
                            Button(String(localized: "清除筛选", bundle: .module)) {
                                search = ""
                                library.query = ""
                                library.kind = nil
                                library.resetForFilter()
                                Task { await refresh() }
                            }
                        }
                    }
                }
            }
            .navigationTitle(Text("素材", bundle: .module))
            .searchable(text: $search, prompt: Text("搜索素材", bundle: .module))
            .toolbar {
                ToolbarItem(placement: .principal) {
                    Picker(selection: Binding(get: { library.kind }, set: { library.kind = $0; library.resetForFilter(); Task { await refresh() } })) {
                        Text("全部", bundle: .module).tag(AssetSummary.Kind?.none)
                        Text("图片", bundle: .module).tag(AssetSummary.Kind?.some(.image))
                        Text("视频", bundle: .module).tag(AssetSummary.Kind?.some(.video))
                        Text("音频", bundle: .module).tag(AssetSummary.Kind?.some(.audio))
                    } label: {
                        Text("种类", bundle: .module)
                    }
                    .pickerStyle(.segmented)
                    .fixedSize()
                }
                ToolbarItem(placement: .topBarTrailing) {
                    PhotosPicker(selection: $picks, maxSelectionCount: 20, matching: .any(of: [.images, .videos])) {
                        if importing { ProgressView() } else { Image(systemName: "plus") }
                    }
                    .accessibilityLabel(Text("从相册导入", bundle: .module))
                }
            }
            .refreshable { await refresh() }
            .onChange(of: picks) { _, items in importItems(items) }
        }
        .tint(.mosaelAccent)
        .task(id: session.workspaces.map(\.id).joined(separator: ",")) { await refresh() }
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

    /// 全屏里上下滑翻的是**眼下这份素材清单里的图片**,不是整个工作区。
    private var imageGallery: [PreviewImage] {
        library.assets.compactMap { $0.kind == .image ? .asset($0.id) : nil }
    }

    private func refresh() async {
        guard let client = session.client, !session.workspaces.isEmpty else { return }
        await library.refresh(client: client, workspaces: session.workspaces)
    }

    private func loadMore() async {
        guard let client = session.client, !session.workspaces.isEmpty else { return }
        await library.loadMore(client: client, workspaces: session.workspaces)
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
    }
}
