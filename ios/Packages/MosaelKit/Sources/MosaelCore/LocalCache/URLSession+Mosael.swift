import Foundation

extension URLSession {
    /// App 自己发的请求都走这一份(ADR 0120 §2):**不用系统的 `URLCache`**。
    ///
    /// 缓存只有一条规则 —— 不可变字节进 `ByteStore`、列表进快照,由我们按数据类别决定;
    /// 不让直连服务器时多出一层由响应头和系统启发式决定的缓存,也不把带登录态的响应留在系统缓存里。
    public static let mosael: URLSession = {
        let configuration = URLSessionConfiguration.default
        configuration.urlCache = nil
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        return URLSession(configuration: configuration)
    }()
}
