import Testing
@testable import MosaelCore

/// 一轮时间线怎么分块、块叫什么。块的 id 是界面上展开状态的键:同一轮里不能重名,
/// 流着的和落库后的也必须是同一个名字(否则点开的过程会自己收起、或者几段一起开)。
@Suite("时间线分块与块的 id")
struct TimelineBlocksTests {
    private func tool(_ id: String) -> TimelineItem {
        .step(TurnStep(id: id, kind: .tool, title: "工具", detail: "", running: false, failed: false, duration: 1))
    }

    @Test func toolGroupsAreKeyedByTheirFirstCallAndNeverCollide() {
        //: 旁白 → 10 个工具(切成 8 + 2)→ 旁白 → 3 个工具。此前三段工具都叫 `…-tools-0`。
        let items: [TimelineItem] = [.text("先看看素材")]
            + (0..<10).map { tool("call_\($0)") }
            + [.text("接着排粗剪")]
            + (10..<13).map { tool("call_\($0)") }
        let blocks = TimelineItem.blocks(items)

        #expect(blocks.map(\.id) == ["text-0", "tools-call_0", "tools-call_8", "text-11", "tools-call_10"])
        #expect(Set(blocks.map(\.id)).count == blocks.count)
        #expect(blocks[1].steps.count == 8)
        #expect(blocks[2].steps.count == 2)
    }

    @Test func idsStayTheSameAsTheTurnGrows() {
        //: 流到一半与整轮结束,已经出现的块 id 不变 —— 落库换行时点开的过程还开着。
        let partial = TimelineItem.blocks([.text("先看看"), tool("call_a"), tool("call_b")])
        let complete = TimelineItem.blocks([.text("先看看"), tool("call_a"), tool("call_b"), tool("call_c"), .text("好了")])
        #expect(partial.map(\.id) == Array(complete.map(\.id).prefix(partial.count)))
    }

    @Test func skippedCellsKeepTheIndexCount() {
        //: 认不出的一格不画,但占下标:两边按同一套下标数,文字块的 id 才对得上。
        let blocks = TimelineItem.blocks([.skipped, .text("你好"), .text("")])
        #expect(blocks.map(\.id) == ["text-1"])
    }
}
