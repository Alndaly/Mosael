import Foundation
import Testing
@testable import MosaelCore

// ADR 0120 第二步:列表快照。存取、换构建即丢、按时间不倒退;各 Store「先摆快照、再刷新」与「连不上就标未连接」。

private struct Row: Codable, Equatable, Sendable {
    let id: String
    let title: String
}

@Suite("列表快照:按键存一份 JSON,换了构建就丢(ADR 0120 §5)")
struct SnapshotStoreTests {
    @Test func roundTripsValueAndSaveTime() async {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let store = SnapshotStore(directory: root, formatVersion: "1-1")
        let savedAt = Date(timeIntervalSince1970: 1_800_000_000)

        await store.save([Row(id: "a", title: "第一段")], for: .sessions, savedAt: savedAt)
        let snapshot = await store.load([Row].self, for: .sessions)

        #expect(snapshot?.value == [Row(id: "a", title: "第一段")])
        #expect(snapshot?.savedAt == savedAt)
    }

    @Test func anotherBuildDropsTheFile() async {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        await SnapshotStore(directory: root, formatVersion: "1-1").save([Row(id: "a", title: "旧")], for: .boards)

        let upgraded = SnapshotStore(directory: root, formatVersion: "1-2")
        #expect(await upgraded.load([Row].self, for: .boards) == nil)
        #expect(!FileManager.default.fileExists(atPath: root.appending(path: "boards.json").path))
    }

    @Test func aDifferentShapeIsTreatedAsNoSnapshot() async {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let store = SnapshotStore(directory: root, formatVersion: "1-1")
        await store.save(["只是字符串"], for: .assets)

        #expect(await store.load([Row].self, for: .assets) == nil)
        #expect(await store.load([String].self, for: .assets) == nil)  //: 解不开的那份已经删了
    }

    @Test func anOlderWriteDoesNotOverwriteANewerOne() async {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let store = SnapshotStore(directory: root, formatVersion: "1-1")
        let newer = Date(timeIntervalSince1970: 2_000)

        await store.save([Row(id: "new", title: "")], for: .works(workspaceID: "w1"), savedAt: newer)
        await store.save([Row(id: "old", title: "")], for: .works(workspaceID: "w1"), savedAt: Date(timeIntervalSince1970: 1_000))

        #expect(await store.load([Row].self, for: .works(workspaceID: "w1"))?.value.map(\.id) == ["new"])
    }

    @Test func retainKeepsOnlyTheNamedMessageSnapshots() async {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let store = SnapshotStore(directory: root, formatVersion: "1-1")
        for id in ["s1", "s2", "s3"] {
            await store.save([Row(id: id, title: "")], for: .messages(sessionID: id))
        }

        await store.retain(folder: SnapshotStore.Key.messagesFolder, names: ["s2"])

        #expect(await store.load([Row].self, for: .messages(sessionID: "s1")) == nil)
        #expect(await store.load([Row].self, for: .messages(sessionID: "s2")) != nil)
        #expect(await store.load([Row].self, for: .messages(sessionID: "s3")) == nil)
    }

    @Test func clearingTheConnectionCacheRemovesSnapshotsToo() async {
        let root = temporaryRoot()
        defer { try? FileManager.default.removeItem(at: root) }
        let cache = LocalCache(scope: .host(publicKey: "pk"), root: root, formatVersion: "1-1")
        await cache.snapshots.save([Row(id: "a", title: "正文")], for: .sessions)
        #expect(await cache.usage().lists > 0)

        await cache.clear()

        #expect(await cache.usage() == LocalCache.Usage(images: 0, media: 0, lists: 0))
        #expect(await cache.snapshots.load([Row].self, for: .sessions) == nil)
    }
}

@Suite("显示的是什么:只有连不上才写「未连接」")
struct FreshnessTests {
    private let offline = URLError(.notConnectedToInternet)
    private let asOf = Date(timeIntervalSince1970: 1_000)

    @Test func unreachableTurnsWhateverIsShownIntoOffline() {
        #expect(Freshness.cached(asOf: asOf).failed(offline) == .offline(asOf: asOf))
        #expect(Freshness.live(asOf: asOf).failed(offline) == .offline(asOf: asOf))
        #expect(Freshness.empty.failed(offline) == .empty)  //: 什么都没有时照旧弹「读取失败」
    }

    @Test func aServerErrorIsNotCalledOffline() {
        #expect(Freshness.cached(asOf: asOf).failed(MosaelError.server(500, detail: nil)) == .cached(asOf: asOf))
    }

    @Test func channelDropsCountAsUnreachableButRefusalsDoNot() {
        #expect(HostChannel.Failure.hostOffline.isUnreachable)
        #expect(HostChannel.Failure.dropped.isUnreachable)
        #expect(!HostChannel.Failure.denied.isUnreachable)
        #expect(!HostChannel.Failure.revoked.isUnreachable)
    }

    @Test func onlyServerDataIsLive() {
        #expect(Freshness.live(asOf: asOf).isLive)
        #expect(!Freshness.cached(asOf: asOf).isLive)
        #expect(!Freshness.offline(asOf: asOf).isLive)
    }
}

@Suite("网络恢复只在「从没有到有」时数一次")
@MainActor
struct NetworkMonitorTests {
    @Test func countsOnlyRecoveries() {
        let monitor = NetworkMonitor()
        let before = monitor.reconnects
        monitor.observe(satisfied: true)
        monitor.observe(satisfied: true)
        #expect(monitor.reconnects == before)
        monitor.observe(satisfied: false)
        monitor.observe(satisfied: true)
        #expect(monitor.reconnects == before + 1)
    }
}

// MARK: - 各 Store:先摆快照、再刷新(ADR 0120 第二步的验收)

private let workspaces = [Workspace(id: "w1", name: "工作区")]

private func boardsJSON(_ names: [String]) -> Data {
    let rows = names.enumerated().map { index, name in
        """
        {"id":"b\(index)","workspace_id":"w1","name":"\(name)","revision":1,"item_count":0,
         "created_at":"2026-12-01T00:00:00Z","updated_at":"2026-12-0\(index + 1)T00:00:00Z",
         "preview":{"items":[],"edges":[]}}
        """
    }
    return Data("[\(rows.joined(separator: ","))]".utf8)
}

private func jobsJSON(status: String) -> Data {
    Data("""
    {"jobs":[{"id":"j1","workspace_id":"w1","kind":"generation","status":"\(status)","progress":0.5,"message":"",
              "payload":{},"created_at":"2026-12-01T00:00:00Z","updated_at":"2026-12-01T00:00:00Z"}]}
    """.utf8)
}

/// 一次「启动」:新的连接、新的缓存对象,只有磁盘上的目录是同一个。
private func launch(root: URL) -> Connection {
    let server = ServerAddress("http://127.0.0.1:9")!
    return Connection(route: .server(server, token: "t"),
                      cache: LocalCache(scope: .server(server, username: "ana"), root: root, formatVersion: "1-1"),
                      urlSession: StubServer.session)
}

@MainActor
private func until(_ condition: () -> Bool) async {
    for _ in 0..<200 where !condition() {
        try? await Task.sleep(for: .milliseconds(10))
    }
}

extension StubServerSuites {
    @Suite("各列表:冷启动先摆上次的,连不上标「未连接」,连上了整份换新")
    @MainActor
    struct SnapshotRestoreTests {
        @Test func coldStartOfflineShowsLastListAndSaysOffline() async {
            let root = temporaryRoot()
            defer { try? FileManager.default.removeItem(at: root) }
            StubServer.reset(["/api/boards": (200, boardsJSON(["分镜", "海报"]))])
            let online = BoardStore()
            await online.load(connection: launch(root: root), workspaces: workspaces)
            guard case let .live(fetchedAt) = online.freshness else { Issue.record("第一次应当是服务器的"); return }

            StubServer.reset([:], offline: true)
            let offline = BoardStore()
            await offline.load(connection: launch(root: root), workspaces: workspaces)

            #expect(offline.summaries.map(\.name) == online.summaries.map(\.name))
            #expect(offline.freshness == .offline(asOf: fetchedAt))
            #expect(offline.loaded)
            #expect(offline.failure == nil)  //: 「未连接」那一行已经说了,不再弹一遍
        }

        @Test func snapshotIsReplacedWholeOnceTheServerAnswers() async {
            let root = temporaryRoot()
            defer { try? FileManager.default.removeItem(at: root) }
            StubServer.reset(["/api/boards": (200, boardsJSON(["旧的", "删掉的"]))])
            await BoardStore().load(connection: launch(root: root), workspaces: workspaces)

            StubServer.reset(["/api/boards": (200, boardsJSON(["新的"]))])
            let store = BoardStore()
            await store.load(connection: launch(root: root), workspaces: workspaces)

            #expect(store.summaries.map(\.name) == ["新的"])
            #expect(store.freshness.isLive)
        }

        @Test func aServerErrorKeepsTheSnapshotAndStillTellsYou() async {
            let root = temporaryRoot()
            defer { try? FileManager.default.removeItem(at: root) }
            StubServer.reset(["/api/boards": (200, boardsJSON(["分镜"]))])
            await BoardStore().load(connection: launch(root: root), workspaces: workspaces)

            StubServer.reset(["/api/boards": (500, Data("{}".utf8))])
            let store = BoardStore()
            await store.load(connection: launch(root: root), workspaces: workspaces)

            #expect(store.summaries.map(\.name) == ["分镜"])
            #expect(store.freshness.offlineSince == nil)  //: 连得上,只是对面出错:不叫「未连接」
            #expect(store.failure != nil)
        }

        @Test func restoredJobsAreNotAnnouncedAsJustFinished() async {
            let root = temporaryRoot()
            defer { try? FileManager.default.removeItem(at: root) }
            StubServer.reset(["/api/jobs/center": (200, jobsJSON(status: "running"))])
            let first = JobsFeed()
            first.start(connection: launch(root: root), workspaceID: "w1")
            await until { first.freshness.isLive }
            first.stop()

            //: 下一次启动:快照里 j1 还在跑,服务器说它已经做完。基线是服务器的第一份,不是快照 —— 不该说「刚做完」。
            StubServer.reset(["/api/jobs/center": (200, jobsJSON(status: "succeeded"))])
            let second = JobsFeed()
            second.start(connection: launch(root: root), workspaceID: "w1")
            await until { second.freshness.isLive }
            second.stop()

            #expect(second.jobs.map(\.status) == [.succeeded])
            #expect(second.settledEvents.isEmpty)
        }
    }
}
