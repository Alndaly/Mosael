import Foundation

/// 登录换来的会话:请求往哪儿去(直连服务器 + bearer 令牌,或经 Cloud 连自己的电脑)、登录的人。
/// **不存密码**(和 Chrome 扩展同一条,ADR 0114 §1);连电脑时存的是设备令牌和这部手机的私钥(ADR 0115)。
public struct StoredSession: Codable, Sendable, Equatable {
    public let route: Route
    public let username: String
    public let displayName: String

    public init(route: Route, username: String, displayName: String) {
        self.route = route
        self.username = username
        self.displayName = displayName
    }
}

/// 登录着的 MosaelCloud 账号:哪个 Cloud、这部手机的设备令牌(ADR 0115 §1)。
///
/// 和「连着哪台电脑」是**两件事**,分开存:选电脑时点返回、在「我的」页断开这台电脑,Cloud 账号都还登录着,
/// 回到起点点一下就能再选;只有明说「退出 Cloud 账号」才会吊销令牌、忘掉它。
public struct CloudLogin: Codable, Sendable, Equatable {
    public let cloud: ServerAddress
    public let deviceToken: String
    /// 登录用的邮箱 / 手机号(双因素登录拿不到时为空),只用于在「我的」里显示是谁。
    public let account: String?

    public init(cloud: ServerAddress, deviceToken: String, account: String? = nil) {
        self.cloud = cloud
        self.deviceToken = deviceToken
        self.account = account
    }
}
