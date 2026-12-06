import Foundation
import MosaelPush

/// 连到自己电脑的那条通道(ADR 0115 §4):Noise 端到端加密,一条通道上并发跑多条请求。路按顺序试,同一时刻只用一条:
///
/// 1. **直连**,两条一起起跑,谁先握上手用谁:
///    - **局域网**:记下的地址(Cloud 目录 / 二维码给的)和 Bonjour 现找到的地址一起试,几秒内没有就放弃;
///    - **打洞**(`HolePunch`,登录着 Cloud 的才有):经 Cloud 交换一次地址,打通一个 UDP 洞跑 QUIC;
/// 2. **经 MosaelCloud 中转**:登录着 Cloud 的才有这条。第一次连接时电脑上要点一次「允许」(直连的两条路从不问),
///    期间 `onPairing` 报出配对码。
///
/// - 不管走哪条路,字节都经一条 `MessagePipe`,里面是同一套握手、分帧、多路复用;
/// - 断了(换网络、锁屏回来)不用管:下一条请求自己重连,重新选路 —— 回到家里的 Wi‑Fi 就又是局域网直连。
///   正好赶上断开的那条**读**请求(GET / HEAD,还没收到响应头)自己重连重发一次,不把「断开了」报给界面;
///   App 回到前台时先 `checkAlive()`:后台期间电脑那头因为收不到 ping 已经关了连接,手机这边却还以为连着;
/// - Cloud 只转发加密后的字节(或只递一次地址)。主机那头把请求交给本机后端,身份是这条通道的远程会话 —— 手机上没有任何 bearer 令牌。
public actor HostChannel {
    /// 记住的那台电脑:它是谁(名字、公钥)、这部手机自己的私钥、去哪儿找它。随会话存 Keychain。
    public struct Link: Codable, Sendable, Equatable {
        public let hostName: String
        public let hostPublicKey: String
        public let devicePrivateKey: Data
        /// 报给电脑的这部手机的名字(扫码添加时电脑上的「已连接的设备」里显示它)。
        public let deviceName: String
        /// 最近知道的局域网地址(`ip:端口`)。不对了也没关系:Bonjour 会现找。
        public let addresses: [String]
        /// 经哪个 Cloud 中转;扫码添加、没登录 Cloud 的是 nil —— 只能在同一个网里连。
        public let relay: Relay?

        public struct Relay: Codable, Sendable, Equatable {
            public let cloud: ServerAddress
            public let deviceToken: String
            public let hostID: String
        }

        /// 经 Cloud 账号选中的电脑。
        public init(cloud: ServerAddress, deviceToken: String, host: RemoteHost, deviceKey: Noise.KeyPair, deviceName: String) {
            hostName = host.name
            hostPublicKey = host.publicKey
            devicePrivateKey = deviceKey.privateKey
            self.deviceName = deviceName
            addresses = host.addresses
            relay = Relay(cloud: cloud, deviceToken: deviceToken, hostID: host.id)
        }

        /// 扫电脑上的二维码加进来的电脑。
        public init(invite: PairingInvite, deviceKey: Noise.KeyPair, deviceName: String) {
            hostName = invite.hostName
            hostPublicKey = invite.hostPublicKey
            devicePrivateKey = deviceKey.privateKey
            self.deviceName = deviceName
            addresses = invite.addresses
            relay = nil
        }
    }

    /// 用户选的连接方式。`automatic` 是原来的行为:局域网和打洞一起试,打不通再走中转;
    /// 其余三种是手动指定一条路,失败就报错,不再悄悄换路。
    public enum TransportPreference: String, Codable, Sendable, CaseIterable {
        case automatic
        case localNetwork
        /// 经 Cloud 只交换一次地址,之后走 UDP 打洞 + QUIC,不经过中转转发。
        case direct
        case relay

        /// 此刻走的路是不是这个选择要的那条(`automatic` 哪条都算)。
        public func isSatisfied(by via: Via) -> Bool {
            switch self {
            case .automatic: true
            case .localNetwork: via == .localNetwork
            case .direct: via == .direct
            case .relay: via == .relay
            }
        }
    }

    /// 此刻走的是哪条路(「我的」页上写给人看)。
    public enum Via: Sendable, Equatable {
        case localNetwork
        /// 打洞打通的点对点直连(不在同一个网里,也不经 Cloud)。
        case direct
        case relay
    }

    /// 一条响应:头一到就交出去,响应体是一条流 —— 一帧一帧边收边给(SSE 这样的长响应因此是真的流式)。
    /// 不再读了(流被丢下 / 取消)就通知电脑停掉这条请求。
    public struct Response: Sendable {
        public let status: Int
        public let headers: [(String, String)]
        public let body: AsyncThrowingStream<Data, Error>

        /// 把响应体收齐(缩略图、JSON 这类短响应)。
        public func collect() async throws -> Data {
            var data = Data()
            for try await chunk in body { data.append(chunk) }
            return data
        }
    }

    /// 通道断开的原因:关闭码和 Cloud、主机两头同一套(cloud/remote/hub.py、domain/remote_access/channel.py)。
    public enum Failure: LocalizedError, Equatable {
        case denied, approvalTimedOut, hostOffline, quotaExceeded, revoked, signedOut, protocolViolation, dropped
        /// 只能局域网连(扫码加的、没登录 Cloud),而这会儿不在同一个网里。
        case notOnLocalNetwork
        /// 局域网里找到了电脑,但它不认这部手机(二维码过期 / 用过了,或这部手机已被撤销),又没有中转可退。
        case notRecognized
        /// 手动选了「点对点」,但这台电脑没有 Cloud 中转,没法交换打洞地址。
        case directNeedsCloud
        /// 手动选了「点对点」,这次没打通;带着停在哪一步、为什么。
        case directUnavailable(PunchFailure)
        /// 手动选了「中转」,但这台电脑是扫码加的 / 没登录 Cloud,没有中转可走。
        case relayUnavailable

        init(closeCode: Int) {
            switch closeCode {
            case 4403: self = .denied
            case 4408: self = .approvalTimedOut
            case 4404: self = .hostOffline
            case 4429: self = .quotaExceeded
            case 4410: self = .revoked
            case 4401: self = .signedOut
            case 4400: self = .protocolViolation
            default: self = .dropped
            }
        }

        /// 电脑那头已经不认这部手机了(被撤销、二维码失效、Cloud 登录失效):重试没用,要回到起点重新连。
        public var needsReconnect: Bool {
            switch self {
            case .revoked, .notRecognized, .signedOut: true
            default: false
            }
        }

        public var errorDescription: String? {
            switch self {
            case .denied: String(localized: "电脑上拒绝了这次连接", bundle: .module)
            case .approvalTimedOut: String(localized: "电脑上没有人点「允许」,稍后再试", bundle: .module)
            case .hostOffline: String(localized: "这台电脑现在不在线:确认它开着 Mosael,并且打开了「允许我的其他设备连接」", bundle: .module)
            case .quotaExceeded: String(localized: "本月的中转流量用完了", bundle: .module)
            case .revoked: String(localized: "这部手机已在电脑上被撤销,需要重新连接", bundle: .module)
            case .signedOut: String(localized: "MosaelCloud 的登录失效了,请重新登录", bundle: .module)
            case .protocolViolation: String(localized: "通道的数据对不上,已断开", bundle: .module)
            case .dropped: String(localized: "和电脑的连接断开了", bundle: .module)
            case .notOnLocalNetwork:
                String(localized: "找不到这台电脑:确认手机和它在同一个 Wi‑Fi,并且它开着「允许我的其他设备连接」", bundle: .module)
            case .notRecognized:
                String(localized: "电脑没有认出这部手机:二维码过期了,或者这部手机已被撤销。在电脑上重新显示二维码再扫一次", bundle: .module)
            case .directNeedsCloud:
                String(localized: "点对点直连要先登录 MosaelCloud:Cloud 只负责替两端交换一次地址,不转发内容", bundle: .module)
            case let .directUnavailable(failure):
                String(localized: "点对点直连没打通,卡在「\(failure.stage.title)」:\(failure.detail)", bundle: .module)
            case .relayUnavailable:
                String(localized: "这台电脑没有 MosaelCloud 中转,换回「自动选择」或「仅局域网」", bundle: .module)
            }
        }
    }

    /// 等电脑上点「允许」最多等这么久(主机那头是两分钟,这里多留一点给网络)。
    static let approvalTimeout: Duration = .seconds(150)
    /// 局域网这条路一共试这么久;局域网里从不等「允许」,握手是即时的,几秒还没成就是不在同一个网里。
    static let localBudget: Duration = .seconds(3)
    /// 打洞这条路一共试这么久(问 STUN、经 Cloud 交换地址、QUIC 握手);和局域网同时起跑,最坏比只试局域网多等一秒。
    static let punchBudget: Duration = .seconds(4)
    /// Bonjour 找主机最多找这么久(要留出握手的时间)。
    static let discoveryBudget: Duration = .milliseconds(1800)
    /// 主机局域网口上的路径。
    static let localPath = "/remote"

    public let link: Link
    private let urlSession: URLSession
    private var preference: TransportPreference
    private var pipe: (any MessagePipe)?
    private var transport: Noise.Transport?
    private var connecting: Task<Void, Error>?
    private var outbox: AsyncStream<Data>.Continuation?
    private var nextStream: UInt32 = 1
    private var pending: [UInt32: Pending] = [:]
    /// 第几条连接:泵只拆**自己那一条**。旧连接被关掉后它的收泵晚一点才报错,那时可能已经连上了新的。
    private var generation = 0
    public private(set) var via: Via?

    /// 一条在途的请求:还在等响应头时 `head` 不为空;头到了之后只剩往响应体流里送字节。
    private struct Pending {
        var head: CheckedContinuation<Response, Error>?
        let body: AsyncThrowingStream<Data, Error>
        let sink: AsyncThrowingStream<Data, Error>.Continuation

        func fail(_ error: Error) {
            head?.resume(throwing: error)
            sink.finish(throwing: error)
        }
    }

    public init(link: Link, urlSession: URLSession = .mosael,
                preference: TransportPreference = .automatic) {
        self.link = link
        self.urlSession = urlSession
        self.preference = preference
    }

    /// 用户选的连接方式(「我的」页的菜单读它)。
    public var transportPreference: TransportPreference { preference }

    /// 切换后立刻按新方式连一次;成功才记住这次选择,失败回到原来的方式并把错误交给调用方。
    /// 这样选「仅局域网」而当前不在同一个网时,不会把用户永久锁在一个连不上的配置里。
    public func setTransportPreference(_ next: TransportPreference) async throws {
        guard next != preference else { return }
        let previous = preference
        preference = next
        close()
        do {
            try await connect()
            Self.saveTransportPreference(next, for: link.hostPublicKey)
        } catch {
            preference = previous
            //: 新路没通,回到原来的路重连一次 —— 用户切错选项时不该连原来好好的连接也断着。
            try? await connect()
            throw error
        }
    }

    /// 连接方式是「这台手机连着这台电脑」的偏好,按主机公钥存在本机;不写进 Keychain 里的登录会话。
    public static func savedTransportPreference(for hostPublicKey: String) -> TransportPreference {
        guard let raw = UserDefaults.standard.string(forKey: preferenceKey(hostPublicKey)),
              let value = TransportPreference(rawValue: raw) else { return .automatic }
        return value
    }

    private static func saveTransportPreference(_ preference: TransportPreference, for hostPublicKey: String) {
        UserDefaults.standard.set(preference.rawValue, forKey: preferenceKey(hostPublicKey))
    }

    private static func preferenceKey(_ hostPublicKey: String) -> String {
        "mosael.host.transport.\(hostPublicKey)"
    }

    // MARK: - 请求

    /// 后台回来、对面早就关了的连接,第一条请求会撞上「断开」。读请求没有副作用,重连后重发一次;写请求不重发 ——
    /// 电脑可能已经收到并执行了,只是回应没回来,重发会做两遍。
    public func send(method: String, path: String, headers: [(String, String)], body: Data?) async throws -> Response {
        do {
            return try await sendOnce(method: method, path: path, headers: headers, body: body)
        } catch Failure.dropped where Self.retriable(method) {
            return try await sendOnce(method: method, path: path, headers: headers, body: body)
        }
    }

    static func retriable(_ method: String) -> Bool {
        ["GET", "HEAD", "OPTIONS"].contains(method.uppercased())
    }

    /// 连着就探一下(WebSocket ping,几秒内没回应算断):断了就拆掉,下一条请求重新选路连上。
    /// 在途的请求这时也一定走不通了,让它们照常失败(读请求会自己重发)。
    public func checkAlive(within limit: Duration = .seconds(3)) async {
        guard transport != nil, let pipe else { return }
        do {
            try await pipe.ping(within: limit)
        } catch {
            pipe.close()
            tearDown(Failure.dropped)
        }
    }

    private func sendOnce(method: String, path: String, headers: [(String, String)], body: Data?) async throws -> Response {
        try await connect()
        let stream = nextStream
        nextStream += 1
        let (responseBody, sink) = AsyncThrowingStream<Data, Error>.makeStream()
        //: 读的一方不读了(离开对话页、任务被取消):让电脑停掉这条请求,别让一条 SSE 空跑到这一轮结束。
        sink.onTermination = { [weak self] termination in
            if case .cancelled = termination { Task { await self?.abandon(stream) } }
        }
        return try await withCheckedThrowingContinuation { continuation in
            pending[stream] = Pending(head: continuation, body: responseBody, sink: sink)
            do {
                let head = RemoteRequestHead(method: method, path: path, headers: headers.map { [$0.0, $0.1] })
                var frames = [try RemoteFrame(json: .requestHead, stream: stream, head)]
                if let body {
                    var offset = body.startIndex
                    while offset < body.endIndex {
                        let end = body.index(offset, offsetBy: RemoteFrame.maxPayload, limitedBy: body.endIndex) ?? body.endIndex
                        frames.append(RemoteFrame(.requestBody, stream: stream, payload: Data(body[offset..<end])))
                        offset = end
                    }
                }
                frames.append(RemoteFrame(.requestEnd, stream: stream))
                try enqueue(frames)
            } catch {
                pending.removeValue(forKey: stream)?.fail(error)
            }
        }
    }

    /// 读的一方丢下了这条响应:告诉电脑「这条不要了」(它会取消那次 ASGI 调用),本地也忘掉。
    private func abandon(_ stream: UInt32) {
        guard pending.removeValue(forKey: stream) != nil else { return }
        try? enqueue([try RemoteFrame(json: .reset, stream: stream, ["reason": "cancelled"])])
    }

    /// 连上(已连着就直接回)。第一次经中转连接时 `onPairing` 报出配对码,电脑上点了「允许」才返回;
    /// 扫码添加的第一次连接带上二维码里的口令(`pairSecret`)。
    public func connect(pairSecret: String? = nil, onPairing: (@Sendable (String) -> Void)? = nil) async throws {
        if transport != nil { return }
        if let connecting { return try await connecting.value }
        let attempt = Task { try await open(pairSecret: pairSecret, onPairing: onPairing) }
        connecting = attempt
        defer { connecting = nil }
        try await attempt.value
    }

    public func close() {
        pipe?.close()
        tearDown(Failure.dropped)
    }

    // MARK: - 选路与握手

    private func open(pairSecret: String?, onPairing: (@Sendable (String) -> Void)?) async throws {
        guard let hostKey = Data(base64URL: link.hostPublicKey) else { throw Failure.protocolViolation }
        let handshake = Handshake(deviceKey: Noise.KeyPair(privateKey: link.devicePrivateKey), hostKey: hostKey,
                                  hello: Hello(name: link.deviceName, pair: pairSecret))
        switch preference {
        case .automatic:
            let direct = await Self.openDirect(link: link, handshake: handshake, urlSession: urlSession)
            if establish(direct) { return }
            //: 直连的路上电脑不认这把公钥:经 Cloud 选中的电脑第一次连接正是这样(直连从不弹「允许」),退到中转去问;
            //: 没有中转的(扫码加的),就是二维码失效或已被撤销。
            guard let relay = link.relay else {
                throw direct.isRefused ? Failure.notRecognized : Failure.notOnLocalNetwork
            }
            let (pipe, transport) = try await Self.openRelay(relay, handshake: handshake, urlSession: urlSession, onPairing: onPairing)
            established(pipe, transport, via: .relay)

        case .localNetwork:
            let local = await Self.openLocal(link: link, handshake: handshake, urlSession: urlSession)
            if establish(local) { return }
            throw local.isRefused ? Failure.notRecognized : Failure.notOnLocalNetwork

        case .direct:
            guard let relay = link.relay else { throw Failure.directNeedsCloud }
            let punched = await HolePunch.open(relay, handshake: handshake, within: Self.punchBudget)
            if establish(punched) { return }
            //: 没握上就只有两种:电脑不认这把公钥,或带着原因的没打通(`HolePunch.open` 不回光秃秃的 `.unreachable`)。
            if case let .punchFailed(failure) = punched { throw Failure.directUnavailable(failure) }
            throw Failure.notRecognized

        case .relay:
            guard let relay = link.relay else { throw Failure.relayUnavailable }
            let (pipe, transport) = try await Self.openRelay(relay, handshake: handshake, urlSession: urlSession, onPairing: onPairing)
            established(pipe, transport, via: .relay)
        }
    }

    /// 把一条直连尝试的结果接上;没接上就交给调用方决定报哪个错。
    private func establish(_ outcome: DirectOutcome) -> Bool {
        guard case let .connected(pipe, transport, via) = outcome else { return false }
        established(pipe, transport, via: via)
        return true
    }

    private func established(_ pipe: any MessagePipe, _ transport: Noise.Transport, via: Via) {
        self.pipe = pipe
        self.transport = transport
        self.via = via
        generation += 1
        startPumps(pipe, generation: generation)
    }

    /// 握手要的几样:两把公钥,和第一条消息里加密带过去的 `Hello`。
    struct Handshake: Sendable {
        let deviceKey: Noise.KeyPair
        let hostKey: Data
        let hello: Hello

        var pairingCode: String { Noise.pairingCode(host: hostKey, device: deviceKey.publicKey) }

        /// 发第一条、收第二条,回握完的那一对。每次尝试现生成临时密钥(`Initiator` 自己做)。
        func run(on pipe: any MessagePipe, within limit: Duration) async throws -> Noise.Transport {
            var initiator = Noise.Initiator(local: deviceKey, remoteStatic: hostKey)
            try await pipe.send(try initiator.writeMessage(try JSONEncoder().encode(hello)))
            let reply = try await HostChannel.receive(pipe, within: limit)
            return try initiator.readMessage(reply).transport
        }
    }

    /// 握手第一条消息里加密带过去的:这部手机的名字;扫码添加的第一次还有二维码里的口令。
    struct Hello: Encodable, Sendable {
        let name: String
        let pair: String?
    }

    /// 一条不经中转的路(或其中一个地址)试下来的结论。
    enum DirectOutcome: Sendable {
        case connected(any MessagePipe, Noise.Transport, Via)
        /// 连到了电脑,但它不认这把公钥(4403 / 4410)。
        case refused
        case unreachable
        /// 打洞那条路没通,带着停在哪一步(`HolePunch`)。对选路来说和 `.unreachable` 一样,只是多说了原因。
        case punchFailed(PunchFailure)

        var isRefused: Bool {
            if case .refused = self { true } else { false }
        }
    }

    /// 几个尝试一起跑,第一个握上手的赢(其余取消,晚到的赢家关掉);`budget` 内都不成:有被拒的就是被拒,否则连不上。
    static func race(_ attempts: [@Sendable () async -> DirectOutcome], within budget: Duration) async -> DirectOutcome {
        guard !attempts.isEmpty else { return .unreachable }
        return await withTaskGroup(of: DirectOutcome?.self) { group in
            for attempt in attempts {
                group.addTask { await attempt() }
            }
            group.addTask {
                try? await Task.sleep(for: budget)
                return nil  // 到点
            }
            var winner: DirectOutcome?
            var refused = false
            var punchFailure: PunchFailure?
            var settled = 0
            for await outcome in group {
                switch outcome {
                case nil:
                    group.cancelAll()
                case let .connected(pipe, _, _)?:
                    if winner == nil { winner = outcome } else { pipe.close() }
                    group.cancelAll()
                case .refused?:
                    refused = true
                    settled += 1
                case .unreachable?:
                    settled += 1
                case let .punchFailed(failure)?:
                    punchFailure = failure
                    settled += 1
                }
                if settled == attempts.count { group.cancelAll() }
            }
            if let winner { return winner }
            if refused { return .refused }
            return punchFailure.map(DirectOutcome.punchFailed) ?? .unreachable
        }
    }

    /// 被电脑认出来、但它不放行(4403 拒绝、4410 已撤销)。
    static func isRefusal(_ error: Error) -> Bool {
        guard let failure = error as? Failure else { return false }
        return failure == .denied || failure == .revoked
    }

    /// 直连的两条路一起起跑:局域网(`localBudget`)和打洞(`punchBudget`,登录着 Cloud 的才有)。
    private static func openDirect(link: Link, handshake: Handshake, urlSession: URLSession) async -> DirectOutcome {
        var attempts: [@Sendable () async -> DirectOutcome] = [
            { await openLocal(link: link, handshake: handshake, urlSession: urlSession) },
        ]
        if let relay = link.relay {
            attempts.append { await HolePunch.open(relay, handshake: handshake, within: punchBudget) }
        }
        return await race(attempts, within: punchBudget)
    }

    /// 局域网这条路:记下的地址和 Bonjour 现找到的一起试,谁先握上手用谁。
    private static func openLocal(link: Link, handshake: Handshake, urlSession: URLSession) async -> DirectOutcome {
        var attempts: [@Sendable () async -> DirectOutcome] = link.addresses.map { address in
            { await tryLocal(address, handshake: handshake, urlSession: urlSession) }
        }
        attempts.append {
            //: Bonjour 现找到的地址里,记下的那几个已经在试了;只试新的(换了 IP、或二维码里的地址过时了)。
            let fresh = await LocalDiscovery.find(publicKey: link.hostPublicKey, within: discoveryBudget)
                .filter { !link.addresses.contains($0) }
            return await race(fresh.map { address in { await tryLocal(address, handshake: handshake, urlSession: urlSession) } },
                              within: localBudget)
        }
        return await race(attempts, within: localBudget)
    }

    private static func tryLocal(_ address: String, handshake: Handshake, urlSession: URLSession) async -> DirectOutcome {
        guard let url = URL(string: "ws://\(address)\(localPath)") else { return .unreachable }
        let task = urlSession.webSocketTask(with: url)
        task.maximumMessageSize = Noise.maxMessage + 1024
        let pipe = WebSocketPipe(task: task)
        return await withTaskCancellationHandler {
            task.resume()
            do {
                return .connected(pipe, try await handshake.run(on: pipe, within: localBudget), .localNetwork)
            } catch {
                pipe.close()
                return isRefusal(error) ? .refused : .unreachable
            }
        } onCancel: {
            task.cancel(with: .goingAway, reason: nil)
        }
    }

    /// 中转这条路:接上 Cloud 的中转、等它说 ready,再握手。第一次连接要等电脑上点「允许」,期间报出配对码。
    private static func openRelay(_ relay: Link.Relay, handshake: Handshake, urlSession: URLSession,
                                  onPairing: (@Sendable (String) -> Void)?) async throws -> (any MessagePipe, Noise.Transport) {
        var request = URLRequest(url: CloudAccount.websocket(relay.cloud, "/remote/relay/\(relay.hostID)"))
        request.setValue("Bearer \(relay.deviceToken)", forHTTPHeaderField: "Authorization")
        let task = urlSession.webSocketTask(with: request)
        task.maximumMessageSize = Noise.maxMessage + 1024
        task.resume()
        let pipe = WebSocketPipe(task: task)
        do {
            guard case let .string(ready) = try await task.receive(), ready.contains("ready") else {
                throw Failure.protocolViolation
            }
            onPairing?(handshake.pairingCode)
            return (pipe, try await handshake.run(on: pipe, within: approvalTimeout))
        } catch {
            let failure = WebSocketPipe.failure(of: task, error)
            pipe.close()
            throw failure
        }
    }

    /// 两个泵:一个按顺序发出队列里的密文,一个收下来解开、交给对应的流。
    private func startPumps(_ pipe: any MessagePipe, generation: Int) {
        let (stream, continuation) = AsyncStream<Data>.makeStream()
        outbox = continuation
        Task { [weak self] in
            for await message in stream {
                do { try await pipe.send(message) } catch {
                    await self?.tearDown(error, generation: generation)
                    return
                }
            }
        }
        Task { [weak self] in
            while true {
                do {
                    try await self?.deliver(try await pipe.receive())
                } catch {
                    await self?.tearDown(error, generation: generation)
                    return
                }
            }
        }
    }

    /// 加密和入队在同一段同步代码里:Noise 的计数器按发出的顺序走,两条请求的帧交错加密会让对面解不开。
    private func enqueue(_ frames: [RemoteFrame]) throws {
        guard var transport, let outbox else { throw Failure.dropped }
        for frame in frames {
            outbox.yield(try transport.encrypt(frame.encoded()))
        }
        self.transport = transport
    }

    private func deliver(_ data: Data) throws {
        guard var transport else { return }
        let frame = try RemoteFrame.decode(try transport.decrypt(data))
        self.transport = transport
        switch frame.kind {
        case .responseHead:
            guard var one = pending[frame.stream], let waiting = one.head else { return }
            let head = try JSONDecoder().decode(RemoteResponseHead.self, from: frame.payload)
            one.head = nil
            pending[frame.stream] = one
            waiting.resume(returning: Response(status: head.status,
                                               headers: head.headers.compactMap { $0.count == 2 ? ($0[0], $0[1]) : nil },
                                               body: one.body))
        case .responseBody:
            pending[frame.stream]?.sink.yield(frame.payload)
        case .responseEnd:
            guard let done = pending.removeValue(forKey: frame.stream) else { return }
            done.head?.resume(returning: Response(status: 502, headers: [], body: done.body))
            done.sink.finish()
        case .reset:
            pending.removeValue(forKey: frame.stream)?.fail(Failure.dropped)
        default:
            throw Failure.protocolViolation
        }
    }

    /// 某一条连接的泵报错:只有它还是当前那条才拆。
    private func tearDown(_ failure: Error, generation: Int) {
        guard generation == self.generation else { return }
        tearDown(failure)
    }

    private func tearDown(_ failure: Error) {
        outbox?.finish()
        outbox = nil
        transport = nil
        pipe = nil
        via = nil
        let waiting = pending
        pending = [:]
        for (_, one) in waiting { one.fail(failure) }
    }

    static func receive(_ pipe: any MessagePipe, within limit: Duration) async throws -> Data {
        try await withThrowingTaskGroup(of: Data.self) { group in
            group.addTask { try await pipe.receive() }
            group.addTask {
                try await Task.sleep(for: limit)
                throw Failure.approvalTimedOut
            }
            defer { group.cancelAll() }
            return try await group.next()!
        }
    }
}
