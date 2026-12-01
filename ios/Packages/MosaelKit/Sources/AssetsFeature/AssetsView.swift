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

    public init() {}

    public var body: some View {
        NavigationStack {
            ScrollView {
                if let failure = library.failure {
                    Label(failure, systemImage: "exclamationmark.triangle.fill").font(.callout).foregroundStyle(.red)
                }
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 2), count: 3), spacing: 2) {
                    ForEach(library.assets) { asset in
                        AssetCell(asset: asset)
                            .onAppear {
                                //: 滚到最后一格就接着取下一页(后端按 next_cursor 分页),不一次拉全库。
                                if asset.id == library.assets.last?.id { Task { await loadMore() } }
                            }
                    }
                }
            }
            .overlay {
                if library.assets.isEmpty, library.failure == nil {
                    ContentUnavailableView {
                        Label(String(localized: "素材库是空的", bundle: .module), systemImage: "photo.on.rectangle")
                    } description: {
                        Text("从相册传几张进来,或者去创作页生成。", bundle: .module)
                    }
                }
            }
            .navigationTitle(Text("素材", bundle: .module))
            .toolbar {
                ToolbarItem(placement: .principal) {
                    Picker(selection: Binding(get: { library.kind }, set: { library.kind = $0; Task { await refresh() } })) {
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
        .task(id: session.workspace?.id) { await refresh() }
    }

    private func refresh() async {
        guard let client = session.client, let workspace = session.workspace else { return }
        await library.refresh(client: client, workspaceID: workspace.id)
    }

    private func loadMore() async {
        guard let client = session.client, let workspace = session.workspace else { return }
        await library.loadMore(client: client, workspaceID: workspace.id)
    }

    private func importItems(_ items: [PhotosPickerItem]) {
        guard !items.isEmpty, let client = session.client, let workspace = session.workspace else { return }
        picks = []
        importing = true
        Task {
            defer { importing = false }
            for item in items {
                let video = item.supportedContentTypes.contains { $0.conforms(to: .movie) }
                guard let data = try? await item.loadTransferable(type: Data.self) else { continue }
                _ = try? await library.importFile(client: client, workspaceID: workspace.id, data: data,
                                                  filename: "\(video ? "video" : "photo")-\(UUID().uuidString.prefix(8)).\(video ? "mov" : "jpg")",
                                                  contentType: video ? "video/quicktime" : "image/jpeg")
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
