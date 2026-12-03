import SwiftUI

public extension View {
    /// 输入面板钉在底部的页面(创作、一条对话)怎么收键盘。
    ///
    /// **不能在内容上盖一层点击层** —— 那层 `Color.clear` 会把滚动手势一起吃掉,
    /// 键盘弹起后页面就滑不动了。这里只让滚动/下拉收键盘;多行输入框的「完成」键
    /// 由页面自己在键盘工具栏里给。
    func dismissesKeyboard() -> some View {
        scrollDismissesKeyboard(.interactively)
    }

    /// 输入框和空白混在一起的页面(登录):拖动收起;点在输入框以外的空白处收起 —— 点输入框本身照常聚焦。
    func dismissesKeyboardOnBackgroundTap() -> some View {
        background { Color.clear.contentShape(.rect).onTapGesture { Keyboard.dismiss() } }
    }
}

@MainActor
public enum Keyboard {
    public static func dismiss() {
        #if canImport(UIKit)
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        #endif
    }
}
