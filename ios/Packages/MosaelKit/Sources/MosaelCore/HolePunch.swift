import Darwin
import Foundation
import Network
import Synchronization

/// 打洞直连那条路(ADR 0115 第 5 步):不在同一个网里时,经 Cloud 交换一次地址,打通一个 UDP 洞,在上面跑 QUIC。
///
/// 1. 问 Cloud 去哪儿问 STUN(`GET /remote/traversal`;没开打洞就到此为止);
/// 2. 从一个本地 UDP 口问 STUN:外面看这个口是哪个地址。**之后的 QUIC 都从这同一个口出去**(`localEndpointReuseAllowed`)——
///    NAT 给这个口开的映射才是报给电脑的那个地址;
/// 3. `POST /remote/punch/{host}` 递上自己的候选、带回电脑的;电脑那头随即朝这些候选发打洞包,在它的 NAT 上开门;
/// 4. 朝电脑的每个候选各起一条 QUIC,谁先握上手用谁。QUIC 的 Initial 重发在这边的 NAT 上开门。
///
/// 候选有 IPv4 也有 IPv6(`[ip]:端口`):手机运营商的 IPv4 NAT 常是每连一个新目标换一个端口的那种,碰上家里只认端口的路由器就打不通;
/// 两头都有公网 IPv6 时中间没有地址转换,只有有状态防火墙,同样「先朝对面发一个包」就能开门。IPv6 和 IPv4 用同一个本地端口号。
///
/// **打洞只走物理网卡。** 手机上开着 Clash、Surge 这类「VPN」时,默认路由是它的 utun:UDP 被它在用户态接过去、
/// 换一个口再发(或者干脆不转 IPv6),报给电脑的地址和端口就和实际发出去的对不上,两头的 NAT / 防火墙谁也不给对方开门。
/// `prohibitedInterfaceTypes` 只挡绑定、不挡路由 —— 真机 trace 仍然写着「经 utun9」。所以这里取当前路径上的
/// 物理网卡(`.wifi` / `.cellular` / `.wiredEthernet`)并设成 `requiredInterface`,让 STUN 和 QUIC 都从它出去;
/// 隧道的地址(假 IP 段 198.18.x)也不报成候选。VPN 若强制接管全部流量,物理网卡上发不出去,这一路就是打不通,
/// 自动选路时照旧回到中转。
///
/// 里面跑的和别的路完全同一套:Noise 握手、分帧、多路复用。QUIC 的证书不验 —— 电脑是谁由 Noise 认。
/// 收发用 `NWConnection`(`requiredLocalEndpoint` + 复用),不用 iOS 26 的 `NetworkConnection`:见 `NWConnection+Async`。
/// 打不穿(对称 NAT、UDP 被拦)就是 `.punchFailed`,带着停在哪一步(`PunchFailure`):自动选路时 `HostChannel` 去走中转,
/// 「仅点对点直连」时原样告诉用户 —— 打不通多半是网络的事,说清卡在哪一步才知道该换什么。
enum HolePunch {
    static let alpn = "mosael-remote/1"
    /// 问 STUN 最多等这么久(分两次发,丢一个包还有第二次)。
    static let stunBudget: Duration = .milliseconds(800)
    static let idleTimeoutMilliseconds = 60_000
    /// NAT 映射通常一两分钟就过期:隔一会儿发个保活。
    static let keepAliveSeconds = 15
    static let maxCandidates = 8

    /// 当前承载默认路由的**物理**网卡。VPN 的 utun 也在 `availableInterfaces` 里,但它的 type 是 `.other`;
    /// 只靠 `prohibitedInterfaceTypes` 挡不住路由,必须把它设成 `requiredInterface`。
    static func physicalInterface() async -> NWInterface? {
        let monitor = NWPathMonitor()
        let queue = DispatchQueue(label: "com.mosael.punch.physical")
        let done = Mutex(false)
        return await withCheckedContinuation { continuation in
            monitor.pathUpdateHandler = { path in
                guard let physical = path.availableInterfaces.first(where: {
                    $0.type == .wifi || $0.type == .cellular || $0.type == .wiredEthernet
                }) else { return }
                let take = done.withLock { already -> Bool in
                    if already { return false }
                    already = true
                    return true
                }
                guard take else { return }
                continuation.resume(returning: physical)
                monitor.cancel()
            }
            monitor.start(queue: queue)
            //: 路径更新迟迟不来(例如刚切网)时别把整次打洞拖死:400ms 内拿不到就回 nil,交给中转。
            queue.asyncAfter(deadline: .now() + .milliseconds(400)) {
                let take = done.withLock { already -> Bool in
                    if already { return false }
                    already = true
                    return true
                }
                if take {
                    continuation.resume(returning: nil)
                    monitor.cancel()
                }
            }
        }
    }

    /// 把参数钉到这块物理网卡上;`prohibitedInterfaceTypes` 再挡一次 .other / .loopback。
    static func onPhysicalInterface(_ parameters: NWParameters, _ interface: NWInterface?) -> NWParameters {
        parameters.prohibitedInterfaceTypes = [.other, .loopback]
        parameters.requiredInterface = interface
        return parameters
    }

    /// 试一次;`budget` 管整个过程。没打通时回 `.punchFailed`,说清停在哪一步(到点也算,停在当时走到的那一步)。
    static func open(_ relay: HostChannel.Link.Relay, handshake: HostChannel.Handshake,
                     within budget: Duration) async -> HostChannel.DirectOutcome {
        let trace = PunchTrace()
        let outcome = await HostChannel.race([{ await run(relay, handshake: handshake, within: budget, trace: trace) }],
                                             within: budget)
        if case .unreachable = outcome { return .punchFailed(trace.timedOut()) }
        return outcome
    }

    /// 四步依次走(见类型注释);每一步失败都带上走到那里时知道的事:系统报的错、两头各报了哪些地址。
    private static func run(_ relay: HostChannel.Link.Relay, handshake: HostChannel.Handshake,
                            within budget: Duration, trace: PunchTrace) async -> HostChannel.DirectOutcome {
        trace.enter(.askCloud)
        let stun: String
        do {
            guard let address = try await CloudAccount.stunAddress(cloud: relay.cloud, deviceToken: relay.deviceToken) else {
                return .punchFailed(trace.fail(String(localized: "Cloud 没有开打洞", bundle: .module)))
            }
            stun = address
        } catch {
            return .punchFailed(trace.fail(error.localizedDescription))
        }
        guard let stunEndpoint = endpoint(stun) else {
            return .punchFailed(trace.fail(String(localized: "Cloud 给的 STUN 地址看不懂:\(stun)", bundle: .module)))
        }

        guard let physical = await physicalInterface() else {
            return .punchFailed(trace.fail(String(localized: "没有可用的物理网卡:流量可能全被 VPN 接管", bundle: .module)))
        }
        trace.enter(.openSocket)
        let udp = onPhysicalInterface(NWParameters.udp, physical)
        udp.allowLocalEndpointReuse = true
        let probe = NWConnection(to: stunEndpoint, using: udp)
        defer { probe.cancel() }  // 中途失败时也放掉;走到起 QUIC 之前会先放(见下)
        do {
            try await probe.ready()
        } catch {
            return .punchFailed(trace.fail(error.localizedDescription))
        }
        guard let localPort = probe.localPort else {
            return .punchFailed(trace.fail(String(localized: "系统没有给出本地端口", bundle: .module)))
        }
        let reflexive = await ask(probe)
        let addresses = LocalAddresses.current()
        //: 按「从外面最可能连得进来」排:STUN 问出的 IPv4 公网地址、公网 IPv6(同一个端口号)、本机 IPv4。
        let mine = [reflexive].compactMap(\.self)
            + addresses.globalIPv6.map { "[\($0)]:\(localPort.rawValue)" }
            + addresses.ipv4.map { "\($0):\(localPort.rawValue)" }
        let phone = phoneSummary(reflexive: reflexive, addresses: addresses)

        trace.enter(.exchange, known: phone)
        let theirs: [String]
        do {
            theirs = try await CloudAccount.punch(cloud: relay.cloud, deviceToken: relay.deviceToken,
                                                  hostID: relay.hostID, candidates: Array(mine.prefix(maxCandidates)))
        } catch {
            return .punchFailed(trace.fail(error.localizedDescription))
        }
        guard !theirs.isEmpty else {
            return .punchFailed(trace.fail(String(localized: "电脑没有交回地址", bundle: .module)))
        }

        trace.enter(.connect, known: phone + " · " + String(localized: "电脑地址 \(theirs.joined(separator: ", "))", bundle: .module))
        //: 问 STUN 的口先放掉:它占着,QUIC 绑不上同一个口(实测 EADDRINUSE)。NAT 的映射不跟着套接字走,放掉也还在。
        probe.cancel()
        let attempts = firstOfEachFamily(theirs.prefix(maxCandidates).compactMap(endpoint)).map { target in
            { @Sendable in
                await attempt(target, from: localPort, on: physical, handshake: handshake, within: budget, trace: trace)
            }
        }
        let outcome = await HostChannel.race(attempts, within: budget)
        if case .unreachable = outcome {
            return .punchFailed(trace.fail(String(localized: "这些地址都没握上手", bundle: .module)))
        }
        return outcome
    }

    /// 每个地址族只连电脑排在最前的那一个。一个本地口上只起得来一条 QUIC 连接(同时起第二条,系统回 EADDRINUSE),
    /// 而打洞要求从报出去的那个口出去 —— 所以同一族里只能挑一个。电脑已经按「最可能连得进来」排好了:
    /// IPv4 是 STUN 问出的公网地址,IPv6 是它朝手机发打洞包的那个源地址(防火墙只在它上面开门)。
    static func firstOfEachFamily(_ targets: [NWEndpoint]) -> [NWEndpoint] {
        let firstIPv6 = targets.first { if case .hostPort(.ipv6, _) = $0 { true } else { false } }
        let firstIPv4 = targets.first { if case .hostPort(.ipv6, _) = $0 { false } else { true } }
        return [firstIPv6, firstIPv4].compactMap(\.self)
    }

    /// 手机这头报出去的地址,一句话:IPv4 公网地址问到没有、有没有公网 IPv6、本机 IPv4 是哪些。
    private static func phoneSummary(reflexive: String?, addresses: LocalAddresses) -> String {
        let outside = reflexive.map { String(localized: "手机公网地址 \($0)", bundle: .module) }
            ?? String(localized: "问不到手机的公网地址", bundle: .module)
        let ipv6 = addresses.globalIPv6.isEmpty
            ? String(localized: "手机没有公网 IPv6", bundle: .module)
            : String(localized: "手机 IPv6 \(addresses.globalIPv6.joined(separator: ", "))", bundle: .module)
        let ipv4 = addresses.ipv4.isEmpty
            ? String(localized: "手机没有 IPv4 地址", bundle: .module)
            : String(localized: "手机 IPv4 \(addresses.ipv4.joined(separator: ", "))", bundle: .module)
        return [outside, ipv6, ipv4].joined(separator: " · ")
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

    private static func attempt(_ target: NWEndpoint, from localPort: NWEndpoint.Port, on interface: NWInterface,
                                handshake: HostChannel.Handshake, within budget: Duration,
                                trace: PunchTrace) async -> HostChannel.DirectOutcome {
        let options = NWProtocolQUIC.Options(alpn: [alpn])
        options.idleTimeout = idleTimeoutMilliseconds
        sec_protocol_options_set_verify_block(options.securityProtocolOptions, { _, _, accept in accept(true) }, .global())
        let parameters = onPhysicalInterface(NWParameters(quic: options), interface)
        //: 和报出去的候选同一个端口号:IPv4 走 STUN 问过的那个口(NAT 映射就是给它开的),IPv6 在同号的口上发(电脑朝这个号打过洞)。
        let anyAddress: NWEndpoint.Host = if case .hostPort(.ipv6, _) = target { .ipv6(.any) } else { .ipv4(.any) }
        parameters.requiredLocalEndpoint = .hostPort(host: anyAddress, port: localPort)
        parameters.allowLocalEndpointReuse = true
        let connection = NWConnection(to: target, using: parameters)
        let name = describe(target)
        let started = ContinuousClock.now
        do {
            try await connection.ready { [weak connection] state in
                guard let status = status(of: state, path: connection?.currentPath, after: ContinuousClock.now - started)
                else { return }
                trace.note(name, status)
            }
        } catch {
            connection.cancel()
            return .unreachable
        }
        (connection.metadata(definition: NWProtocolQUIC.definition) as? NWProtocolQUIC.Metadata)?.keepAlive = .seconds(keepAliveSeconds)
        let pipe = QUICPipe(connection: connection)
        do {
            return .connected(pipe, try await handshake.run(on: pipe, within: budget), .direct)
        } catch {
            let elapsed = seconds(ContinuousClock.now - started)
            trace.note(name, String(localized: "\(elapsed) QUIC 通了,Noise 握手失败:\(error.localizedDescription)", bundle: .module))
            pipe.close()
            return HostChannel.isRefusal(error) ? .refused : .unreachable
        }
    }

    /// 一路连接的一次状态变化,写成一句:几秒时、到了哪个状态、从哪个本地地址经哪块网卡出去。
    /// 取消不记(那是总时限到了被掐断,留着之前那一句才看得出它停在哪)。
    private static func status(of state: NWConnection.State, path: NWPath?, after elapsed: Duration) -> String? {
        let when = seconds(elapsed)
        let local = path?.localEndpoint.map(describe) ?? "?"
        let interface = path?.availableInterfaces.first?.name ?? "?"
        return switch state {
        case .preparing: String(localized: "\(when) 发起,本地 \(local) 经 \(interface)", bundle: .module)
        case let .waiting(error):
            String(localized: "\(when) 系统不让发:\(error.localizedDescription),本地 \(local) 经 \(interface)", bundle: .module)
        case let .failed(error):
            String(localized: "\(when) 失败:\(error.localizedDescription),本地 \(local) 经 \(interface)", bundle: .module)
        case .ready: String(localized: "\(when) QUIC 通了,本地 \(local) 经 \(interface)", bundle: .module)
        case .setup, .cancelled: nil
        @unknown default: nil
        }
    }

    /// 端点写成和候选地址同一种样子:IPv4 `ip:端口`,IPv6 `[ip]:端口`。
    static func describe(_ endpoint: NWEndpoint) -> String {
        guard case let .hostPort(host, port) = endpoint else { return "\(endpoint)" }
        return switch host {
        case let .ipv6(address): "[\(address)]:\(port)"
        default: "\(host):\(port)"
        }
    }

    private static func seconds(_ duration: Duration) -> String {
        duration.formatted(.units(allowed: [.seconds], width: .narrow, fractionalPart: .show(length: 1)))
    }

    /// 候选地址 → 端点;形状不对回 nil。IPv4 写 `ip:端口`,IPv6 写 `[ip]:端口`(和电脑、Cloud 同一种写法)。
    static func endpoint(_ text: String) -> NWEndpoint? {
        guard let colon = text.lastIndex(of: ":"), let port = UInt16(text[text.index(after: colon)...]),
              let nwPort = NWEndpoint.Port(rawValue: port) else { return nil }
        var host = Substring(text[..<colon])
        if host.hasPrefix("["), host.hasSuffix("]") {
            host = host.dropFirst().dropLast()
            guard let ipv6 = IPv6Address(String(host)) else { return nil }
            return .hostPort(host: .ipv6(ipv6), port: nwPort)
        }
        guard !host.isEmpty, !host.contains(":") else { return nil }
        return .hostPort(host: NWEndpoint.Host(String(host)), port: nwPort)
    }
}

/// 手机此刻的地址:报给电脑当候选,也写进失败原因里。只看物理网卡:隧道网卡上的地址(VPN 的假 IP 段等)从外面连不进来。
struct LocalAddresses: Equatable {
    /// 本机 IPv4(去掉回环、链路本地):和电脑碰巧在同一个网、Bonjour 又不通时,它们比公网地址近。
    /// 纯 IPv6 的蜂窝网上这里是系统做 464XLAT 用的 192.0.0.x。
    var ipv4: [String]
    /// 公网 IPv6(2000::/3;链路本地、ULA 不算)。手机运营商的 IPv4 NAT 打不穿时走它:两头之间没有地址转换。
    var globalIPv6: [String]

    /// 公网 IPv6 最多报几个:iOS 一张网卡上常挂着固定的和几个轮换的临时地址,发包时系统挑其中一个。
    static let maxIPv6 = 3

    static func current() -> LocalAddresses {
        var head: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&head) == 0, let first = head else { return LocalAddresses(ipv4: [], globalIPv6: []) }
        defer { freeifaddrs(head) }
        var found = LocalAddresses(ipv4: [], globalIPv6: [])
        for entry in sequence(first: first, next: { $0.pointee.ifa_next }) {
            let flags = Int32(entry.pointee.ifa_flags)
            guard let address = entry.pointee.ifa_addr, flags & IFF_UP != 0, flags & IFF_LOOPBACK == 0,
                  !isTunnel(String(cString: entry.pointee.ifa_name)) else { continue }
            switch Int32(address.pointee.sa_family) {
            case AF_INET:
                let ip = address.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { UInt32(bigEndian: $0.pointee.sin_addr.s_addr) }
                guard isUsableIPv4(ip) else { continue }
                let text = "\(ip >> 24).\(ip >> 16 & 0xFF).\(ip >> 8 & 0xFF).\(ip & 0xFF)"
                if !found.ipv4.contains(text) { found.ipv4.append(text) }
            case AF_INET6:
                let bytes = address.withMemoryRebound(to: sockaddr_in6.self, capacity: 1) {
                    withUnsafeBytes(of: $0.pointee.sin6_addr) { Data($0) }
                }
                guard let ipv6 = IPv6Address(bytes), isGlobalUnicast(bytes) else { continue }
                let text = "\(ipv6)"
                if !found.globalIPv6.contains(text), found.globalIPv6.count < maxIPv6 { found.globalIPv6.append(text) }
            default:
                continue
            }
        }
        return found
    }

    /// VPN / 代理的隧道网卡:utun(Clash、Surge、系统 VPN、iCloud 专用代理)、ipsec、ppp。打洞绕开它们(见 `HolePunch`)。
    static func isTunnel(_ interfaceName: String) -> Bool {
        ["utun", "ipsec", "ppp"].contains { interfaceName.hasPrefix($0) }
    }

    /// 能报给电脑的 IPv4:169.254/16 是链路本地;198.18/15 是 Clash / Surge 的假 IP 段。
    static func isUsableIPv4(_ ip: UInt32) -> Bool {
        if ip >> 16 == 0xA9FE { return false }
        if ip >> 24 == 198, (ip >> 16) & 0xFF == 18 || (ip >> 16) & 0xFF == 19 { return false }
        return true
    }

    /// 2000::/3:全球单播。链路本地(fe80::/10)、ULA(fc00::/7,含 tailnet 的 fd7a::)都不在里面。
    static func isGlobalUnicast(_ bytes: Data) -> Bool {
        bytes.count == 16 && bytes[bytes.startIndex] & 0xE0 == 0x20
    }
}
