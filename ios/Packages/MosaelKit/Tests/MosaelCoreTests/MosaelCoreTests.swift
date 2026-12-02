import Foundation
import Testing
@testable import MosaelCore

@Suite("后端时间:没带时区的是 UTC(和网页端 parseServerTime 同一条)")
struct ServerTimeTests {
    @Test func naiveIsUTC() throws {
        let naive = try #require(ServerTime.parse("2026-10-08T03:00:00"))
        let zoned = try #require(ServerTime.parse("2026-10-08T03:00:00Z"))
        #expect(naive == zoned)
    }

    @Test func fractionalAndOffsets() throws {
        let fractional = try #require(ServerTime.parse("2026-10-08T03:00:00.250000"))
        #expect(fractional.timeIntervalSince(try #require(ServerTime.parse("2026-10-08T03:00:00Z"))) == 0.25)
        let shanghai = try #require(ServerTime.parse("2026-10-08T11:00:00+08:00"))
        #expect(shanghai == ServerTime.parse("2026-10-08T03:00:00Z"))
        #expect(ServerTime.parse("昨天") == nil)
    }
}

@Suite("服务器地址:补协议、去掉多写的 /api")
struct ServerAddressTests {
    @Test func localGetsHTTP() {
        #expect(ServerAddress("127.0.0.1:8800")?.url.absoluteString == "http://127.0.0.1:8800")
        #expect(ServerAddress("192.168.5.8:8800/")?.url.absoluteString == "http://192.168.5.8:8800")
        #expect(ServerAddress("mosael.local:8800")?.url.absoluteString == "http://mosael.local:8800")
    }

    @Test func remoteGetsHTTPSAndDropsAPI() {
        #expect(ServerAddress("team.example.com/api")?.url.absoluteString == "https://team.example.com")
        #expect(ServerAddress("http://team.example.com")?.url.absoluteString == "http://team.example.com")
        #expect(ServerAddress("team.example.com")?.display == "team.example.com")
    }

    @Test func rejectsGarbage() {
        #expect(ServerAddress("   ") == nil)
        #expect(ServerAddress("ftp://x.com") == nil)
    }
}

@Suite("刚结束的任务:和网页端任务中心同一条判法")
struct JobTransitionsTests {
    private func job(_ id: String, _ status: JobSnapshot.Status, kind: String = "generation") -> JobSnapshot {
        JobSnapshot(id: id, kind: kind, status: status, progress: 0, message: nil, updatedAt: .now)
    }

    @Test func firstListIsOnlyABaseline() {
        var transitions = JobTransitions()
        #expect(transitions.settled(in: [job("old", .succeeded), job("live", .running)]) { _ in .always }.isEmpty)
    }

    @Test func announcesOnceWhenARunningJobFinishes() {
        var transitions = JobTransitions()
        _ = transitions.settled(in: [job("a", .running)]) { _ in .always }
        #expect(transitions.settled(in: [job("a", .succeeded)]) { _ in .always }.map(\.id) == ["a"])
        #expect(transitions.settled(in: [job("a", .running)]) { _ in .always }.isEmpty)
        #expect(transitions.settled(in: [job("a", .succeeded)]) { _ in .always }.isEmpty, "一个任务最多说一次")
    }

    @Test func fastJobsBetweenPollsStillCount() {
        var transitions = JobTransitions()
        _ = transitions.settled(in: [job("a", .running)]) { _ in .always }
        #expect(transitions.settled(in: [job("a", .running), job("fast", .failed)]) { _ in .always }.map(\.id) == ["fast"])
    }

    @Test func cancelledAndCatalogRulesAreQuiet() {
        var transitions = JobTransitions()
        _ = transitions.settled(in: [job("c", .running), job("p", .running, kind: "proxy"), job("q", .running, kind: "proxy")]) { _ in .always }
        let said = transitions.settled(in: [job("c", .cancelled), job("p", .succeeded, kind: "proxy"), job("q", .failed, kind: "proxy")]) {
            $0 == "proxy" ? .failures : .always
        }
        #expect(said.map(\.id) == ["q"], "被停下的不说;只报失败的种类成功了不说")
    }
}

@Suite("对话附件:和网页端 userMessage.tsx 同一个标记")
struct ChatAttachmentTests {
    @Test func tokenRoundTrips() {
        let photo = ChatAttachment(assetID: "a1", name: "瀑布 01.jpg", kind: "image")
        let clip = ChatAttachment(assetID: "b2", name: "开场.mov", kind: "video")
        let content = "用这张当开场" + photo.token + clip.token
        #expect(content == "用这张当开场\n[附件 asset_id=a1 名称=瀑布 01.jpg 类型=image]\n[附件 asset_id=b2 名称=开场.mov 类型=video]")
        let parts = ChatAttachment.split(content)
        #expect(parts.text == "用这张当开场")
        #expect(parts.attachments == [photo, clip])
    }

    @Test func plainTextHasNoAttachments() {
        let parts = ChatAttachment.split("没有附件的一句")
        #expect(parts.text == "没有附件的一句" && parts.attachments.isEmpty)
    }
}
