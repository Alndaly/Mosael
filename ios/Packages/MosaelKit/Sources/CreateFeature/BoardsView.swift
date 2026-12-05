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
                    OfflineNotice(store.freshness)
                    if !store.loaded {
                        //: 和真实列表同一块分组面板、同一组边距:64 的缩略图、名字 + 一行说明、右箭头。
                        MeGroupedPanel {
                            ForEach(0..<5, id: \.self) { index in
                                SkeletonRow(mark: .rounded(64, cornerRadius: 12), titleWidth: [120, 96, 144, 108, 132][index],
                                            subtitleWidth: 168, lineSpacing: Spacing.inline + 1, trailing: .chevron)
                                    .padding(.horizontal, Spacing.section)
                                    .padding(.vertical, Spacing.block + 2)
                                if index < 4 { Divider().padding(.leading, 84) }
                            }
                        }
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
                .animation(SkeletonMotion.reveal, value: store.loaded)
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
            .onChange(of: session.network.reconnects) { _, _ in Task { await load() } }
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
        guard let connection = session.connection, !session.workspaces.isEmpty else { return }
        await store.load(connection: connection, workspaces: session.workspaces)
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
                //: 工具栏本身已经是一层玻璃;这里不再套胶囊 / 底色,否则会出现第二圈边线。
                Text("只读", bundle: .module)
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.secondary)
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

    @State private var scale: CGFloat = 1
    @State private var offset: CGSize = .zero
    /// 这一次拖动的起点:当时的偏移,和当时手势已经走过的位移。双指缩放中途松开一根手指接着拖时,
    /// 从**那一刻**重新起算 —— 否则手势从按下累计的位移一下子加上去,画布会跳。
    @State private var dragBase: (offset: CGSize, translation: CGSize)?
    /// 这一次缩放的起点:当时的比例与偏移,和双指中点下面那个画布坐标。
    @State private var zoomBase: (scale: CGFloat, offset: CGSize, anchor: CGPoint)?
    @State private var fitted = false

    private let padding: CGFloat = 72

    private var bounds: (minX: Double, minY: Double, width: Double, height: Double) {
        guard !canvas.items.isEmpty else { return (0, 0, 400, 300) }
        let minX = canvas.items.map(\.x).min() ?? 0
        let minY = canvas.items.map(\.y).min() ?? 0
        let maxX = canvas.items.map { $0.x + size($0).width }.max() ?? 400
        let maxY = canvas.items.map { $0.y + size($0).height }.max() ?? 300
        return (minX, minY, max(1, maxX - minX), max(1, maxY - minY))
    }

    private var contentWidth: CGFloat { bounds.width + padding * 2 }
    private var contentHeight: CGFloat { bounds.height + padding * 2 }

    var body: some View {
        GeometryReader { proxy in
            ZStack {
                BoardBackdrop(scale: scale, offset: offset)
                ZStack(alignment: .topLeading) {
                    BoardEdges(canvas: canvas, bounds: bounds, padding: padding)
                        .frame(width: contentWidth, height: contentHeight)
                    ForEach(canvas.items) { item in
                        BoardItemView(item: item)
                            .frame(width: size(item).width, height: size(item).height)
                            .position(
                                x: item.x - bounds.minX + padding + size(item).width / 2,
                                y: item.y - bounds.minY + padding + size(item).height / 2
                            )
                    }
                    ForEach(canvas.markers ?? []) { marker in
                        BoardMarkerPin(marker: marker)
                            .position(
                                x: marker.x - bounds.minX + padding,
                                y: marker.y - bounds.minY + padding
                            )
                    }
                }
                .frame(width: contentWidth, height: contentHeight, alignment: .topLeading)
                .scaleEffect(scale, anchor: .topLeading)
                .offset(offset)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .clipped()
            .contentShape(Rectangle())
            .gesture(panGesture)
            .simultaneousGesture(zoomGesture)
            .onTapGesture(count: 2) { fit(proxy.size, animated: true) }
            .onAppear { if !fitted { fit(proxy.size, animated: false) } }
            .onChange(of: proxy.size) { _, size in
                //: 转屏 / 分屏变了只重新适配一次,不把用户刚缩放的视口抢回去。
                if !fitted { fit(size, animated: false) }
            }
            .overlay(alignment: .bottomTrailing) {
                Button {
                    fit(proxy.size, animated: true)
                } label: {
                    Label(String(localized: "适应画布", bundle: .module), systemImage: "arrow.up.left.and.arrow.down.right")
                        .font(.footnote.weight(.medium))
                        .padding(.horizontal, Spacing.section)
                        .frame(height: 36)
                }
                .buttonStyle(.glass)
                .padding(Spacing.section)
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

    private var panGesture: some Gesture {
        DragGesture(minimumDistance: 2)
            .onChanged { value in
                //: 双指缩放时偏移归缩放管(要钉住双指中点);拖动的那一路同时也在报位移,这里让开。
                guard zoomBase == nil else {
                    dragBase = nil
                    return
                }
                let base = dragBase ?? (offset, value.translation)
                dragBase = base
                offset = CGSize(
                    width: base.offset.width + value.translation.width - base.translation.width,
                    height: base.offset.height + value.translation.height - base.translation.height
                )
            }
            .onEnded { _ in dragBase = nil }
    }

    /// 以**双指按下时的中点**为中心缩放:那一点下面的画布内容在整个手势里钉在手指下面。
    ///
    /// 画布按左上角缩放(`scaleEffect(anchor: .topLeading)` + `offset`),只改比例的话,内容是朝左上角收拢 / 散开的 ——
    /// 手指捏的地方会滑走。这里先记下中点对应的画布坐标 `anchor = (中点 − 偏移) / 比例`,每一帧再反解出偏移
    /// `偏移 = 中点 − anchor × 新比例`。
    private var zoomGesture: some Gesture {
        MagnifyGesture()
            .onChanged { value in
                let point = value.startLocation
                let base = zoomBase ?? (
                    scale, offset,
                    CGPoint(x: (point.x - offset.width) / scale, y: (point.y - offset.height) / scale)
                )
                zoomBase = base
                let next = min(2.5, max(0.04, base.scale * value.magnification))
                scale = next
                offset = CGSize(width: point.x - base.anchor.x * next, height: point.y - base.anchor.y * next)
            }
            .onEnded { _ in zoomBase = nil }
    }

    /// 当前画布的外接框 + 留白。默认按**整张**画布适配一屏,而不是只按宽度 —— 竖屏上一张很高的画板
    /// 只缩宽度会把底部裁掉,看起来像「只画了一半」。
    private func fit(_ size: CGSize, animated: Bool) {
        guard size.width > 1, size.height > 1 else { return }
        let next = min(
            1,
            max(0.04, min(
                (size.width - Spacing.section * 2) / contentWidth,
                (size.height - Spacing.section * 2) / contentHeight
            ))
        )
        let x = max(Spacing.section, (size.width - contentWidth * next) / 2)
        let y = max(Spacing.section, (size.height - contentHeight * next) / 2)
        let change = {
            scale = next
            offset = CGSize(width: x, height: y)
            fitted = true
        }
        if animated {
            withAnimation(.snappy(duration: 0.28)) { change() }
        } else {
            change()
        }
    }

    private func size(_ item: BoardCanvasItem) -> CGSize {
        switch item.kind {
        case "image": return CGSize(width: item.width ?? 260, height: item.height ?? 180)
        case "video": return CGSize(width: item.width ?? 320, height: item.height ?? 200)
        case "note": return CGSize(width: item.width ?? 220, height: item.height ?? 140)
        case "audio": return CGSize(width: item.width ?? 280, height: item.height ?? 72)
        case "sequence": return CGSize(width: item.width ?? 560, height: item.height ?? 400)
        case "scene": return CGSize(width: item.width ?? 320, height: item.height ?? 220)
        case "document": return CGSize(width: item.width ?? 320, height: item.height ?? 300)
        default: return CGSize(width: item.width ?? 240, height: item.height ?? 150)
        }
    }
}

/// 无限画布的底:一层页面底色 + 随视口平移 / 缩放的浅点阵。它只表达「这块可以拖」,不画边框。
private struct BoardBackdrop: View {
    let scale: CGFloat
    let offset: CGSize

    var body: some View {
        Canvas { context, size in
            context.fill(Path(CGRect(origin: .zero, size: size)), with: .color(Color.mosaelPageBackground))
            let step = max(18, 28 * scale)
            let startX = offset.width.truncatingRemainder(dividingBy: step)
            let startY = offset.height.truncatingRemainder(dividingBy: step)
            let color = Color.secondary.opacity(0.13)
            var path = Path()
            var x = startX - step
            while x < size.width + step {
                var y = startY - step
                while y < size.height + step {
                    path.addEllipse(in: CGRect(x: x, y: y, width: 1.4, height: 1.4))
                    y += step
                }
                x += step
            }
            context.fill(path, with: .color(color))
        }
    }
}

private struct BoardEdges: View {
    let canvas: BoardCanvas
    let bounds: (minX: Double, minY: Double, width: Double, height: Double)
    let padding: CGFloat

    var body: some View {
        Canvas { context, _ in
            let items = Dictionary(uniqueKeysWithValues: canvas.items.map { ($0.id, $0) })
            for edge in canvas.edges {
                guard let source = items[edge.source], let target = items[edge.target] else { continue }
                let start = CGPoint(
                    x: source.x - bounds.minX + padding + (source.width ?? 240),
                    y: source.y - bounds.minY + padding + (source.height ?? 160) / 2
                )
                let end = CGPoint(
                    x: target.x - bounds.minX + padding,
                    y: target.y - bounds.minY + padding + (target.height ?? 160) / 2
                )
                if abs(end.x - start.x) < 12 {
                    var path = Path()
                    path.move(to: start)
                    path.addLine(to: CGPoint(x: start.x + 28, y: (start.y + end.y) / 2))
                    path.addLine(to: CGPoint(x: end.x - 28, y: (start.y + end.y) / 2))
                    path.addLine(to: end)
                    context.stroke(path, with: .color(.secondary.opacity(0.35)), lineWidth: 1.5)
                } else {
                    let bend = max(36, abs(end.x - start.x) * 0.45)
                    var path = Path()
                    path.move(to: start)
                    path.addCurve(
                        to: end,
                        control1: CGPoint(x: start.x + bend, y: start.y),
                        control2: CGPoint(x: end.x - bend, y: end.y)
                    )
                    context.stroke(path, with: .color(.secondary.opacity(0.35)), lineWidth: 1.5)
                }
            }
        }
    }
}

private struct BoardMarkerPin: View {
    let marker: BoardMarker

    var body: some View {
        VStack(spacing: Spacing.inline / 2) {
            Image(systemName: "bookmark.fill")
                .font(.caption)
                .foregroundStyle(Color.mosaelAccent)
            Text(marker.name)
                .font(.caption2.weight(.medium))
                .lineLimit(1)
                .padding(.horizontal, Spacing.block)
                .padding(.vertical, 2)
                .background(.regularMaterial, in: .capsule)
        }
        .frame(maxWidth: 180)
    }
}

private struct BoardItemView: View {
    let item: BoardCanvasItem

    var body: some View {
        Group {
            if let asset = item.assetID, item.kind == "image" || item.kind == "video" {
                media(asset)
            } else if item.kind == "note" {
                note
            } else if item.kind == "text" {
                textCard
            } else {
                generic
            }
        }
        .clipShape(.rect(cornerRadius: 12))
        .contentShape(.rect(cornerRadius: 12))
    }

    private func media(_ asset: String) -> some View {
        AssetImage(asset, variant: .preview, contentMode: .fill)
            .overlay(alignment: .bottomLeading) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(item.title ?? item.kind).font(.caption.weight(.semibold)).lineLimit(1)
                    if let text = item.text, !text.isEmpty {
                        Text(text).font(.caption2).lineLimit(1).foregroundStyle(.white.opacity(0.78))
                    }
                }
                .foregroundStyle(.white)
                .padding(Spacing.block)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(LinearGradient(colors: [.black.opacity(0), .black.opacity(0.58)], startPoint: .top, endPoint: .bottom))
            }
            .overlay(alignment: .topTrailing) {
                if item.kind == "video" {
                    Image(systemName: "play.fill")
                        .font(.caption2)
                        .foregroundStyle(.white)
                        .padding(6)
                        .background(.black.opacity(0.38), in: .circle)
                        .padding(Spacing.block)
                }
            }
            .previewOnTap(item.kind == "image" ? .asset(asset) : nil)
    }

    private var note: some View {
        RoundedRectangle(cornerRadius: 12, style: .continuous)
            .fill(Color.mosaelPanelBackground)
            .overlay(alignment: .topLeading) {
                ScrollView {
                    VStack(alignment: .leading, spacing: Spacing.inline) {
                        if let title = item.title, !title.isEmpty {
                            Text(title).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                        }
                        Text(item.text ?? "")
                            .font(.callout)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .padding(Spacing.section)
                }
                .scrollDisabled(true)
            }
    }

    private var textCard: some View {
        RoundedRectangle(cornerRadius: 12, style: .continuous)
            .fill(Color.mosaelPageBackground)
            .overlay(alignment: .topLeading) {
                Text(item.text ?? item.title ?? "")
                    .font(.body.weight(.medium))
                    .lineLimit(8)
                    .padding(Spacing.section)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            }
    }

    private var generic: some View {
        RoundedRectangle(cornerRadius: 12, style: .continuous)
            .fill(Color.mosaelPanelBackground)
            .overlay {
                VStack(spacing: Spacing.block) {
                    Image(systemName: symbol).font(.title3).foregroundStyle(.secondary)
                    Text(item.title ?? item.kind).font(.caption.weight(.medium)).lineLimit(2)
                    if let text = item.text, !text.isEmpty {
                        Text(text).font(.caption2).foregroundStyle(.secondary).lineLimit(4)
                    }
                }
                .padding(Spacing.section)
            }
    }

    private var symbol: String {
        switch item.kind {
        case "audio": "waveform"
        case "video": "film"
        case "sequence": "film.stack"
        case "scene": "cube"
        case "document": "doc.text"
        case "frame": "rectangle.dashed"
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
