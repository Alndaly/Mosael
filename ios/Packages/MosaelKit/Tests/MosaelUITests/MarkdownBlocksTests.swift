import Foundation
import Testing
@testable import MosaelUI

@Suite("回复里的 Markdown:和桌面端同一套 GFM,折成界面要画的块")
struct MarkdownBlocksTests {
    private func plain(_ text: AttributedString) -> String { String(text.characters) }

    @Test func headingsParagraphsAndRules() {
        let blocks = MarkdownBlocks.parse("# 标题\n\n第一段\n接着写\n\n---\n\n### 小标题")
        #expect(blocks.count == 4)
        guard case .heading(1, let title) = blocks[0], case .paragraph(let body) = blocks[1],
              case .rule = blocks[2], case .heading(3, _) = blocks[3] else {
            Issue.record("块的种类不对:\(blocks)")
            return
        }
        #expect(plain(title) == "标题")
        //: 软换行折成空格,和网页端一致
        #expect(plain(body) == "第一段 接着写")
    }

    @Test func inlineStylesBecomeAttributes() throws {
        let blocks = MarkdownBlocks.parse("**粗** *斜* ~~删~~ `code` [链接](https://mosael.com)")
        guard case .paragraph(let text) = try #require(blocks.first) else { Issue.record("不是段落"); return }
        let runs = Array(text.runs)
        func intent(of word: String) -> InlinePresentationIntent? {
            runs.first { String(text[$0.range].characters) == word }?.inlinePresentationIntent
        }
        #expect(intent(of: "粗") == .stronglyEmphasized)
        #expect(intent(of: "斜") == .emphasized)
        #expect(intent(of: "删") == .strikethrough)
        #expect(intent(of: "code") == .code)
        #expect(runs.first { String(text[$0.range].characters) == "链接" }?.link == URL(string: "https://mosael.com"))
    }

    @Test func listsKeepOrderNestingAndTaskState() throws {
        let blocks = MarkdownBlocks.parse("3. 三\n4. 四\n   - 子项\n\n- [x] 做完\n- [ ] 没做")
        guard case .list(let ordered) = blocks[0], case .list(let tasks) = blocks[1] else {
            Issue.record("不是两个列表:\(blocks)")
            return
        }
        #expect(ordered.ordered && ordered.start == 3 && ordered.items.count == 2)
        guard case .list(let nested) = try #require(ordered.items[1].blocks.last) else { Issue.record("没有嵌套列表"); return }
        #expect(!nested.ordered && nested.items.count == 1)
        #expect(tasks.items.map(\.checked) == [true, false])
    }

    @Test func codeBlocksKeepLanguageAndRawText() {
        let blocks = MarkdownBlocks.parse("```swift\nlet a = \"**不是粗体**\"\n```")
        #expect(blocks == [.code(language: "swift", text: "let a = \"**不是粗体**\"")])
    }

    @Test func anUnclosedFenceWhileStreamingIsStillCode() {
        //: 逐字流出时围栏还没收口:先当代码块显示,不把后面的字当正文的 Markdown 解析。
        let blocks = MarkdownBlocks.parse("看这段:\n\n```python\nprint('hi')\nfor i in")
        guard case .code(let language, let text) = blocks.last else { Issue.record("最后不是代码块:\(blocks)"); return }
        #expect(language == "python")
        #expect(text.hasSuffix("for i in"))
    }

    @Test func tablesKeepHeaderRowsAndAlignment() throws {
        let blocks = MarkdownBlocks.parse("| 名字 | 张数 |\n| :-- | --: |\n| Krea2 | 4 |\n| Qwen | **1** |")
        guard case .table(let table) = try #require(blocks.first) else { Issue.record("不是表格"); return }
        #expect(table.header.map(plain) == ["名字", "张数"])
        #expect(table.rows.map { $0.map(plain) } == [["Krea2", "4"], ["Qwen", "1"]])
        #expect(table.alignments == [.leading, .trailing])
    }

    @Test func assetReferencesBecomeImagesOthersStayText() {
        let blocks = MarkdownBlocks.parse("成片:\n\n![封面](mosael-asset:abc_123)\n\n![网图](https://example.com/a.png) 和 ![坏](javascript:alert(1))")
        #expect(blocks.contains(.image(MarkdownImage(source: .asset("abc_123"), alt: "封面"))))
        #expect(blocks.contains(.image(MarkdownImage(source: .remote(URL(string: "https://example.com/a.png")!), alt: "网图"))))
        //: 不认的地址不画成图片,只留说明文字
        #expect(!blocks.contains { if case .image(let image) = $0 { image.alt == "坏" } else { false } })
    }

    @Test func quotesNestBlocks() throws {
        let blocks = MarkdownBlocks.parse("> 引用第一段\n>\n> - 里面的列表")
        guard case .quote(let inner) = try #require(blocks.first) else { Issue.record("不是引用"); return }
        #expect(inner.count == 2)
    }

    @Test func cachedReturnsTheSameBlocks() {
        let text = "**同一段**"
        #expect(MarkdownBlocks.cached(text) == MarkdownBlocks.parse(text))
        #expect(MarkdownBlocks.cached(text) == MarkdownBlocks.cached(text))
    }
}
