import Foundation
#if canImport(UIKit)
import UIKit
#endif

/// 这部手机自己。
public enum ThisDevice {
    /// 报给别人的名字:在官网「我的设备」、电脑上的「允许」弹窗和「已连接的设备」里认它。
    @MainActor public static var name: String {
        #if canImport(UIKit)
        UIDevice.current.name
        #else
        Host.current().localizedName ?? "Mosael"
        #endif
    }
}
