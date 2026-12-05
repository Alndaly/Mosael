import Foundation
import MosaelPush
import Observation
import UserNotifications
#if canImport(UIKit)
import UIKit
#endif

/// 推送(ADR 0115 §7):任务做完、有确认卡等批时发通知;App 在后台时锁屏 / 灵动岛上的实时活动也经推送更新。
///
/// 推送只能由常在线的服务器发 —— 电脑把任务事件经控制通道交给 MosaelCloud,Cloud 推给同账号的手机。
/// 所以**只有经 Cloud 连电脑的会话**才有推送(`Link.relay`);扫码加的、填服务器地址的没有。
///
/// 这一份只管手机这一端:问通知权限、拿 APNs 令牌、交给 Cloud。明文只有任务种类和状态(拍板 4),由电脑写好;
/// 详情(哪件事、结果、点开去哪儿)由电脑按这次连接的设备公钥封好,通知扩展拆开(ADR 0121)——
/// 所以登记令牌时带上设备公钥,并把拆通知用的钥匙交给扩展(`SealKeyStore`)。
@MainActor
@Observable
public final class PushCenter {
    public enum Status: Equatable, Sendable {
        /// 这次连接没有推送(不是经 Cloud 连的电脑)。
        case unavailable
        /// 还没问过 / 正在拿令牌。
        case pending
        case enabled
        /// 系统设置里关了通知。
        case denied
    }

    public private(set) var status: Status = .unavailable
    private var relay: HostChannel.Link.Relay?
    /// 这次连接的设备公钥(base64url):电脑按它封详情,Cloud 按它挑出给这台的那一份。
    private var sealKey: String?
    private var deviceToken: Data?
    private let sealKeys: any SealKeyStore

    public init(sealKeys: any SealKeyStore = KeychainSealKeyStore()) {
        self.sealKeys = sealKeys
    }

    /// 推送开发版走 sandbox、正式版走 production:APNs 两套环境的令牌互不认。
    public static var environment: String {
        #if DEBUG
        "sandbox"
        #else
        "production"
        #endif
    }

    /// 登录着的那次连接变了:经 Cloud 连电脑的就问权限、拿令牌;否则关掉。
    public func activate(for route: Route?) async {
        guard case let .host(link) = route, let relay = link.relay else {
            await deactivate()
            return
        }
        self.relay = relay
        prepareSealing(for: link)
        status = .pending
        let center = UNUserNotificationCenter.current()
        let granted = (try? await center.requestAuthorization(options: [.alert, .sound, .badge])) ?? false
        guard granted else {
            status = .denied
            return
        }
        #if canImport(UIKit)
        UIApplication.shared.registerForRemoteNotifications()
        #endif
        if let deviceToken { await upload(deviceToken) }
    }

    /// 系统交来的 APNs 令牌(App 委托转进来)。令牌会变,每次都重新登记。
    public func received(deviceToken: Data) async {
        self.deviceToken = deviceToken
        await upload(deviceToken)
    }

    /// 退出登录 / 换了连接:从 Cloud 撤掉这台设备的通知令牌(尽力而为 —— 撤不掉,设备令牌被吊销时它也跟着没了)。
    public func deactivate() async {
        if let relay, status == .enabled {
            _ = try? await CloudAccount.send("DELETE", cloud: relay.cloud, deviceToken: relay.deviceToken, "/remote/push/alert")
        }
        relay = nil
        sealKey = nil
        sealKeys.clear()
        status = .unavailable
    }

    /// 这次连接的两把钥匙(手机私钥 × 电脑公钥)算出拆通知的那把,交给通知扩展;设备公钥留着登记时带上。
    /// 算不出来(公钥坏了)就不交:扩展拆不开,通知退回明文层。
    private func prepareSealing(for link: HostChannel.Link) {
        sealKey = Noise.KeyPair(privateKey: link.devicePrivateKey).publicKey.base64URLString
        guard let hostKey = Data(base64URL: link.hostPublicKey),
              let key = try? PushSeal.key(devicePrivateKey: link.devicePrivateKey, hostPublicKey: hostKey)
        else { return sealKeys.clear() }
        try? sealKeys.save(key)
    }

    /// 一件实时活动的更新令牌:App 在后台时,电脑上的任务进度经它推到锁屏和灵动岛。
    public func registerActivity(jobID: String, token: Data, title: String, symbol: String) async {
        guard let relay else { return }
        _ = try? await CloudAccount.send("PUT", cloud: relay.cloud, deviceToken: relay.deviceToken, "/remote/push/activity", [
            "job_id": jobID, "token": token.hexString, "environment": Self.environment, "title": title, "symbol": symbol,
        ])
    }

    private func upload(_ token: Data) async {
        guard let relay, let sealKey else { return }
        do {
            try await CloudAccount.send("PUT", cloud: relay.cloud, deviceToken: relay.deviceToken, "/remote/push/alert", [
                "token": token.hexString, "environment": Self.environment,
                "locale": Locale.preferredLanguages.first ?? "en", "seal_key": sealKey,
            ])
            status = .enabled
        } catch {
            status = .pending
        }
    }
}

extension Data {
    var hexString: String { map { String(format: "%02x", $0) }.joined() }
}
