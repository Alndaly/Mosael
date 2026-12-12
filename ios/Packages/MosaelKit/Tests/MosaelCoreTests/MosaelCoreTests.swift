import Foundation
import Network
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


/// Noise IK 的发起方:和后端对同一组固定向量(`backend/tests/fixtures/noise_ik_vector.json`)。
/// 两端各自的实现只要和它逐字节对上,就彼此对得上;改了任何一边的握手,这里先红。
@Suite("Noise IK:和后端同一组固定向量")
struct NoiseTests {
    private func hex(_ text: String) -> Data {
        var data = Data(); var index = text.startIndex
        while index < text.endIndex {
            let next = text.index(index, offsetBy: 2)
            data.append(UInt8(text[index..<next], radix: 16)!); index = next
        }
        return data
    }
    private func toHex(_ data: Data) -> String { data.map { String(format: "%02x", $0) }.joined() }

    @Test func matchesTheBackendVector() throws {
        let host = Noise.KeyPair(privateKey: hex("0101010101010101010101010101010101010101010101010101010101010101"))
        let device = Noise.KeyPair(privateKey: hex("0202020202020202020202020202020202020202020202020202020202020202"))
        #expect(toHex(host.publicKey) == "a4e09292b651c278b9772c569f5fa9bb13d906b46ab68c9df9dc2b4409f8a209")
        #expect(toHex(device.publicKey) == "ce8d3ad1ccb633ec7b70c17814a5c76ecd029685050d344745ba05870e587d59")
        var initiator = Noise.Initiator(local: device, remoteStatic: host.publicKey,
                                        ephemeral: Noise.KeyPair(privateKey: hex("0404040404040404040404040404040404040404040404040404040404040404")))
        let first = try initiator.writeMessage(Data("hello host".utf8))
        #expect(toHex(first) == "ac01b2209e86354fb853237b5de0f4fab13c7fcbf433a61c019369617fecf10b97270c0b31278a7c40bb9246b554f9d16ef6482fb36b6b5428c09fc27380c4a2a2a18f845401606fa43cfdbdc649a3b01719ba2f2eb519a3b9f29140f59d2aedbc95ea78b9d398700725")
        var (payload, transport) = try initiator.readMessage(hex("5dfedd3b6bd47f6fa28ee15d969d5bb0ea53774d488bdaf9df1c6e0124b3ef22d45bb3294fba1f1ef576de2850acd4a838682734ea6f0eb91922ff62"))
        #expect(String(decoding: payload, as: UTF8.self) == "hello device")
        #expect(toHex(try transport.encrypt(Data("GET /api/health".utf8))) == "728dee99c034fa7a491e5c6e28e06cba59588d357e15e2e98fa513ab63138a")
        #expect(String(decoding: try transport.decrypt(hex("a0adcc6021013cfe7d9aefc6cbd2122e5c51523c0e77")), as: UTF8.self) == "200 OK")
        #expect(Noise.pairingCode(host: host.publicKey, device: device.publicKey) == "427 908")
    }

    @Test func aTamperedMessageDoesNotOpen() throws {
        let host = Noise.KeyPair(privateKey: hex("0101010101010101010101010101010101010101010101010101010101010101"))
        let device = Noise.KeyPair(privateKey: hex("0202020202020202020202020202020202020202020202020202020202020202"))
        var initiator = Noise.Initiator(local: device, remoteStatic: host.publicKey,
                                        ephemeral: Noise.KeyPair(privateKey: hex("0404040404040404040404040404040404040404040404040404040404040404")))
        _ = try initiator.writeMessage(Data("hello host".utf8))
        var tampered = hex("5dfedd3b6bd47f6fa28ee15d969d5bb0ea53774d488bdaf9df1c6e0124b3ef22d45bb3294fba1f1ef576de2850acd4a838682734ea6f0eb91922ff62"); tampered[tampered.count - 1] ^= 1
        #expect(throws: Noise.Failure.decrypt) { _ = try initiator.readMessage(tampered) }
    }
}

@Suite("扫码添加:电脑上那张二维码的链接(和后端 remote_access/pairing.py 同一个形状)")
struct PairingInviteTests {
    private let key = Data(repeating: 7, count: 32).base64EncodedString()
        .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")

    @Test func readsTheBackendLink() throws {
        let url = try #require(URL(string: "mosael://pair?v=1&k=\(key)&a=192.168.1.20%3A47615%2C100.101.2.3%3A47615&s=abc_DEF-123&n=kinda-macbp"))
        let invite = try #require(PairingInvite(url: url))
        #expect(invite.hostPublicKey == key)
        #expect(invite.addresses == ["192.168.1.20:47615", "100.101.2.3:47615"])
        #expect(invite.secret == "abc_DEF-123")
        #expect(invite.hostName == "kinda-macbp")
    }

    @Test func rejectsOtherLinks() throws {
        for text in ["https://mosael.com/pair?v=1&k=\(key)&s=x", "mosael://pair?v=2&k=\(key)&s=x",
                     "mosael://pair?v=1&k=short&s=x", "mosael://pair?v=1&k=\(key)", "mosael://open?v=1&k=\(key)&s=x"] {
            let url = try #require(URL(string: text))
            #expect(PairingInvite(url: url) == nil, "\(text)")
        }
    }

    @Test func aScannedComputerHasNoRelay() throws {
        let url = try #require(URL(string: "mosael://pair?v=1&k=\(key)&a=10.0.0.2%3A47615&s=x&n=Mac"))
        let invite = try #require(PairingInvite(url: url))
        let link = HostChannel.Link(invite: invite, deviceKey: .generate(), deviceName: "iPhone")
        #expect(link.relay == nil, "扫码加的电脑只能在同一个网里连")
        #expect(link.addresses == ["10.0.0.2:47615"])
        let stored = try JSONDecoder().decode(HostChannel.Link.self, from: JSONEncoder().encode(link))
        #expect(stored == link, "随会话存进 Keychain 再读回来是同一个")
    }
}

@Suite("打洞:STUN 编解码、地址、几条路一起跑谁先成用谁(ADR 0115 第 5 步)")
struct HolePunchTests {
    /// 按 RFC 5389 手写一份成功回复:XOR-MAPPED-ADDRESS 203.0.113.7:51820。
    private func reply(to transaction: Data, ip: [UInt8] = [203, 0, 113, 7], port: Int = 51820) -> Data {
        let cookie: [UInt8] = [0x21, 0x12, 0xA4, 0x42]
        var bytes: [UInt8] = [0x01, 0x01, 0x00, 0x0C] + cookie + [UInt8](transaction)
        let xport = port ^ 0x2112
        bytes += [0x00, 0x20, 0x00, 0x08, 0x00, 0x01, UInt8(xport >> 8), UInt8(xport & 0xFF)]
        bytes += zip(ip, cookie).map { $0 ^ $1 }
        return Data(bytes)
    }

    @Test func bindingRequestIsTwentyBytesWithCookie() {
        let (transaction, message) = Stun.bindingRequest()
        #expect(message.count == 20 && transaction.count == 12)
        #expect([UInt8](message.prefix(8)) == [0x00, 0x01, 0x00, 0x00, 0x21, 0x12, 0xA4, 0x42])
        #expect(Data(message.suffix(12)) == transaction)
    }

    @Test func readsXorMappedAddress() {
        let (transaction, _) = Stun.bindingRequest()
        #expect(Stun.mappedAddress(in: reply(to: transaction), transaction: transaction) == "203.0.113.7:51820")
        #expect(Stun.mappedAddress(in: reply(to: Stun.bindingRequest().transaction), transaction: transaction) == nil,
                "别的事务的回复不认")
        #expect(Stun.mappedAddress(in: Data("\u{0}\u{0}mosael-punch".utf8), transaction: transaction) == nil, "打洞包不是 STUN")
    }

    @Test func endpointsParse() {
        #expect(HolePunch.endpoint("203.0.113.7:47615") != nil)
        #expect(HolePunch.endpoint("203.0.113.7") == nil)
        #expect(HolePunch.endpoint(":47615") == nil)
        #expect(HolePunch.endpoint("203.0.113.7:99999") == nil)
        guard case let .hostPort(.ipv6(ip), port)? = HolePunch.endpoint("[2409:8a28::7]:47615") else {
            Issue.record("IPv6 候选带方括号,拆得出地址和端口"); return
        }
        #expect(ip == IPv6Address("2409:8a28::7") && port == 47615)
        #expect(HolePunch.endpoint("2409:8a28::7:47615") == nil, "IPv6 不带方括号分不清哪段是端口,不认")
        #expect(HolePunch.endpoint("[not-an-ip]:47615") == nil)
        #expect(LocalAddresses.isGlobalUnicast(Data(IPv6Address("2409:8a28::7")!.rawValue)))
        #expect(!LocalAddresses.isUsableIPv4(0xC6120001), "198.18.0.1 是 Clash 的假 IP,不能报成候选")
        #expect(!LocalAddresses.isUsableIPv4(0xC613FFFF), "198.19.255.255 同属 198.18/15")
        #expect(LocalAddresses.isUsableIPv4(0xC0A80A01), "192.168.10.1 是正常局域网地址")
        #expect(!LocalAddresses.isUsableIPv4(0xA9FE0001), "169.254/16 是链路本地")
        #expect(!LocalAddresses.isGlobalUnicast(Data(IPv6Address("fe80::1")!.rawValue)), "链路本地出不了这个网")
        #expect(!LocalAddresses.isGlobalUnicast(Data(IPv6Address("fd7a:115c:a1e0::1")!.rawValue)), "ULA(tailnet)出不了这个网")
    }

    @Test func punchingStaysOffTunnelInterfaces() {
        #expect(LocalAddresses.isTunnel("utun14"), "代理 VPN 的隧道网卡:地址是假 IP 段,从外面连不进来")
        #expect(LocalAddresses.isTunnel("ipsec0"))
        #expect(!LocalAddresses.isTunnel("pdp_ip0"), "蜂窝")
        #expect(!LocalAddresses.isTunnel("en0"), "Wi‑Fi")
        let parameters = HolePunch.onPhysicalInterface(.udp, nil)
        #expect(parameters.prohibitedInterfaceTypes?.contains(.other) == true,
                "STUN 和 QUIC 不能走隧道:代理换了出口端口,报给电脑的地址就对不上")
    }

    @Test func dialsOnlyTheFirstTargetOfEachFamily() {
        let targets = ["112.10.203.1:4251", "[2409:8a28::7]:47615", "[2409:8a28::8]:47615", "192.168.5.57:47615"]
            .compactMap(HolePunch.endpoint)
        #expect(HolePunch.firstOfEachFamily(targets).map(HolePunch.describe) == ["[2409:8a28::7]:47615", "112.10.203.1:4251"],
                "一个本地口只起得来一条 QUIC:每族只连电脑排在最前的那个")
        #expect(HolePunch.firstOfEachFamily([]).isEmpty)
    }

    /// 记下被关掉没有的假管子。
    final class FakePipe: MessagePipe, @unchecked Sendable {
        private let lock = NSLock()
        private var closedFlag = false
        var closed: Bool { lock.withLock { closedFlag } }
        func send(_ message: Data) async throws {}
        func receive() async throws -> Data { throw HostChannel.Failure.dropped }
        func ping(within limit: Duration) async throws {}
        func close() { lock.withLock { closedFlag = true } }
    }

    /// 竞速只看结论,不碰里面的密钥:一对空的就够。
    private func transport() -> Noise.Transport {
        Noise.Transport(send: Noise.CipherState(key: nil), receive: Noise.CipherState(key: nil))
    }

    @Test func firstConnectedWinsAndLateWinnerIsClosed() async {
        let first = FakePipe(), late = FakePipe()
        let made = transport()
        let outcome = await HostChannel.race([
            { .unreachable },
            { try? await Task.sleep(for: .milliseconds(20)); return .connected(first, made, .direct) },
            { try? await Task.sleep(for: .milliseconds(60)); return .connected(late, made, .localNetwork) },
        ], within: .seconds(2))
        guard case let .connected(pipe, _, via) = outcome else { Issue.record("应该连上"); return }
        #expect((pipe as? FakePipe) === first && via == .direct)
        #expect(!first.closed)
        #expect(late.closed, "晚到的赢家关掉,不留一条没人用的连接")
    }

    @Test func refusedBeatsUnreachableWhenNothingConnects() async {
        let outcome = await HostChannel.race([{ .unreachable }, { .refused }], within: .seconds(2))
        #expect(outcome.isRefused)
        let none = await HostChannel.race([{ try? await Task.sleep(for: .seconds(5)); return .unreachable }], within: .milliseconds(50))
        #expect(!none.isRefused, "到点就收,不等慢的那个")
    }

    @Test func punchFailureSurvivesTheRaceWhenNothingConnects() async {
        let failure = PunchFailure(stage: .openSocket, detail: "No route to host")
        let outcome = await HostChannel.race([{ .unreachable }, { .punchFailed(failure) }], within: .seconds(2))
        guard case let .punchFailed(kept) = outcome else { Issue.record("打洞的原因不该在竞速里丢掉"); return }
        #expect(kept == failure)
        let refused = await HostChannel.race([{ .punchFailed(failure) }, { .refused }], within: .seconds(2))
        #expect(refused.isRefused, "被拒比没打通更确定:电脑不认这把公钥,换路也没用")
    }
}

@Suite("打洞停在哪一步:失败时说清卡在哪、那时知道什么")
struct PunchTraceTests {
    @Test func failureCarriesTheCurrentStageAndWhatWasKnown() {
        let trace = PunchTrace()
        trace.enter(.openSocket)
        #expect(trace.fail("No route to host") == PunchFailure(stage: .openSocket, detail: "No route to host"))
        trace.enter(.exchange, known: "手机公网地址 203.0.113.7:50000")
        trace.enter(.connect)
        let failure = trace.fail("这些地址都没握上手")
        #expect(failure.stage == .connect)
        #expect(failure.detail == "手机公网地址 203.0.113.7:50000 · 这些地址都没握上手", "后一步没给新的已知,沿用前一步的")
    }

    @Test func failureListsEachAttemptsLastStatus() {
        let trace = PunchTrace()
        trace.enter(.connect)
        trace.note("[2409:8a28::7]:47615", "0.0s 发起")
        trace.note("112.10.203.1:8801", "0.0s 发起")
        trace.note("[2409:8a28::7]:47615", "0.4s QUIC 通了")
        let failure = trace.timedOut()
        #expect(failure.detail.hasSuffix("[2409:8a28::7]:47615 → 0.4s QUIC 通了; 112.10.203.1:8801 → 0.0s 发起"),
                "按起的先后逐路列,每路只留最近一次")
    }

    @Test func endpointsAreWrittenLikeCandidates() {
        #expect(HolePunch.describe(.hostPort(host: .ipv6(IPv6Address("2409:8a28::7")!), port: 47615)) == "[2409:8a28::7]:47615")
        #expect(HolePunch.describe(.hostPort(host: "203.0.113.7", port: 47615)) == "203.0.113.7:47615")
    }

    @Test func timeoutNamesTheStepItStoppedAt() {
        let trace = PunchTrace()
        trace.enter(.exchange)
        #expect(trace.timedOut().stage == .exchange)
    }

    @Test func directFailureTellsTheUserWhereItStopped() {
        let message = HostChannel.Failure.directUnavailable(PunchFailure(stage: .openSocket, detail: "No route to host"))
            .errorDescription ?? ""
        #expect(message.contains(PunchFailure.Stage.openSocket.title) && message.contains("No route to host"))
    }
}

@Suite("登录 Cloud 的三种方式:和桌面版同一组接口")
struct CloudSignInTests {
    @Test func passwordGoesByWhetherItLooksLikeAnEmail() {
        let email = CloudAccount.request(for: .password(identifier: "alice@example.com", password: "pw"))
        #expect(email.path == "/login" && email.payload == ["email": "alice@example.com", "password": "pw"])
        let phone = CloudAccount.request(for: .password(identifier: "13800138000", password: "pw"))
        #expect(phone.path == "/login/phone" && phone.payload == ["phone": "13800138000", "password": "pw"])
    }

    @Test func codesGoToTheirOwnVerifyEndpoints() {
        let sms = CloudAccount.request(for: .code(.sms, to: "13800138000", code: "123456"))
        #expect(sms.path == "/login/sms/verify" && sms.payload == ["phone": "13800138000", "code": "123456"])
        let email = CloudAccount.request(for: .code(.email, to: "alice@example.com", code: "123456"))
        #expect(email.path == "/login/code/verify" && email.payload == ["email": "alice@example.com", "code": "123456"])
    }
}

@Suite("Cloud 账号和「连着哪台电脑」分开:返回不退出账号")
@MainActor
struct CloudLoginTests {
    private let login = CloudLogin(cloud: ServerAddress("127.0.0.1:9")!, deviceToken: "mct_test")

    @Test func aRememberedLoginSurvivesRelaunchAndBack() {
        let logins = MemoryVault<CloudLogin>(login)
        let store = SessionStore(sessions: MemoryVault<StoredSession>(), cloudLogins: logins)
        #expect(store.cloudLogin == login, "重启后还登录着")
        store.startCloud()
        store.back()
        #expect(store.phase == .welcome)
        #expect(store.cloudLogin == login && logins.load() == login, "返回只是回到起点,账号还在")
    }

    @Test func signingOutOfCloudForgetsTheLogin() async {
        let logins = MemoryVault<CloudLogin>(login)
        let store = SessionStore(sessions: MemoryVault<StoredSession>(), cloudLogins: logins)
        await store.signOutOfCloud()  // 吊销请求打不通(127.0.0.1:9)也要忘掉本地这份
        #expect(store.cloudLogin == nil && logins.load() == nil)
    }
}

@Suite("回复的逐字流:字节块切成 SSE 行、只留 data")
struct EventStreamTests {
    private func chunks(_ parts: [String]) -> AsyncThrowingStream<Data, Error> {
        AsyncThrowingStream { continuation in
            for part in parts { continuation.yield(Data(part.utf8)) }
            continuation.finish()
        }
    }

    @Test func linesSurviveChunkBoundaries() async throws {
        //: 块边界落在一行中间、落在多字节汉字中间,都要等凑齐一行再交。
        let bytes = Array("data: {\"text\":\"你好\"}\r\n\n: ping\n".utf8)
        let split = [Data(bytes[0..<17]), Data(bytes[17..<22]), Data(bytes[22...])]
        let stream = AsyncThrowingStream<Data, Error> { continuation in
            for piece in split { continuation.yield(piece) }
            continuation.finish()
        }
        var lines: [String] = []
        for try await line in Connection.lines(of: stream) { lines.append(line) }
        #expect(lines == ["data: {\"text\":\"你好\"}", "", ": ping"])
    }

    @Test func halfLineAtEndIsDropped() async throws {
        var lines: [String] = []
        for try await line in Connection.lines(of: chunks(["data: a\nda", "ta: b"])) { lines.append(line) }
        #expect(lines == ["data: a"])
    }

    @Test func onlyDataLinesCarryPayload() {
        #expect(Connection.payload(of: "data: {\"done\":true}") == Data("{\"done\":true}".utf8))
        #expect(Connection.payload(of: "data:{}") == Data("{}".utf8))
        #expect(Connection.payload(of: ": keep-alive") == nil)
        #expect(Connection.payload(of: "") == nil)
        #expect(Connection.payload(of: "event: message") == nil)
    }
}

@Suite("任务详情:结果里做出来的素材")
struct JobDetailTests {
    @Test func collectsAssetIDsInOrderWithoutDuplicates() {
        let result: [String: (any Sendable)?] = [
            "asset_id": "a1",
            "asset_ids": ["a2", "a1", nil] as [(any Sendable)?],
            "outputs": ["poster_asset_id": "a3", "note": "x"] as [String: (any Sendable)?],
            "count": 3,
        ]
        #expect(JobDetail.assetIDs(in: result) == ["a1", "a2", "a3"])
        #expect(JobDetail.assetIDs(in: ["message": "no assets"]).isEmpty)
    }
}

@Suite("通道:断开时哪些请求自己重发")
struct HostChannelRetryTests {
    @Test func onlyReadsAreRetried() {
        #expect(HostChannel.retriable("GET"))
        #expect(HostChannel.retriable("head"))
        #expect(!HostChannel.retriable("POST"))
        #expect(!HostChannel.retriable("DELETE"))
    }
}
