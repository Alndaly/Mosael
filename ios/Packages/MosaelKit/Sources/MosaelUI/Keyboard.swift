import SwiftUI

public extension View {
    /// 输入面板钉在底部的页面(创作、一条对话)怎么收键盘:
    ///
    /// - 正在输入时,在内容上盖一层透明的接点层:点内容任何地方**先收键盘**,不顺手点开一张卡片;
    /// - 往下拖内容立刻收起(`.immediately`:顶部下拉也算,`.interactively` 要拖进键盘区才生效)。
    ///
    /// 输入框都是多行的(`axis: .vertical`),回车是换行,不能指望「完成」键;不给这两条路,键盘出来就收不回去。
    func dismissesKeyboard(_ focused: FocusState<Bool>.Binding) -> some View {
        scrollDismissesKeyboard(.immediately)
            .overlay {
                if focused.wrappedValue {
                    Color.clear
                        .contentShape(.rect)
                        .onTapGesture { focused.wrappedValue = false }
                        .accessibilityHidden(true)
                }
            }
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
