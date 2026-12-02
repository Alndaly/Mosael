import Foundation

/// 连到自己电脑的那条通道(ADR 0115 §4):经 MosaelCloud 中转、Noise 端到端加密,一条通道上并发跑多条请求。
///
/// - 第一次连接时电脑上要点一次「允许」:握手的第二条消息要等那一下,期间 `onPairing` 报出两端都显示的配对码;
/// - 断了(换网络、锁屏回来)不用管:下一条请求自己重连,公钥已经被允许过,不会再问;
/// - Cloud 只转发加密后的字节。主机那头把请求交给本机后端,身份是这条通道的远程会话 —— 手机上没有任何 bearer 令牌。
public actor HostChannel {
    /// 记住的那台电脑:经哪个 Cloud、用哪枚设备令牌、主机是谁、它的公钥、这部手机自己的私钥。随会话存 Keychain。
    public struct Link: Codable, Sendable, Equatable {
        public let cloud: ServerAddress
        public let deviceToken: String
        public let hostID: String
        public let hostName: String
        public let hostPublicKey: String
        public let devicePrivateKey: Data

        public init(cloud: ServerAddress, deviceToken: String, host: RemoteHost, deviceKey: Noise.KeyPair) {
            self.cloud = cloud
            self.deviceToken = deviceToken
            self.hostID = host.id
            self.hostName = host.name
            self.hostPublicKey = host.publicKey
            self.devicePrivateKey = deviceKey.privateKey
        }
    }

    public struct Response: Sendable {
        public let status: Int
        public let headers: [(String, String)]
        public let body: Data
    }

    /// 通道断开的原因:关闭码和 Cloud、主机两头同一套(cloud/remote/hub.py、domain/remote_access/channel.py)。
    public enum Failure: LocalizedError, Equatable {
        case denied, approvalTimedOut, hostOffline, quotaExceeded, revoked, signedOut, protocolViolation, dropped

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
            }
        }
    }

    /// 等电脑上点「允许」最多等这么久(主机那头是两分钟,这里多留一点给网络)。
    static let approvalTimeout: Duration = .seconds(150)

    public let link: Link
    private let urlSession: URLSession
    private var socket: URLSessionWebSocketTask?
    private var transport: Noise.Transport?
    private var connecting: Task<Void, Error>?
    private var outbox: AsyncStream<Data>.Continuation?
    private var nextStream: UInt32 = 1
    private var pending: [UInt32: Pending] = [:]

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

    /// 连上(已连着就直接回)。第一次连接时 `onPairing` 报出配对码,电脑上点了「允许」才返回。
    public func connect(onPairing: (@Sendable (String) -> Void)? = nil) async throws {
        if transport != nil { return }
        if let connecting { return try await connecting.value }
        let attempt = Task { try await open(onPairing: onPairing) }
        connecting = attempt
        defer { connecting = nil }
        try await attempt.value
    }

    public func close() {
        socket?.cancel(with: .normalClosure, reason: nil)
        tearDown(Failure.dropped)
    }

    // MARK: - 连接与握手

    private func open(onPairing: (@Sendable (String) -> Void)?) async throws {
        var request = URLRequest(url: CloudAccount.websocket(link.cloud, "/remote/relay/\(link.hostID)"))
        request.setValue("Bearer \(link.deviceToken)", forHTTPHeaderField: "Authorization")
        let task = urlSession.webSocketTask(with: request)
        task.maximumMessageSize = Noise.maxMessage + 1024
        task.resume()
        socket = task
        do {
            guard case let .string(ready) = try await task.receive(), ready.contains("ready") else {
                throw Failure.protocolViolation
            }
            guard let hostKey = Data(base64URL: link.hostPublicKey) else { throw Failure.protocolViolation }
            let deviceKey = Noise.KeyPair(privateKey: link.devicePrivateKey)
            onPairing?(Noise.pairingCode(host: hostKey, device: deviceKey.publicKey))
            var initiator = Noise.Initiator(local: deviceKey, remoteStatic: hostKey)
            try await task.send(.data(try initiator.writeMessage()))
            let reply = try await Self.receiveData(task, within: Self.approvalTimeout)
            transport = try initiator.readMessage(reply).transport
        } catch {
            let failure = Self.failure(of: task, error)
            task.cancel(with: .normalClosure, reason: nil)
            socket = nil
            throw failure
        }
        startPumps(task)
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
        let waiting = pending
        pending = [:]
        for (_, one) in waiting { one.continuation.resume(throwing: failure) }
    }

    private static func receiveData(_ task: URLSessionWebSocketTask, within limit: Duration) async throws -> Data {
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
