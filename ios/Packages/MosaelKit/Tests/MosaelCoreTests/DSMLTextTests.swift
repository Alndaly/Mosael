import Testing
@testable import MosaelCore

@Suite("旧消息里的 DSML 工具标记在展示前扣掉")
struct DSMLTextTests {
    @Test func stripsInvokeBlockAndWrapper() {
        let raw = """
        两张新素材需要先确认能不能用：

        <｜｜​DSML｜｜ calls>
        <｜｜​DSML｜｜ invoke name="analyze_asset">
        <｜｜​DSML｜｜ parameter name="asset_id" string="true">a1</｜｜​DSML｜｜ parameter>
        </｜｜​DSML｜｜ invoke>
        </｜｜​DSML｜｜ calls>
        """
        let clean = DSMLText.strip(raw)
        #expect(clean == "两张新素材需要先确认能不能用：")
    }

    @Test func stripsStandaloneInvokeAndToolCallsWrapper() {
        let raw = """
        前文
        <｜｜​DSML｜｜ tool_calls>
        <｜｜​DSML｜｜ invoke name="read">
        <｜｜​DSML｜｜ parameter name="path">/tmp/a.md</｜｜​DSML｜｜ parameter>
        </｜｜​DSML｜｜ invoke>
        </｜｜​DSML｜｜ tool_calls>
        后文
        """
        let clean = DSMLText.strip(raw)
        #expect(clean == "前文\n\n后文", "实际: \(clean.debugDescription)")
    }
}
