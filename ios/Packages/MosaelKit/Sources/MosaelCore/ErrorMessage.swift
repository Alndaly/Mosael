import Foundation
import OpenAPIRuntime

public extension Error {
    /// 给人看的那一句。生成的客户端把一切失败包成 `ClientError`(「Client encountered an error invoking the operation …」),
    /// 那是给开发者的;这里剥到真正的原因(通道断了、服务器说的那句、连不上),界面上一律用它。
    var userMessage: String {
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
