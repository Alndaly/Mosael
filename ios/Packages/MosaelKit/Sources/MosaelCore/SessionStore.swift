import Foundation
import MosaelAPI
import Observation
import OpenAPIRuntime

/// 登录后的一个工作区(后端 `WorkspaceOut`)。
public struct Workspace: Identifiable, Hashable, Codable, Sendable {
    public let id: String
    public let name: String
}

/// 经 MosaelCloud 登录之后、选定电脑之前的那一段:登录着的账号、账号下的电脑。
public struct CloudSignedIn: Equatable, Sendable {
    public let login: CloudLogin
    public let hosts: [RemoteHost]
}

/// App 现在连着哪儿、谁登录着、在哪个工作区。**只有这一处**知道这件事;各功能拿 `client`(和 `connection`)与 `workspace` 用。
///
/// 三条路进来(ADR 0114 §2、ADR 0115):
/// - **用 MosaelCloud 账号连自己的电脑**:登录 Cloud → 选账号下的一台电脑 → 第一次在电脑上点「允许」→ 登录着;
/// - **扫电脑上的二维码**:二维码里有电脑的公钥、局域网地址和一次性口令 → 局域网握手 → 登录着(不需要 Cloud 账号);
/// - **填服务器地址**:探活 `/api/health` → 用那台服务器的账号登录 → 登录着(团队服务器;模拟器里连本机桌面版)。
@MainActor
@Observable
public final class SessionStore {
    public enum Phase: Equatable {
        /// 选怎么连。
        case welcome
        /// 填服务器地址。
        case enteringServer
        /// 服务器认过了,等登录。
        case signingIn(ServerAddress)
        /// 登录 MosaelCloud(哪个 Cloud)。
        case cloudSignIn(ServerAddress)
        /// 这个 Cloud 账号开了双因素,等六位码。
        case cloudCode(ServerAddress, ticket: String, account: String?)
        /// Cloud 登录了,选一台电脑(从连接页进来的临时步骤)。
        case choosingHost(CloudSignedIn)
        /// 已登录 MosaelCloud,还没有绑定电脑:进 App 的设备 / 账号页,而不是停在连接页。
        case cloudOnly(CloudLogin)
        /// 等电脑上点「允许」;两端都显示这串配对码。
        case pairing(hostName: String, code: String)
        /// 扫了电脑上的二维码,正在局域网里连它。
        case joining(hostName: String)
        /// 登录着。
        case signedIn(StoredSession)
    }

    public private(set) var phase: Phase
    public private(set) var workspaces: [Workspace] = []
    public var workspace: Workspace?
    /// 登录着时的连接(通道是有状态的,一个会话只建一份)。
    public private(set) var connection: Connection?
    /// 不在哪一步里的失败(扫码 / 打开二维码链接连不上):回到起点,在那里说一句。
    public private(set) var notice: String?
    /// 登录着的 Cloud 账号(和「连着哪台电脑」分开):在起点上就是「选择电脑」,不必再登录一遍。
    public private(set) var cloudLogin: CloudLogin?
    /// 网络恢复的时刻:各页据此把显示着的快照刷成最新(ADR 0120)。
    public let network = NetworkMonitor()

    private let sessions: any Vault<StoredSession>
    private let cloudLogins: any Vault<CloudLogin>
    private let urlSession: URLSession

    public init(sessions: any Vault<StoredSession> = KeychainVault(account: "session"),
                cloudLogins: any Vault<CloudLogin> = KeychainVault(account: "cloud-login"),
                urlSession: URLSession = .mosael) {
        self.sessions = sessions
        self.cloudLogins = cloudLogins
        self.urlSession = urlSession
        let savedCloud = cloudLogins.load()
        cloudLogin = savedCloud
        if let stored = sessions.load() {
            phase = .signedIn(stored)
            connection = Connection(route: stored.route, cache: LocalCache(scope: CacheScope(session: stored)),
                                    urlSession: urlSession)
        } else if let login = savedCloud {
            phase = .cloudOnly(login)
        } else {
            phase = .welcome
        }
        //: 启动时收尾:不属于当前会话的缓存目录(退出时 App 正好被杀的残留)删掉,当前这份裁到上限以内。
        let kept = connection?.cache
        Task.detached(priority: .utility) { await LocalCache.prune(keeping: kept) }
    }

    /// 登录着的那一边的客户端;没登录是 nil。
    public var client: Client? { connection?.client }

    public func back() {
        phase = .welcome
    }

    public func dismissNotice() {
        notice = nil
    }

    // MARK: - 填服务器地址

    public func enterServer() {
        phase = .enteringServer
    }

    /// 认一台服务器:探活通了才往下走。
    public func choose(server: ServerAddress) async throws {
        let client = MosaelClient.make(server: server, session: urlSession)
        do {
            _ = try await client.healthApiHealthGet().ok
        } catch {
            throw MosaelError.unreachable(server.display)
        }
        phase = .signingIn(server)
    }

    public func signIn(username: String, password: String) async throws {
        guard case let .signingIn(server) = phase else { return }
        let client = MosaelClient.make(server: server, session: urlSession)
        let output = try await client.loginApiAuthLoginPost(body: .json(.init(username: username, password: password)))
        switch output {
        case let .ok(ok):
            let auth = try ok.body.json
            try await begin(StoredSession(
                route: .server(server, token: auth.token),
                username: auth.user.username,
                displayName: auth.user.displayName.isEmpty ? auth.user.username : auth.user.displayName
            ))
        case let .undocumented(statusCode, payload):
            throw await MosaelError.server(statusCode, detail: payload.detail())
        case .unprocessableContent:
            throw MosaelError.server(422, detail: nil)
        }
    }

    // MARK: - 用 MosaelCloud 账号连自己的电脑

    public func startCloud(_ cloud: ServerAddress = CloudAccount.official) {
        phase = .cloudSignIn(cloud)
    }

    /// 已经登录着 Cloud:直接去选电脑。令牌失效了(在官网「我的设备」里吊销了)就忘掉它,回到登录。
    public func chooseHost() async throws {
        guard let cloudLogin else { return startCloud() }
        do {
            try await showHosts(cloudLogin)
        } catch MosaelError.server(401, _) {
            forgetCloudLogin()
            phase = .cloudSignIn(cloudLogin.cloud)
        }
    }

    /// 退出 Cloud 账号:在 Cloud 上吊销这部手机的设备令牌(它的推送登记跟着删),本机忘掉它。
    /// 已经连着的电脑不受影响 —— 那条通道认的是公钥。
    public func signOutOfCloud() async {
        guard let cloudLogin else { return }
        _ = try? await CloudAccount.send("DELETE", cloud: cloudLogin.cloud, deviceToken: cloudLogin.deviceToken,
                                         "/device-tokens/current")
        forgetCloudLogin()
        switch phase {
        case .choosingHost, .cloudOnly: phase = .welcome
        default: break
        }
    }

    private func forgetCloudLogin() {
        cloudLogins.clear()
        cloudLogin = nil
    }

    /// 验证码登录的第一步:发码。
    public func sendCloudCode(via channel: CloudAccount.CodeChannel, to recipient: String) async throws {
        guard case let .cloudSignIn(cloud) = phase else { return }
        try await CloudAccount.sendCode(cloud: cloud, via: channel, to: recipient)
    }

    public func signInCloud(with credential: CloudAccount.Credential, deviceName: String) async throws {
        guard case let .cloudSignIn(cloud) = phase else { return }
        let account: String? = switch credential {
        case let .password(identifier, _): identifier
        case let .code(_, to, _): to
        }
        switch try await CloudAccount.signIn(cloud: cloud, with: credential, deviceName: deviceName) {
        case let .signedIn(deviceToken):
            try await remember(CloudLogin(cloud: cloud, deviceToken: deviceToken, account: account))
        case let .needsCode(ticket):
            phase = .cloudCode(cloud, ticket: ticket, account: account)
        }
    }

    public func verifyCloud(code: String, deviceName: String) async throws {
        guard case let .cloudCode(cloud, ticket, account) = phase else { return }
        let token = try await CloudAccount.verify(cloud: cloud, ticket: ticket, code: code, deviceName: deviceName)
        try await remember(CloudLogin(cloud: cloud, deviceToken: token, account: account))
    }

    public func refreshHosts() async throws {
        guard case let .choosingHost(signedIn) = phase else { return }
        try await showHosts(signedIn.login)
    }

    /// 连一台电脑:生成这部手机的密钥、握手(同一 Wi‑Fi 直连;否则经中转,第一次要电脑上点「允许」,期间显示配对码)、
    /// 经通道问「我是谁」。
    public func connect(host: RemoteHost, deviceName: String) async throws {
        //: 从「我的 → 切换电脑」进来时已经是 signedIn;从连接页进来时是 choosingHost。
        //: 两种都允许,连接成功后才替换旧通道;失败则回到原来的页面继续用旧连接。
        let origin = phase
        let signedIn: CloudSignedIn
        switch phase {
        case let .choosingHost(value):
            signedIn = value
        case .signedIn:
            guard let login = cloudLogin else { return }
            signedIn = CloudSignedIn(login: login, hosts: [host])
        case let .cloudOnly(login):
            signedIn = CloudSignedIn(login: login, hosts: [host])
        default:
            return
        }
        let link = HostChannel.Link(cloud: signedIn.login.cloud, deviceToken: signedIn.login.deviceToken, host: host,
                                    deviceKey: .generate(), deviceName: deviceName)
        do {
            try await enter(link) { connection in
                try await connection.pair { [weak self] code in
                    Task { @MainActor in self?.phase = .pairing(hostName: host.name, code: code) }
                }
            }
        } catch {
            phase = origin
            throw error
        }
    }

    /// 回到连接页重新选择 Cloud / 扫码 / 服务器;保留 Cloud 账号,只断开当前这台电脑的通道。
    /// 用于「我的 → 更换连接方式」,比退出登录轻,不会吊销任何账号。
    public func prepareToSwitchConnection() async {
        await connection?.cache.clear()
        await connection?.close()
        connection = nil
        sessions.clear()
        workspaces = []
        workspace = nil
        notice = nil
        phase = .welcome
    }

    // MARK: - 扫电脑上的二维码

    /// 扫到(或从系统相机打开)电脑上的二维码:局域网握手,口令就是那一下「允许」。已经登录着就不理会。
    public func join(_ invite: PairingInvite, deviceName: String) async {
        if case .signedIn = phase { return }
        notice = nil
        phase = .joining(hostName: invite.hostName)
        let link = HostChannel.Link(invite: invite, deviceKey: .generate(), deviceName: deviceName)
        do {
            try await enter(link) { connection in try await connection.pair(secret: invite.secret) }
        } catch {
            phase = .welcome
            notice = error.userMessage
        }
    }

    /// 连上一台电脑的共同后半段:握手(各条路自己的 `handshake`)→ 经通道问「我是谁」→ 登录着。失败就关掉这条连接。
    private func enter(_ link: HostChannel.Link, handshake: (Connection) async throws -> Void) async throws {
        let candidate = Connection(route: .host(link), cache: LocalCache(scope: .host(publicKey: link.hostPublicKey)),
                                   urlSession: urlSession)
        let previous = connection
        do {
            try await handshake(candidate)
            let me = try await candidate.client.meApiAuthMeGet().ok.body.json
            connection = candidate
            try await begin(StoredSession(route: .host(link), username: me.username,
                                          displayName: me.displayName.isEmpty ? me.username : me.displayName))
            if let previous, previous !== candidate { await retire(previous, for: candidate) }
        } catch {
            if connection === candidate { connection = previous }
            await candidate.close()
            throw error
        }
    }

    /// 刚登录上 Cloud:记下这个账号(跨启动留着),去选电脑。
    private func remember(_ login: CloudLogin) async throws {
        try cloudLogins.save(login)
        cloudLogin = login
        //: 登录 Cloud 之后先进入 App 的「设备」页,而不是卡在「选一台电脑」。
        //: 没有电脑也能看账号、刷新设备、之后再连;连接只是这里的一个动作。
        phase = .cloudOnly(login)
    }

    private func showHosts(_ login: CloudLogin) async throws {
        let hosts = try await CloudAccount.hosts(cloud: login.cloud, deviceToken: login.deviceToken)
        phase = .choosingHost(CloudSignedIn(login: login, hosts: hosts))
    }

    // MARK: - 登录着

    private func begin(_ session: StoredSession) async throws {
        try sessions.save(session)
        if connection?.route != session.route {
            let replacement = Connection(route: session.route, cache: LocalCache(scope: CacheScope(session: session)),
                                         urlSession: urlSession)
            if let previous = connection { await retire(previous, for: replacement) }
            connection = replacement
        }
        phase = .signedIn(session)
        try await loadWorkspaces()
    }

    /// 登录后取工作区;没选过就用第一个。凭据失效(401)、或电脑已经不认这部手机(撤销、二维码失效),就退回去重新连,
    /// 并在起点说一句为什么。
    ///
    /// 手里还没有工作区时先摆上次的快照(ADR 0120 §1):各页靠它知道有哪几个工作区,断网冷启动也能先显示各自的快照。
    public func loadWorkspaces() async throws {
        guard let connection, case .signedIn = phase else { return }
        if workspaces.isEmpty, let snapshot = await connection.cache.snapshots.load([Workspace].self, for: .workspaces),
           self.connection === connection {
            choose(from: snapshot.value)
        }
        do {
            switch try await connection.client.listWorkspacesApiWorkspacesGet() {
            case let .ok(ok):
                let fetched = try ok.body.json.map { Workspace(id: $0.id, name: $0.name) }
                guard self.connection === connection else { return }
                choose(from: fetched)
                await connection.cache.snapshots.save(fetched, for: .workspaces)
            case let .undocumented(statusCode, payload):
                if statusCode == 401 { await forget() }
                throw await MosaelError.server(statusCode, detail: payload.detail())
            default:
                throw MosaelError.server(500, detail: nil)
            }
        } catch {
            if let failure = error.rootCause as? HostChannel.Failure, failure.needsReconnect {
                await forget()
                notice = failure.userMessage
            }
            throw error
        }
    }

    /// 换上一份工作区列表;选着的那个不在里面了(或还没选)就选第一个。
    private func choose(from list: [Workspace]) {
        workspaces = list
        if workspace == nil || !list.contains(where: { $0.id == workspace?.id }) {
            workspace = list.first
        }
    }

    public func signOut() async {
        if case .signedIn(let session) = phase, case .server = session.route {
            _ = try? await client?.logoutApiAuthLogoutPost()
        }
        await forget()
    }

    /// 换下一个连接:关掉它;换到了另一边(另一台电脑、另一个账号)就把它的缓存一并删掉 —— 缓存只给当前会话用。
    /// 同一边重新登录(令牌换了)缓存目录不变,留着。
    private func retire(_ previous: Connection, for replacement: Connection) async {
        await previous.close()
        if previous.cache.directory != replacement.cache.directory { await previous.cache.clear() }
    }

    /// 清掉这一次登录:直连服务器的回到那台服务器的登录;连电脑的回到起点。这个连接的本地缓存一并删掉(ADR 0120 §3)。
    private func forget() async {
        let previous = phase
        await connection?.cache.clear()
        await connection?.close()
        connection = nil
        sessions.clear()
        workspaces = []
        workspace = nil
        if case let .signedIn(session) = previous, case let .server(server, _) = session.route {
            phase = .signingIn(server)
        } else if let login = cloudLogin {
            phase = .cloudOnly(login)
        } else {
            phase = .welcome
        }
    }
}

/// 给人看的失败:后端说的那句(`detail`,已按界面语言)优先,没有才是我们自己的。
public enum MosaelError: LocalizedError, Equatable {
    case unreachable(String)
    case server(Int, detail: String?)

    public var errorDescription: String? {
        switch self {
        case let .unreachable(server):
            String(localized: "连不上 \(server):确认地址、端口,以及这台设备和它在同一个网络里", bundle: .module)
        case let .server(code, detail):
            detail ?? String(localized: "服务器返回了 \(code)", bundle: .module)
        }
    }
}

extension UndocumentedPayload {
    /// FastAPI 的错误体是 `{"detail": "…"}`;字符串之外的(校验错误的列表)不往界面上摆。
    func detail() async -> String? {
        guard let body, let data = try? await Data(collecting: body, upTo: 64 * 1024) else { return nil }
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? String
    }
}
