import Foundation
import OpenAPIRuntime

public extension Error {
    /// 给人看的那一句。生成的客户端把一切失败包成 `ClientError`(「Client encountered an error invoking the operation …」),
    /// 那是给开发者的;这里剥到真正的原因(通道断了、服务器说的那句、连不上),界面上一律用它。
    var userMessage: String {
        //: Foundation 对 `DecodingError` 的原话是「The data couldn't be read because it isn't in the correct format.」——
        //: 既没说哪一步、也没说该怎么办。这通常意味着电脑那边的响应被截断,或者手机和电脑的接口版本对不上。
        if rootCause is DecodingError {
            return String(localized: "收到的数据不完整或版本不一致。把手机 App 和电脑端都更新到最新版,再试一次。",
                          bundle: .module)
        }
        if let wrapped = self as? ClientError {
            return wrapped.underlyingError.userMessage
        }
        return localizedDescription
    }

    /// 剥掉 `ClientError` 之后真正的原因。
    var rootCause: Error {
        (self as? ClientError)?.underlyingError.rootCause ?? self
    }
}
