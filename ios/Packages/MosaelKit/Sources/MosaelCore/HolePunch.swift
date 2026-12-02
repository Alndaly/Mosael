import Darwin
import Foundation
import Network

/// 打洞直连那条路(ADR 0115 第 5 步):不在同一个网里时,经 Cloud 交换一次地址,打通一个 UDP 洞,在上面跑 QUIC。
///
/// 1. 问 Cloud 去哪儿问 STUN(`GET /remote/traversal`;没开打洞就到此为止);
/// 2. 从一个本地 UDP 口问 STUN:外面看这个口是哪个地址。**之后的 QUIC 都从这同一个口出去**(`localEndpointReuseAllowed`)——
///    NAT 给这个口开的映射才是报给电脑的那个地址;
/// 3. `POST /remote/punch/{host}` 递上自己的候选、带回电脑的;电脑那头随即朝这些候选发打洞包,在它的 NAT 上开门;
/// 4. 朝电脑的每个候选各起一条 QUIC,谁先握上手用谁。QUIC 的 Initial 重发在这边的 NAT 上开门。
///
/// 里面跑的和别的路完全同一套:Noise 握手、分帧、多路复用。QUIC 的证书不验 —— 电脑是谁由 Noise 认。
/// 收发用 `NWConnection`(`requiredLocalEndpoint` + 复用),不用 iOS 26 的 `NetworkConnection`:见 `NWConnection+Async`。
/// 打不穿(对称 NAT、UDP 被拦)就是 `.unreachable`,`HostChannel` 去走中转。
enum HolePunch {
    static let alpn = "mosael-remote/1"
    /// 问 STUN 最多等这么久(分两次发,丢一个包还有第二次)。
    static let stunBudget: Duration = .milliseconds(800)
    static let idleTimeoutMilliseconds = 60_000
    /// NAT 映射通常一两分钟就过期:隔一会儿发个保活。
    static let keepAliveSeconds = 15
    static let maxCandidates = 8

    /// 试一次;`budget` 管整个过程。
    static func open(_ relay: HostChannel.Link.Relay, handshake: HostChannel.Handshake,
                     within budget: Duration) async -> HostChannel.DirectOutcome {
        guard let stun = try? await CloudAccount.stunAddress(cloud: relay.cloud, deviceToken: relay.deviceToken),
              let stunEndpoint = endpoint(stun) else { return .unreachable }
        let udp = NWParameters.udp
        udp.allowLocalEndpointReuse = true
        let probe = NWConnection(to: stunEndpoint, using: udp)
        defer { probe.cancel() }  // 撑到这里:QUIC 已经起来(或都失败了),这个口不用再替它占着
        guard (try? await probe.ready()) != nil, let localPort = probe.localPort else { return .unreachable }
        let reflexive = await ask(probe)
        let mine = ([reflexive].compactMap(\.self) + localAddresses().map { "\($0):\(localPort.rawValue)" })
        guard let theirs = try? await CloudAccount.punch(cloud: relay.cloud, deviceToken: relay.deviceToken,
                                                         hostID: relay.hostID, candidates: Array(mine.prefix(maxCandidates))),
              !theirs.isEmpty else { return .unreachable }
        let attempts = theirs.prefix(maxCandidates).compactMap(endpoint).map { target in
            { @Sendable in await attempt(target, from: localPort, handshake: handshake, within: budget) }
        }
        return await HostChannel.race(attempts, within: budget)
    }

    /// 从 `probe` 的本地口问一次 STUN,回外面看到的 `ip:端口`;问不到回 nil(只报本机地址)。
    static func ask(_ probe: NWConnection) async -> String? {
        let (transaction, request) = Stun.bindingRequest()
        for _ in 0..<2 {
            guard (try? await probe.send(request)) != nil else { return nil }
            let deadline = ContinuousClock.now + stunBudget / 2
            while ContinuousClock.now < deadline {
                guard let reply = await probe.receiveDatagram(within: deadline - ContinuousClock.now) else { break }
                if let address = Stun.mappedAddress(in: reply, transaction: transaction) { return address }
            }
        }
        return nil
    }

    private static func attempt(_ target: NWEndpoint, from localPort: NWEndpoint.Port, handshake: HostChannel.Handshake,
                                within budget: Duration) async -> HostChannel.DirectOutcome {
        let options = NWProtocolQUIC.Options(alpn: [alpn])
        options.idleTimeout = idleTimeoutMilliseconds
        sec_protocol_options_set_verify_block(options.securityProtocolOptions, { _, _, accept in accept(true) }, .global())
        let parameters = NWParameters(quic: options)
        parameters.requiredLocalEndpoint = .hostPort(host: .ipv4(.any), port: localPort)
        parameters.allowLocalEndpointReuse = true
        let connection = NWConnection(to: target, using: parameters)
        do { try await connection.ready() } catch {
            connection.cancel()
            return .unreachable
        }
        (connection.metadata(definition: NWProtocolQUIC.definition) as? NWProtocolQUIC.Metadata)?.keepAlive = .seconds(keepAliveSeconds)
        let pipe = QUICPipe(connection: connection)
        do {
            return .connected(pipe, try await handshake.run(on: pipe, within: budget), .direct)
        } catch {
            pipe.close()
            return HostChannel.isRefusal(error) ? .refused : .unreachable
        }
    }

    /// `ip:端口` → 端点;形状不对回 nil。
    static func endpoint(_ text: String) -> NWEndpoint? {
        guard let colon = text.lastIndex(of: ":"), let port = UInt16(text[text.index(after: colon)...]),
              let nwPort = NWEndpoint.Port(rawValue: port) else { return nil }
        let host = String(text[..<colon])
        guard !host.isEmpty else { return nil }
        return .hostPort(host: NWEndpoint.Host(host), port: nwPort)
    }

    /// 本机的 IPv4(去掉回环、链路本地):和电脑碰巧在同一个网、Bonjour 又不通时,它们比公网地址近。
    static func localAddresses() -> [String] {
        var head: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&head) == 0, let first = head else { return [] }
        defer { freeifaddrs(head) }
        var found: [String] = []
        for entry in sequence(first: first, next: { $0.pointee.ifa_next }) {
            let flags = Int32(entry.pointee.ifa_flags)
            guard let address = entry.pointee.ifa_addr, address.pointee.sa_family == UInt8(AF_INET),
                  flags & IFF_UP != 0, flags & IFF_LOOPBACK == 0 else { continue }
            let ip = address.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { UInt32(bigEndian: $0.pointee.sin_addr.s_addr) }
            if ip >> 16 == 0xA9FE { continue }  // 169.254/16
            let text = "\(ip >> 24).\(ip >> 16 & 0xFF).\(ip >> 8 & 0xFF).\(ip & 0xFF)"
            if !found.contains(text) { found.append(text) }
        }
        return found
    }
}
