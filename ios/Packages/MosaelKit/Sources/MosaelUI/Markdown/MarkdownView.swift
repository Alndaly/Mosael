import SwiftUI

/// 把一段 Markdown 画出来(解析见 `MarkdownBlocks`)。对话气泡里助手的回复用它;别处要显示模型写的正文也用它。
///
/// 一层只表达一件事:代码块是唯一自带底色的块(它要和正文分开、要能横着滚);表格只有格线;引用只有一条左边条。
/// 间距只用 `Spacing` 那三档:块与块之间 `block`,列表项之间 `inline`。
public struct MarkdownView: View {
    private let blocks: [MarkdownBlock]

    public init(_ text: String) {
        blocks = MarkdownBlocks.cached(text)
    }

    init(blocks: [MarkdownBlock]) {
        self.blocks = blocks
    }

    public var body: some View {
        BlockStack(blocks: blocks)
    }
}

private struct BlockStack: View {
    let blocks: [MarkdownBlock]
    var spacing: CGFloat = Spacing.block

    var body: some View {
        VStack(alignment: .leading, spacing: spacing) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                BlockView(block: block)
            }
        }
    }
}

private struct BlockView: View {
    let block: MarkdownBlock

    var body: some View {
        switch block {
        case .paragraph(let text):
            Text(text.markdownDecorated).fixedSize(horizontal: false, vertical: true)
        case .heading(let level, let text):
            Text(text.markdownDecorated)
                .font(Self.font(ofHeading: level))
                .fontWeight(.semibold)
                .fixedSize(horizontal: false, vertical: true)
        case .list(let list):
            ListView(list: list)
        case .quote(let blocks):
            HStack(alignment: .top, spacing: Spacing.block) {
                Capsule().fill(.secondary).frame(width: 3)
                BlockStack(blocks: blocks).foregroundStyle(.secondary)
            }
            .fixedSize(horizontal: false, vertical: true)
        case .code(let language, let text):
            CodeCard(language: language, code: text)
        case .table(let table):
            TableView(table: table)
        case .image(let image):
            ImageBlock(image: image)
        case .rule:
            Divider()
        }
    }

    static func font(ofHeading level: Int) -> Font {
        switch level {
        case 1: .title3
        case 2: .headline
        default: .subheadline
        }
    }
}

private struct ListView: View {
    let list: MarkdownList

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.inline) {
            ForEach(Array(list.items.enumerated()), id: \.offset) { index, item in
                HStack(alignment: .firstTextBaseline, spacing: Spacing.block) {
                    marker(index: index, item: item)
                    BlockStack(blocks: item.blocks, spacing: Spacing.inline)
                }
            }
        }
    }

    @ViewBuilder
    private func marker(index: Int, item: MarkdownList.Item) -> some View {
        if let checked = item.checked {
            Image(systemName: checked ? "checkmark.square.fill" : "square")
                .foregroundStyle(checked ? AnyShapeStyle(Color.mosaelAccent) : AnyShapeStyle(.secondary))
                .accessibilityLabel(checked ? String(localized: "已完成", bundle: .module) : String(localized: "未完成", bundle: .module))
        } else if list.ordered {
            Text(verbatim: "\(list.start + index).").monospacedDigit().foregroundStyle(.secondary)
        } else {
            Text(verbatim: "•").foregroundStyle(.secondary)
        }
    }
}

/// 代码卡:一行头部(语言 + 复制)+ 横着滚的等宽正文。长行不折,免得命令和路径被拆开。
private struct CodeCard: View {
    let language: String
    let code: String
    @Environment(\.colorScheme) private var colorScheme
    @State private var copied = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: Spacing.inline) {
                Text(verbatim: language.lowercased()).font(.caption.monospaced()).foregroundStyle(.secondary)
                Spacer(minLength: 0)
                Button(action: copy) {
                    Label(copied ? String(localized: "已复制", bundle: .module) : String(localized: "复制", bundle: .module),
                          systemImage: copied ? "checkmark" : "doc.on.doc")
                        .labelStyle(.iconOnly)
                        .font(.caption)
                }
                .buttonStyle(.borderless)
                .foregroundStyle(.secondary)
            }
            .padding(.horizontal, Spacing.section)
            .padding(.vertical, Spacing.inline)
            Divider()
            ScrollView(.horizontal) {
                Text(verbatim: code)
                    .font(.footnote.monospaced())
                    .fixedSize(horizontal: true, vertical: true)
                    .padding(Spacing.section)
            }
            .scrollIndicators(.hidden)
        }
        //: 底色比所在气泡(`.quaternary`)再深 / 再浅一档,深浅色下都和正文分得开。
        .background(colorScheme == .dark ? Color.black.opacity(0.35) : Color.white.opacity(0.7), in: .rect(cornerRadius: 10))
    }

    private func copy() {
        #if canImport(UIKit)
        UIPasteboard.general.string = code
        #endif
        copied = true
        Task {
            try? await Task.sleep(for: .seconds(1.5))
            copied = false
        }
    }
}

/// 表格:只有格线,不另加底色;列多了横着滚,不把字挤成一列竖排。
private struct TableView: View {
    let table: MarkdownTable

    var body: some View {
        ScrollView(.horizontal) {
            Grid(alignment: .leading, horizontalSpacing: Spacing.section, verticalSpacing: Spacing.block) {
                GridRow {
                    ForEach(Array(table.header.enumerated()), id: \.offset) { column, cell in
                        Text(cell.markdownDecorated).fontWeight(.semibold).gridColumnAlignment(alignment(column))
                    }
                }
                ForEach(Array(table.rows.enumerated()), id: \.offset) { _, row in
                    Divider().gridCellUnsizedAxes(.horizontal)
                    GridRow {
                        ForEach(Array(row.enumerated()), id: \.offset) { _, cell in
                            Text(cell.markdownDecorated)
                        }
                    }
                }
            }
            .font(.subheadline)
            .padding(.vertical, Spacing.inline)
        }
        .scrollIndicators(.hidden)
    }

    private func alignment(_ column: Int) -> HorizontalAlignment {
        switch table.alignments.indices.contains(column) ? table.alignments[column] : .leading {
        case .leading: .leading
        case .center: .center
        case .trailing: .trailing
        }
    }
}

private struct ImageBlock: View {
    let image: MarkdownImage

    var body: some View {
        Group {
            switch image.source {
            case .asset(let id):
                AssetImage(id, variant: .preview, contentMode: .fit, placeholderAspectRatio: 4.0 / 3.0)
                    .frame(maxWidth: .infinity, maxHeight: 280)
            case .remote(let url):
                AsyncImage(url: url) { phase in
                    switch phase {
                    case .success(let picture): picture.resizable().scaledToFit()
                    case .failure: Image(systemName: "photo.badge.exclamationmark").foregroundStyle(.secondary)
                    default: Rectangle().fill(.quaternary).frame(height: 160)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: 280)
            }
        }
        .clipShape(.rect(cornerRadius: 10))
        .previewOnTap(preview)
        .accessibilityLabel(image.alt)
    }

    private var preview: PreviewImage {
        switch image.source {
        case .asset(let id): .asset(id)
        case .remote(let url): .url(url)
        }
    }
}

private extension AttributedString {
    /// 行内代码加一层浅底(和桌面端的 `code` 一样):中文没有等宽字形,只换字体看不出哪几个字是代码。
    var markdownDecorated: AttributedString {
        var text = self
        for run in text.runs where run.inlinePresentationIntent?.contains(.code) == true {
            text[run.range].backgroundColor = Color.secondary.opacity(0.2)
        }
        return text
    }
}
