import MosaelPush
import Testing
@testable import MosaelCore

@MainActor
struct NotificationRouterTests {
    @Test func 点开对话__去对话分区__只在那个工作区里给出会话_到了就清掉() {
        let router = NotificationRouter()
        router.open(.conversation(workspace: "w-1", id: "s-1"))
        #expect(router.destination == .chat)
        #expect(router.conversation(in: "w-2") == nil, "还在别的工作区:等外壳切过去")
        #expect(router.conversation(in: "w-1") == "s-1")
        #expect(router.workJob(in: "w-1") == nil)
        router.finish()
        #expect(router.pending == nil && router.destination == nil)
    }

    @Test func 连点两条__去后点的那条() {
        let router = NotificationRouter()
        router.open(.conversation(workspace: "w-1", id: "s-1"))
        router.open(.work(workspace: "w-1", job: "j-1"))
        #expect(router.destination == .create)
        #expect(router.workJob(in: "w-1") == "j-1")
        #expect(router.conversation(in: "w-1") == nil)
    }

    @Test func 通知上按了批准__记下等连上电脑再交__交完清掉() {
        let router = NotificationRouter()
        let card = NotificationDecision(workspace: "w-1", card: "c-1")
        router.decide(card, .approve)
        #expect(router.decision == .init(card: card, verdict: .approve))
        router.finishDecision()
        #expect(router.decision == nil, "结果已经告诉人,不再重放")
    }
}
