import Foundation
import Markdown

/// 一段 Markdown 解析成的块(和桌面端 Streamdown 同一套 GFM:标题、列表、任务列表、引用、代码、表格、图片、分隔线)。
///
/// 解析交给 Apple 的 swift-markdown(cmark-gfm),这里只把它的语法树折成**界面要画的东西**:块是可比较的值,
/// 行内样式(粗体、斜体、删除线、行内代码、链接)折进 `AttributedString`。这样解析能单独测,`MarkdownView` 只管画。
///
/// 逐字流出的回复每来一帧就重新解析一遍:没写完的代码围栏 cmark 会当成一直延续到末尾的代码块,表格写到一半就先是段落,
/// 都不会把界面弄坏 —— 和桌面端「流式也能看」是同一个要求。
public indirect enum MarkdownBlock: Equatable, Sendable {
    case paragraph(AttributedString)
    case heading(level: Int, text: AttributedString)
    case list(MarkdownList)
    case quote([MarkdownBlock])
    case code(language: String, text: String)
    case table(MarkdownTable)
    case image(MarkdownImage)
    case rule
}

public struct MarkdownList: Equatable, Sendable {
    public var ordered: Bool
    public var start: Int
    public var items: [Item]

    public struct Item: Equatable, Sendable {
        /// 任务列表的勾选状态;普通列表项是 nil。
        public var checked: Bool?
        public var blocks: [MarkdownBlock]
    }
}

public struct MarkdownTable: Equatable, Sendable {
    public enum Alignment: Equatable, Sendable { case leading, center, trailing }

    public var alignments: [Alignment]
    public var header: [AttributedString]
    public var rows: [[AttributedString]]
}

public struct MarkdownImage: Equatable, Sendable {
    public enum Source: Equatable, Sendable {
        /// `![说明](mosael-asset:<id>)`:引用 Mosael 素材(和桌面端 `assetRefs.ts` 同一个写法),带登录态去取。
        case asset(String)
        case remote(URL)
    }

    public var source: Source
    public var alt: String
}

public enum MarkdownBlocks {
    /// 素材引用的前缀(和桌面端 `MARKDOWN_ASSET_REF` 同一个)。
    static let assetScheme = "mosael-asset:"

    private final class Box: @unchecked Sendable {
        let blocks: [MarkdownBlock]
        init(_ blocks: [MarkdownBlock]) { self.blocks = blocks }
    }

    nonisolated(unsafe) private static let cache: NSCache<NSString, Box> = {
        let cache = NSCache<NSString, Box>()
        cache.countLimit = 200
        return cache
    }()

    /// 解析并按原文缓存:对话列表每次重绘都会把可见的气泡再画一遍,同一段话不该反复解析。
    public static func cached(_ text: String) -> [MarkdownBlock] {
        if let hit = cache.object(forKey: text as NSString) { return hit.blocks }
        let blocks = parse(text)
        cache.setObject(Box(blocks), forKey: text as NSString)
        return blocks
    }

    public static func parse(_ text: String) -> [MarkdownBlock] {
        let document = Document(parsing: text, options: [.disableSmartOpts])
        return document.children.flatMap(blocks(of:))
    }

    private static func blocks(of markup: Markup) -> [MarkdownBlock] {
        switch markup {
        case let paragraph as Paragraph:
            return paragraphBlocks(paragraph)
        case let heading as Heading:
            return [.heading(level: heading.level, text: inline(heading.children))]
        case let list as UnorderedList:
            return [.list(MarkdownList(ordered: false, start: 1, items: list.listItems.map(item(of:))))]
        case let list as OrderedList:
            return [.list(MarkdownList(ordered: true, start: Int(list.startIndex), items: list.listItems.map(item(of:))))]
        case let quote as BlockQuote:
            return [.quote(quote.children.flatMap(blocks(of:)))]
        case let code as CodeBlock:
            return [.code(language: code.language ?? "", text: code.code.trimmingTrailingNewlines)]
        case let table as Markdown.Table:
            return [.table(tableBlock(table))]
        case is ThematicBreak:
            return [.rule]
        case let html as HTMLBlock:
            //: 内嵌 HTML 手机上不渲染;原样当一段字,不吞掉内容。
            let raw = html.rawHTML.trimmingTrailingNewlines
            return raw.isEmpty ? [] : [.paragraph(AttributedString(raw))]
        default:
            return markup.children.flatMap(blocks(of:))
        }
    }

    private static func item(of item: ListItem) -> MarkdownList.Item {
        let checked: Bool? = switch item.checkbox {
        case .checked: true
        case .unchecked: false
        case nil: nil
        }
        return MarkdownList.Item(checked: checked, blocks: item.children.flatMap(blocks(of:)))
    }

    /// 段落里单独成行的图片拆成图片块(模型引用素材几乎都是 `![…](mosael-asset:…)` 自成一段);图片前后的字照常是段落。
    private static func paragraphBlocks(_ paragraph: Paragraph) -> [MarkdownBlock] {
        var result: [MarkdownBlock] = []
        var pending: [Markup] = []
        func flush() {
            let text = inline(pending)
            if !String(text.characters).trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                result.append(.paragraph(text))
            }
            pending.removeAll()
        }
        for child in paragraph.children {
            if let image = child as? Markdown.Image, let block = imageBlock(image) {
                flush()
                result.append(.image(block))
            } else {
                pending.append(child)
            }
        }
        flush()
        return result
    }

    private static func imageBlock(_ image: Markdown.Image) -> MarkdownImage? {
        guard let source = image.source?.trimmingCharacters(in: .whitespaces), !source.isEmpty else { return nil }
        let alt = image.plainText
        if source.hasPrefix(assetScheme) {
            let id = String(source.dropFirst(assetScheme.count))
            return id.isEmpty ? nil : MarkdownImage(source: .asset(id), alt: alt)
        }
        guard let url = URL(string: source), url.scheme == "https" || url.scheme == "http" else { return nil }
        return MarkdownImage(source: .remote(url), alt: alt)
    }

    private static func tableBlock(_ table: Markdown.Table) -> MarkdownTable {
        let alignments: [MarkdownTable.Alignment] = table.columnAlignments.map {
            switch $0 {
            case .center: .center
            case .right: .trailing
            default: .leading
            }
        }
        let header: [AttributedString] = table.head.cells.map { inline($0.children) }
        let rows: [[AttributedString]] = table.body.rows.map { row in row.cells.map { inline($0.children) } }
        return MarkdownTable(alignments: alignments, header: header, rows: rows)
    }

    // MARK: 行内

    static func inline(_ children: some Sequence<Markup>) -> AttributedString {
        var result = AttributedString()
        for child in children { result += inline(child, intent: []) }
        return result
    }

    private static func inline(_ markup: Markup, intent: InlinePresentationIntent, link: URL? = nil) -> AttributedString {
        func styled(_ string: String) -> AttributedString {
            var text = AttributedString(string)
            if !intent.isEmpty { text.inlinePresentationIntent = intent }
            if let link { text.link = link }
            return text
        }
        func nested(_ extra: InlinePresentationIntent, link nestedLink: URL? = nil) -> AttributedString {
            var text = AttributedString()
            for child in markup.children { text += inline(child, intent: intent.union(extra), link: nestedLink ?? link) }
            return text
        }
        switch markup {
        case let text as Markdown.Text:
            return styled(text.string)
        case is SoftBreak:
            return styled(" ")
        case is LineBreak:
            return styled("\n")
        case let code as InlineCode:
            var text = AttributedString(code.code)
            text.inlinePresentationIntent = intent.union(.code)
            if let link { text.link = link }
            return text
        case is Emphasis:
            return nested(.emphasized)
        case is Strong:
            return nested(.stronglyEmphasized)
        case is Strikethrough:
            return nested(.strikethrough)
        case let anchor as Markdown.Link:
            return nested([], link: anchor.destination.flatMap(URL.init(string:)))
        case let image as Markdown.Image:
            //: 段落中间夹着的图片(和字同一行)手机上不内嵌,留下说明文字。
            return styled(image.plainText)
        case let html as InlineHTML:
            return styled(html.rawHTML)
        default:
            return nested([])
        }
    }
}

private extension String {
    var trimmingTrailingNewlines: String {
        var text = self
        while text.hasSuffix("\n") { text.removeLast() }
        return text
    }
}
