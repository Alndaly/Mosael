import MosaelCore
import MosaelUI
import SwiftUI

/// 画板的只读副本。移动端不编辑画布;这里只把账号下、当前工作区的画板列出来,点开看整张画布。
struct BoardsView: View {
    @Environment(SessionStore.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var store = BoardStore()

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Spacing.section) {
                    if !store.loaded {
                        ForEach(0..<5, id: \.self) { _ in SkeletonRow(leading: 64) }
                    } else if store.summaries.isEmpty {
                        empty
                    } else {
                        MeGroupedPanel {
                            ForEach(Array(store.summaries.enumerated()), id: \.element.id) { index, board in
                                NavigationLink(value: board) {
                                    BoardRow(board: board)
                                }
                                .buttonStyle(.plain)
                                if index < store.summaries.count - 1 { Divider().padding(.leading, 84) }
                            }
                        }
                    }
                }
                .padding(Spacing.section)
            }
            .background(Color.mosaelPageBackground.ignoresSafeArea())
            .navigationTitle(Text("画板", bundle: .module))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button(String(localized: "完成", bundle: .module)) { dismiss() }
                }
            }
            .navigationDestination(for: BoardSummary.self) { board in
                BoardReadOnlyView(board: board, store: store)
            }
            .refreshable { await load() }
            .task { await load() }
        }
    }

    private var empty: some View {
        VStack(spacing: Spacing.block) {
            Image(systemName: "rectangle.3.group").font(.title2).foregroundStyle(.tertiary)
            Text("还没有画板", bundle: .module).font(.headline)
            Text("在电脑上创建一张画板,它会出现在这里。", bundle: .module)
                .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 56)
    }

    private func load() async {
        guard let client = session.client, !session.workspaces.isEmpty else { return }
        await store.load(client: client, workspaces: session.workspaces)
    }
}

private struct BoardRow: View {
    let board: BoardSummary

    var body: some View {
        HStack(spacing: Spacing.section) {
            BoardThumb(board: board)
                .frame(width: 64, height: 64)

            VStack(alignment: .leading, spacing: Spacing.inline + 1) {
                Text(board.name).font(.body.weight(.medium)).lineLimit(1)
                Text([
                    board.workspaceName,
                    String(localized: "\(board.itemCount) 个元素", bundle: .module),
                    board.updatedAt.formatted(.relative(presentation: .named)),
                ].joined(separator: " · "))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
            Image(systemName: "chevron.right")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.tertiary)
        }
        .padding(.horizontal, Spacing.section)
        .padding(.vertical, Spacing.block + 2)
        .contentShape(.rect)
    }
}

private struct BoardThumb: View {
    let board: BoardSummary

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 12, style: .continuous).fill(.quaternary)
            if let asset = board.preview.first(where: { $0.assetID != nil })?.assetID {
                AssetImage(asset, variant: .thumbnail, contentMode: .fill)
                    .frame(width: 64, height: 64)
                    .clipped()
            } else if let text = board.preview.compactMap(\.text).first {
                Text(text).font(.caption2).lineLimit(4).padding(Spacing.inline)
            } else {
                Image(systemName: "rectangle.3.group").foregroundStyle(.secondary)
            }
        }
        .frame(width: 64, height: 64)
        .clipShape(.rect(cornerRadius: 12))
    }
}

/// 打开一张画板:只读。整张画布按原坐标摆在可横竖滚动的面里,图片用素材库的预览。
private struct BoardReadOnlyView: View {
    @Environment(SessionStore.self) private var session
    let board: BoardSummary
    let store: BoardStore

    var body: some View {
        Group {
            if let document = store.document, document.id == board.id {
                BoardCanvasView(canvas: document.canvas)
            } else if store.documentLoading {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ContentUnavailableView {
                    Label(String(localized: "画板打不开", bundle: .module), systemImage: "exclamationmark.triangle")
                } description: {
                    Text(store.failure ?? String(localized: "请稍后重试", bundle: .module))
                }
            }
        }
        .background(Color.mosaelPageBackground.ignoresSafeArea())
        .navigationTitle(board.name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Text("只读", bundle: .module)
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, Spacing.block)
                    .padding(.vertical, Spacing.inline)
                    .background(.quaternary, in: .capsule)
            }
        }
        .task(id: board.id) {
            guard let client = session.client, store.document?.id != board.id else { return }
            await store.open(client: client, summary: board)
        }
    }
}

private struct BoardCanvasView: View {
    let canvas: BoardCanvas

    private let padding: Double = 80

    private var bounds: (minX: Double, minY: Double, width: Double, height: Double) {
        guard !canvas.items.isEmpty else { return (0, 0, 400, 300) }
        let minX = canvas.items.map(\.x).min() ?? 0
        let minY = canvas.items.map(\.y).min() ?? 0
        let maxX = canvas.items.map { $0.x + ($0.width ?? 240) }.max() ?? 400
        let maxY = canvas.items.map { $0.y + ($0.height ?? 160) }.max() ?? 300
        return (minX, minY, max(1, maxX - minX), max(1, maxY - minY))
    }

    var body: some View {
        GeometryReader { proxy in
            let contentWidth = bounds.width + padding * 2
            let contentHeight = bounds.height + padding * 2
            //: 画板坐标可能从几千开始、也可能整体偏右。默认按宽度缩到一屏,先看到全貌;
            //: 不把初始滚动位置丢在一个没有内容的左上角。
            let fit = min(1, max(0.06, (proxy.size.width - Spacing.section * 2) / contentWidth))

            ScrollView([.horizontal, .vertical]) {
                ZStack(alignment: .topLeading) {
                    Canvas { context, _ in
                        let centers = Dictionary(uniqueKeysWithValues: canvas.items.map {
                            ($0.id, CGPoint(x: $0.x - bounds.minX + padding, y: $0.y - bounds.minY + padding))
                        })
                        for edge in canvas.edges {
                            guard let source = centers[edge.source], let target = centers[edge.target] else { continue }
                            var path = Path()
                            path.move(to: source)
                            path.addLine(to: target)
                            context.stroke(path, with: .color(.secondary.opacity(0.35)), lineWidth: 1.5)
                        }
                    }
                    .frame(width: contentWidth, height: contentHeight)

                    ForEach(canvas.items) { item in
                        BoardItemView(item: item, bounds: bounds, padding: padding)
                            .frame(width: item.width ?? 240, height: item.height ?? 160)
                            .position(
                                x: item.x - bounds.minX + padding + (item.width ?? 240) / 2,
                                y: item.y - bounds.minY + padding + (item.height ?? 160) / 2
                            )
                    }
                }
                .frame(width: contentWidth, height: contentHeight)
                .scaleEffect(fit, anchor: .topLeading)
                .frame(width: contentWidth * fit, height: contentHeight * fit, alignment: .topLeading)
            }
            .overlay {
                if canvas.items.isEmpty {
                    ContentUnavailableView {
                        Label(String(localized: "空画板", bundle: .module), systemImage: "rectangle.3.group")
                    }
                }
            }
        }
    }
}

private struct BoardItemView: View {
    let item: BoardCanvasItem
    let bounds: (minX: Double, minY: Double, width: Double, height: Double)
    let padding: Double

    var body: some View {
        Group {
            if let asset = item.assetID, item.kind == "image" || item.kind == "video" {
                AssetImage(asset, variant: .preview, contentMode: .fill)
                    .overlay(alignment: .topTrailing) {
                        if item.kind == "video" {
                            Image(systemName: "play.fill")
                                .font(.caption2)
                                .foregroundStyle(.white)
                                .padding(6)
                                .background(.black.opacity(0.4), in: .circle)
                                .padding(Spacing.block)
                        }
                    }
                    .previewOnTap(item.kind == "image" ? .asset(asset) : nil)
            } else if item.kind == "note" || item.text != nil {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(.background.secondary)
                    .overlay(alignment: .topLeading) {
                        ScrollView {
                            Text(item.text ?? item.title ?? "")
                                .font(.callout)
                                .padding(Spacing.section)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
            } else {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(.background.secondary)
                    .overlay {
                        VStack(spacing: Spacing.block) {
                            Image(systemName: symbol).font(.title3).foregroundStyle(.secondary)
                            Text(item.title ?? item.kind).font(.caption.weight(.medium)).lineLimit(2)
                            if let text = item.text { Text(text).font(.caption2).foregroundStyle(.secondary).lineLimit(3) }
                        }
                        .padding(Spacing.section)
                    }
            }
        }
        .clipShape(.rect(cornerRadius: 12))
        .contentShape(.rect(cornerRadius: 12))
    }

    private var symbol: String {
        switch item.kind {
        case "audio": "waveform"
        case "video": "film"
        case "sequence": "film.stack"
        case "text": "textformat"
        default: "square.dashed"
        }
    }
}

/// 和「我的」同一种整面:只画一圈底色,里面用分隔线分组。
private struct MeGroupedPanel<Content: View>: View {
    @ViewBuilder let content: Content
    init(@ViewBuilder content: () -> Content) { self.content = content() }

    var body: some View {
        VStack(spacing: 0) { content }
            .background(Color.mosaelPanelBackground, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
    }
}
