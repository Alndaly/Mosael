import Foundation

/// 同账号下的一台电脑(Cloud 主机目录里的一行,ADR 0115 §2)。
public struct RemoteHost: Identifiable, Hashable, Sendable, Codable {
    public let id: String
    public let name: String
    /// 主机的 X25519 静态公钥,base64url 无填充。
    public let publicKey: String
    /// 主机报的局域网地址(`ip:端口`):同一 Wi‑Fi 时先试直连这些。
    public let addresses: [String]
    public let online: Bool
    public let lastSeenAt: Date?
}

/// 手机登录 MosaelCloud(ADR 0115 §1):和桌面版同一条 —— 登录拿到会话,立刻换一枚**设备令牌**、退掉会话,
/// 之后只拿令牌说话(列主机、发起中转)。令牌在官网「我的设备」里可以单独吊销。不存密码。
public enum CloudAccount {
    /// 官方 MosaelCloud。自托管的 Cloud 在连接页「其他 Cloud 地址」里填。
    public static let official = ServerAddress("https://mosael.com")!

    public enum SignIn: Sendable {
        /// 拿到了设备令牌。
        case signedIn(deviceToken: String)
        /// 这个账号开了双因素:再交一次认证器里的六位码(`verify`)。
        case needsCode(ticket: String)
    }

    /// 验证码发到哪儿。
    public enum CodeChannel: Sendable, Equatable {
        case email
        case sms
    }

    /// 拿什么登录。三种和桌面版「设置 → Cloud 账号」一致:
    public enum Credential: Sendable {
        /// 邮箱或手机号 + 密码(同一个框:带 `@` 的是邮箱,否则当手机号)。
        case password(identifier: String, password: String)
        /// 发到邮箱 / 手机上的六位码。短信登录时号码没注册过,Cloud 会顺手建一个手机号账号。
        case code(CodeChannel, to: String, code: String)
    }

    public static func signIn(cloud: ServerAddress, with credential: Credential, deviceName: String) async throws -> SignIn {
        let session = URLSession(configuration: .ephemeral)
        let (path, payload) = request(for: credential)
        let body = try await post(session, cloud, path, payload)
        if body["mfa_required"] as? Bool == true, let ticket = body["ticket"] as? String {
            return .needsCode(ticket: ticket)
        }
        return .signedIn(deviceToken: try await exchange(session, cloud, deviceName: deviceName))
    }

    /// 验证码登录的第一步:把六位码发到邮箱 / 手机。没注册过的邮箱 / 号码 Cloud 也回「已发送」(不泄露账号是否存在)。
    public static func sendCode(cloud: ServerAddress, via channel: CodeChannel, to recipient: String) async throws {
        let session = URLSession(configuration: .ephemeral)
        switch channel {
        case .email: _ = try await post(session, cloud, "/login/code", ["email": recipient])
        case .sms: _ = try await post(session, cloud, "/login/sms/code", ["phone": recipient])
        }
    }

    /// 每种凭据走哪个接口、带什么(和桌面版 `AccountSection.cloud.tsx` 的分法一致)。
    static func request(for credential: Credential) -> (path: String, payload: [String: String]) {
        switch credential {
        case let .password(identifier, password) where identifier.contains("@"):
            ("/login", ["email": identifier, "password": password])
        case let .password(identifier, password):
            ("/login/phone", ["phone": identifier, "password": password])
        case let .code(.email, to, code):
            ("/login/code/verify", ["email": to, "code": code])
        case let .code(.sms, to, code):
            ("/login/sms/verify", ["phone": to, "code": code])
        }
    }

    /// 双因素的第二步。会话要接着登录那一步的 cookie,所以调用方传回同一个 `ticket`,这里另开会话也认(票自己就是凭据)。
    public static func verify(cloud: ServerAddress, ticket: String, code: String, deviceName: String) async throws -> String {
        let session = URLSession(configuration: .ephemeral)
        _ = try await post(session, cloud, "/mfa/verify", ["ticket": ticket, "code": code])
        return try await exchange(session, cloud, deviceName: deviceName)
    }

    public static func hosts(cloud: ServerAddress, deviceToken: String) async throws -> [RemoteHost] {
        var request = URLRequest(url: api(cloud, "/remote/hosts"))
        request.setValue("Bearer \(deviceToken)", forHTTPHeaderField: "Authorization")
        let (data, response) = try await URLSession.mosael.data(for: request)
        let body = try check(data, response)
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .custom { decoder in
            let text = try decoder.singleValueContainer().decode(String.self)
            return ServerTime.parse(text) ?? .distantPast
        }
        return try decoder.decode([RemoteHost].self, from: JSONSerialization.data(withJSONObject: body["hosts"] ?? []))
    }

    /// Cloud 的 WebSocket 地址(http → ws、https → wss)。
    static func websocket(_ cloud: ServerAddress, _ path: String) -> URL {
        var components = URLComponents(url: api(cloud, path), resolvingAgainstBaseURL: false)!
        components.scheme = components.scheme == "https" ? "wss" : "ws"
        return components.url!
    }

    static func api(_ cloud: ServerAddress, _ path: String) -> URL {
        cloud.url.appending(path: "api/cloud/v1" + path)
    }

    // MARK: -

    private static func exchange(_ session: URLSession, _ cloud: ServerAddress, deviceName: String) async throws -> String {
        let issued = try await post(session, cloud, "/device-tokens", ["name": deviceName])
        guard let secret = issued["secret"] as? String else { throw MosaelError.server(502, detail: nil) }
        _ = try? await post(session, cloud, "/logout", [:])  // 令牌到手,会话退掉;退不掉它 30 天后自己过期
        return secret
    }

    /// 带设备令牌的请求(推送令牌、打洞的地址交换),回响应体。同源闸照样要 Origin / Referer。
    @discardableResult
    static func send(_ method: String, cloud: ServerAddress, deviceToken: String, _ path: String,
                     _ payload: [String: Any]? = nil) async throws -> [String: Any] {
        var request = URLRequest(url: api(cloud, path))
        request.httpMethod = method
        request.setValue("Bearer \(deviceToken)", forHTTPHeaderField: "Authorization")
        if let payload {
            request.httpBody = try JSONSerialization.data(withJSONObject: payload)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        sameOrigin(&request, cloud)
        let (data, response) = try await URLSession.mosael.data(for: request)
        return try check(data, response)
    }

    /// 打洞时去哪儿问 STUN(`host:port`);这台 Cloud 没开打洞是 nil(ADR 0115 第 5 步)。
    static func stunAddress(cloud: ServerAddress, deviceToken: String) async throws -> String? {
        try await send("GET", cloud: cloud, deviceToken: deviceToken, "/remote/traversal")["stun"] as? String
    }

    /// 把这部手机的候选地址经 Cloud 递给电脑,带回电脑的。电脑那头随即开始朝这些地址发打洞包。
    static func punch(cloud: ServerAddress, deviceToken: String, hostID: String, candidates: [String]) async throws -> [String] {
        let body = try await send("POST", cloud: cloud, deviceToken: deviceToken, "/remote/punch/\(hostID)", ["candidates": candidates])
        return body["candidates"] as? [String] ?? []
    }

    private static func sameOrigin(_ request: inout URLRequest, _ cloud: ServerAddress) {
        let origin = cloud.url.absoluteString
        request.setValue(origin, forHTTPHeaderField: "Origin")
        request.setValue(origin + "/", forHTTPHeaderField: "Referer")
        request.setValue("same-origin", forHTTPHeaderField: "Sec-Fetch-Site")
    }

    /// Cloud 的写请求有同源闸:按它自己那个 origin 给 Origin / Referer(和桌面后端 `cloud_binding._request_headers` 同一条)。
    private static func post(_ session: URLSession, _ cloud: ServerAddress, _ path: String, _ payload: [String: String]) async throws -> [String: Any] {
        var request = URLRequest(url: api(cloud, path))
        request.httpMethod = "POST"
        request.httpBody = try JSONSerialization.data(withJSONObject: payload)
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        sameOrigin(&request, cloud)
        let (data, response) = try await session.data(for: request)
        return try check(data, response)
    }

    /// Cloud 的错误体是 `{"error": 机器码, "message": {"zh": …, "en": …}}`:按界面语言取那一句。
    static func check(_ data: Data, _ response: URLResponse) throws -> [String: Any] {
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        let body = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        guard (200..<300).contains(status) else {
            let messages = body["message"] as? [String: String]
            let chinese = Locale.preferredLanguages.first?.hasPrefix("zh") == true
            throw MosaelError.server(status, detail: messages?[chinese ? "zh" : "en"])
        }
        return body
    }
}
