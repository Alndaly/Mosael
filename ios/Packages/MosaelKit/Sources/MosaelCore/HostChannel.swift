import Foundation

/// 连到自己电脑的那条通道(ADR 0115 §4):Noise 端到端加密,一条通道上并发跑多条请求。路按顺序试,同一时刻只用一条:
///
/// 1. **局域网直连**:记下的地址(Cloud 目录 / 二维码给的)和 Bonjour 现找到的地址一起试,谁先握上手用谁,几秒内没有就放弃;
/// 2. **经 MosaelCloud 中转**:登录着 Cloud 的才有这条。第一次连接时电脑上要点一次「允许」,期间 `onPairing` 报出配对码。
///
/// - 断了(换网络、锁屏回来)不用管:下一条请求自己重连,重新选路 —— 回到家里的 Wi‑Fi 就又是直连;
/// - Cloud 只转发加密后的字节。主机那头把请求交给本机后端,身份是这条通道的远程会话 —— 手机上没有任何 bearer 令牌。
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

    /// 此刻走的是哪条路(「我的」页上写给人看)。
    public enum Via: Sendable, Equatable {
        case localNetwork
        case relay
    }

    public struct Response: Sendable {
        public let status: Int
        public let headers: [(String, String)]
        public let body: Data
    }

    /// 通道断开的原因:关闭码和 Cloud、主机两头同一套(cloud/remote/hub.py、domain/remote_access/channel.py)。
    public enum Failure: LocalizedError, Equatable {
        case denied, approvalTimedOut, hostOffline, quotaExceeded, revoked, signedOut, protocolViolation, dropped
        /// 只能局域网连(扫码加的、没登录 Cloud),而这会儿不在同一个网里。
        case notOnLocalNetwork
        /// 局域网里找到了电脑,但它不认这部手机(二维码过期 / 用过了,或这部手机已被撤销),又没有中转可退。
        case notRecognized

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
            }
        }
    }

    /// 等电脑上点「允许」最多等这么久(主机那头是两分钟,这里多留一点给网络)。
    static let approvalTimeout: Duration = .seconds(150)
    /// 局域网这条路一共试这么久;局域网里从不等「允许」,握手是即时的,几秒还没成就是不在同一个网里。
    static let localBudget: Duration = .seconds(3)
    /// Bonjour 找主机最多找这么久(要留出握手的时间)。
    static let discoveryBudget: Duration = .milliseconds(1800)
    /// 主机局域网口上的路径。
    static let localPath = "/remote"

    public let link: Link
    private let urlSession: URLSession
    private var socket: URLSessionWebSocketTask?
    private var transport: Noise.Transport?
    private var connecting: Task<Void, Error>?
    private var outbox: AsyncStream<Data>.Continuation?
    private var nextStream: UInt32 = 1
    private var pending: [UInt32: Pending] = [:]
    public private(set) var via: Via?

    private struct Pending {
        let continuation: CheckedContinuation<Response, Error>
        var head: RemoteResponseHead?
        var body = Data()
    }

    public init(link: Link, urlSession: URLSession = .shared) {
        self.link = link
        self.urlSession = urlSession
    }

    // MARK: - 请求

    public func send(method: String, path: String, headers: [(String, String)], body: Data?) async throws -> Response {
        try await connect()
        let stream = nextStream
        nextStream += 1
        return try await withCheckedThrowingContinuation { continuation in
            pending[stream] = Pending(continuation: continuation)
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
                pending.removeValue(forKey: stream)?.continuation.resume(throwing: error)
            }
        }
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
        socket?.cancel(with: .normalClosure, reason: nil)
        tearDown(Failure.dropped)
    }

    // MARK: - 选路与握手

    private func open(pairSecret: String?, onPairing: (@Sendable (String) -> Void)?) async throws {
        guard let hostKey = Data(base64URL: link.hostPublicKey) else { throw Failure.protocolViolation }
        let handshake = Handshake(deviceKey: Noise.KeyPair(privateKey: link.devicePrivateKey), hostKey: hostKey,
                                  hello: Hello(name: link.deviceName, pair: pairSecret))
        let local = await Self.openLocal(link: link, handshake: handshake, urlSession: urlSession)
        if case let .connected(socket, transport) = local {
            established(socket, transport, via: .localNetwork)
            return
        }
        //: 局域网里电脑不认这把公钥:经 Cloud 选中的电脑第一次连接正是这样(局域网里从不弹「允许」),退到中转去问;
        //: 没有中转的(扫码加的),就是二维码失效或已被撤销。
        guard let relay = link.relay else {
            throw local == .refused ? Failure.notRecognized : Failure.notOnLocalNetwork
        }
        let (task, transport) = try await Self.openRelay(relay, handshake: handshake, urlSession: urlSession, onPairing: onPairing)
        established(task, transport, via: .relay)
    }

    private func established(_ task: URLSessionWebSocketTask, _ transport: Noise.Transport, via: Via) {
        socket = task
        self.transport = transport
        self.via = via
        startPumps(task)
    }

    /// 握手要的几样:两把公钥,和第一条消息里加密带过去的 `Hello`。
    struct Handshake: Sendable {
        let deviceKey: Noise.KeyPair
        let hostKey: Data
        let hello: Hello

        var pairingCode: String { Noise.pairingCode(host: hostKey, device: deviceKey.publicKey) }

        /// 发第一条、收第二条,回握完的那一对。每次尝试现生成临时密钥(`Initiator` 自己做)。
        func run(on task: URLSessionWebSocketTask, within limit: Duration) async throws -> Noise.Transport {
            var initiator = Noise.Initiator(local: deviceKey, remoteStatic: hostKey)
            try await task.send(.data(try initiator.writeMessage(try JSONEncoder().encode(hello))))
            let reply = try await HostChannel.receiveData(task, within: limit)
            return try initiator.readMessage(reply).transport
        }
    }

    /// 握手第一条消息里加密带过去的:这部手机的名字;扫码添加的第一次还有二维码里的口令。
    struct Hello: Encodable, Sendable {
        let name: String
        let pair: String?
    }

    /// 一次局域网尝试的结果。
    private enum LocalAttempt: Sendable {
        case connected(URLSessionWebSocketTask, Noise.Transport)
        /// 连到了电脑,但它不认这把公钥(4403 / 4410)。
        case refused
        case failed
        case outOfTime

        var isRefused: Bool {
            if case .refused = self { true } else { false }
        }
    }

    /// 局域网这条路的结论。
    private enum LocalOutcome: Sendable, Equatable {
        case connected(URLSessionWebSocketTask, Noise.Transport)
        case refused
        case unreachable

        static func == (lhs: LocalOutcome, rhs: LocalOutcome) -> Bool {
            switch (lhs, rhs) {
            case (.refused, .refused), (.unreachable, .unreachable): true
            case let (.connected(a, _), .connected(b, _)): a === b
            default: false
            }
        }
    }

    /// 局域网这条路:记下的地址和 Bonjour 现找到的一起试,谁先握上手用谁;`localBudget` 内都不成就是连不上(或被拒)。
    /// 输掉的尝试被取消,各自关掉自己的连接。
    private static func openLocal(link: Link, handshake: Handshake, urlSession: URLSession) async -> LocalOutcome {
        await withTaskGroup(of: LocalAttempt.self) { group in
            for address in link.addresses {
                group.addTask { await tryLocal(address, handshake: handshake, urlSession: urlSession) }
            }
            group.addTask {
                //: Bonjour 现找到的地址里,记下的那几个已经在试了;只试新的(换了 IP、或二维码里的地址过时了)。
                let fresh = await LocalDiscovery.find(publicKey: link.hostPublicKey, within: discoveryBudget)
                    .filter { !link.addresses.contains($0) }
                return await firstLocal(fresh, handshake: handshake, urlSession: urlSession)
            }
            group.addTask {
                try? await Task.sleep(for: localBudget)
                return .outOfTime
            }
            let attempts = link.addresses.count + 1
            var settled = 0
            var refused = false
            var winner: LocalOutcome?
            for await outcome in group {
                switch outcome {
                case let .connected(socket, transport):
                    if winner == nil { winner = .connected(socket, transport) } else { socket.cancel(with: .normalClosure, reason: nil) }
                    group.cancelAll()
                case .refused, .failed:
                    refused = refused || outcome.isRefused
                    settled += 1
                    if settled == attempts { group.cancelAll() }
                case .outOfTime:
                    group.cancelAll()
                }
            }
            return winner ?? (refused ? .refused : .unreachable)
        }
    }

    /// 几个地址一起试,第一个握上手的赢,其余取消。
    private static func firstLocal(_ addresses: [String], handshake: Handshake, urlSession: URLSession) async -> LocalAttempt {
        guard !addresses.isEmpty else { return .failed }
        return await withTaskGroup(of: LocalAttempt.self) { group in
            for address in addresses {
                group.addTask { await tryLocal(address, handshake: handshake, urlSession: urlSession) }
            }
            var winner = LocalAttempt.failed
            for await outcome in group {
                guard case let .connected(socket, _) = outcome else {
                    if outcome.isRefused, case .failed = winner { winner = .refused }
                    continue
                }
                if case .connected = winner { socket.cancel(with: .normalClosure, reason: nil) } else { winner = outcome }
                group.cancelAll()
            }
            return winner
        }
    }

    private static func tryLocal(_ address: String, handshake: Handshake, urlSession: URLSession) async -> LocalAttempt {
        guard let url = URL(string: "ws://\(address)\(localPath)") else { return .failed }
        let task = urlSession.webSocketTask(with: url)
        task.maximumMessageSize = Noise.maxMessage + 1024
        return await withTaskCancellationHandler {
            task.resume()
            do {
                return .connected(task, try await handshake.run(on: task, within: localBudget))
            } catch {
                let refused = [4403, 4410].contains(task.closeCode.rawValue)
                task.cancel(with: .normalClosure, reason: nil)
                return refused ? .refused : .failed
            }
        } onCancel: {
            task.cancel(with: .goingAway, reason: nil)
        }
    }

    /// 中转这条路:接上 Cloud 的中转、等它说 ready,再握手。第一次连接要等电脑上点「允许」,期间报出配对码。
    private static func openRelay(_ relay: Link.Relay, handshake: Handshake, urlSession: URLSession,
                                  onPairing: (@Sendable (String) -> Void)?) async throws -> (URLSessionWebSocketTask, Noise.Transport) {
        var request = URLRequest(url: CloudAccount.websocket(relay.cloud, "/remote/relay/\(relay.hostID)"))
        request.setValue("Bearer \(relay.deviceToken)", forHTTPHeaderField: "Authorization")
        let task = urlSession.webSocketTask(with: request)
        task.maximumMessageSize = Noise.maxMessage + 1024
        task.resume()
        do {
            guard case let .string(ready) = try await task.receive(), ready.contains("ready") else {
                throw Failure.protocolViolation
            }
            onPairing?(handshake.pairingCode)
            return (task, try await handshake.run(on: task, within: approvalTimeout))
        } catch {
            let failure = failure(of: task, error)
            task.cancel(with: .normalClosure, reason: nil)
            throw failure
        }
    }

    /// 两个泵:一个按顺序发出队列里的密文,一个收下来解开、交给对应的流。
    private func startPumps(_ task: URLSessionWebSocketTask) {
        let (stream, continuation) = AsyncStream<Data>.makeStream()
        outbox = continuation
        Task { [weak self] in
            for await message in stream {
                do { try await task.send(.data(message)) } catch {
                    await self?.tearDown(Self.failure(of: task, error))
                    return
                }
            }
        }
        Task { [weak self] in
            while true {
                do {
                    let message = try await task.receive()
                    guard case let .data(data) = message else { continue }
                    try await self?.deliver(data)
                } catch {
                    await self?.tearDown(Self.failure(of: task, error))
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
            pending[frame.stream]?.head = try JSONDecoder().decode(RemoteResponseHead.self, from: frame.payload)
        case .responseBody:
            pending[frame.stream]?.body.append(frame.payload)
        case .responseEnd:
            guard let done = pending.removeValue(forKey: frame.stream) else { return }
            let head = done.head ?? RemoteResponseHead(status: 502, headers: [])
            done.continuation.resume(returning: Response(status: head.status,
                                                         headers: head.headers.compactMap { $0.count == 2 ? ($0[0], $0[1]) : nil },
                                                         body: done.body))
        case .reset:
            pending.removeValue(forKey: frame.stream)?.continuation.resume(throwing: Failure.dropped)
        default:
            throw Failure.protocolViolation
        }
    }

    private func tearDown(_ failure: Error) {
        outbox?.finish()
        outbox = nil
        transport = nil
        socket = nil
        via = nil
        let waiting = pending
        pending = [:]
        for (_, one) in waiting { one.continuation.resume(throwing: failure) }
    }

    static func receiveData(_ task: URLSessionWebSocketTask, within limit: Duration) async throws -> Data {
        try await withThrowingTaskGroup(of: Data.self) { group in
            group.addTask {
                guard case let .data(data) = try await task.receive() else { throw Failure.protocolViolation }
                return data
            }
            group.addTask {
                try await Task.sleep(for: limit)
                throw Failure.approvalTimedOut
            }
            defer { group.cancelAll() }
            return try await group.next()!
        }
    }

    private static func failure(of task: URLSessionWebSocketTask, _ error: Error) -> Error {
        if error is Failure { return error }
        let code = task.closeCode.rawValue
        return code != 0 ? Failure(closeCode: code) : Failure.dropped
    }
}

extension Data {
    /// base64url(无填充)→ 字节。
    init?(base64URL text: String) {
        var base64 = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        base64 += String(repeating: "=", count: (4 - base64.count % 4) % 4)
        self.init(base64Encoded: base64)
    }
}
