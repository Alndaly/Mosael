import Foundation
import MosaelPush

/// 桌面「用手机扫码添加」那张二维码(ADR 0115 §5):`mosael://pair?v=1&k=主机公钥&a=ip:端口,…&s=一次性口令&n=电脑名`。
///
/// 口令五分钟有效、用一次就作废;手机带着它走局域网握手,就等于在电脑上点了「允许」—— 出二维码的人就坐在电脑前。
/// 系统相机扫到也会把这个链接交给 App(`mosael` 这个 URL scheme)。
public struct PairingInvite: Sendable, Equatable {
    public let hostName: String
    public let hostPublicKey: String
    public let addresses: [String]
    public let secret: String

    public init?(url: URL) {
        guard url.scheme == "mosael", url.host() == "pair",
              let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems else { return nil }
        func value(_ name: String) -> String? {
            items.first { $0.name == name }?.value.flatMap { $0.isEmpty ? nil : $0 }
        }
        guard value("v") == "1", let key = value("k"), Data(base64URL: key)?.count == 32, let secret = value("s") else {
            return nil
        }
        hostPublicKey = key
        self.secret = secret
        addresses = (value("a") ?? "").split(separator: ",").map(String.init)
        hostName = value("n") ?? String(localized: "我的电脑", bundle: .module)
    }
}
