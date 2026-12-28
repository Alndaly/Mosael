import SwiftUI

/// 和桌面版同一套刻度与品牌色(`docs/DESIGN_LANGUAGE.md`、`frontend/src/design/tokens.css`):
/// 间距只用 4 / 8 / 12 三档。颜色跟着 App 图标走(ADR 0114 §7):强调色是标记里的靛蓝,
/// 只在「需要注意的那一个东西」上用(发送键、选中、我的气泡);表达性的场合(正在生成、欢迎页)用标记的三色渐变。
/// 面一律是系统的分组底色,不为每块区域单独调色。
public enum Spacing {
    public static let inline: CGFloat = 4
    public static let block: CGFloat = 8
    public static let section: CGFloat = 12
}

public extension Color {
    /// 品牌强调色:标记里的靛蓝。深色下提亮,保证在黑底上的对比度。
    static let mosaelAccent = Color(
        UIColorCompat.dynamic(light: (0x56, 0x43, 0xFA), dark: (0x8C, 0x82, 0xFF))
    )

    /// 仅用于不透明的 mosaelAccent 底色。深色外观下品牌色更亮，搭配黑色前景。
    static let mosaelOnAccent = Color(
        UIColorCompat.dynamic(light: (255, 255, 255), dark: (0, 0, 0))
    )
}

/// 标记的三种颜色,按它在图标里的顺序:靛蓝 → 紫 → 蜜桃。只用于表达性的面,不用在文字和控件上。
public enum BrandPalette {
    public static let indigo = Color(red: 0x56 / 255, green: 0x43 / 255, blue: 0xFA / 255)
    public static let violet = Color(red: 0xC2 / 255, green: 0x7F / 255, blue: 0xEF / 255)
    public static let peach = Color(red: 0xFD / 255, green: 0xB9 / 255, blue: 0xA0 / 255)

    /// 带白色说明文字的卡片使用靛蓝和加深的紫色，避免浅紫处的文字消失。
    public static let cardViolet = violet.mix(with: .black, by: 0.28, in: .device)

    /// 斜向的三色渐变(左上靛蓝、右下蜜桃),和图标的光向一致。
    public static let gradient = LinearGradient(colors: [indigo, violet, peach], startPoint: .topLeading, endPoint: .bottomTrailing)
}

#if canImport(UIKit)
import UIKit

enum UIColorCompat {
    static func dynamic(light: (Int, Int, Int), dark: (Int, Int, Int)) -> UIColor {
        UIColor { traits in
            let (r, g, b) = traits.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: CGFloat(r) / 255, green: CGFloat(g) / 255, blue: CGFloat(b) / 255, alpha: 1)
        }
    }
}
#else
import AppKit

enum UIColorCompat {
    static func dynamic(light: (Int, Int, Int), dark: (Int, Int, Int)) -> NSColor {
        NSColor(name: nil) { appearance in
            let (r, g, b) = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? dark : light
            return NSColor(red: CGFloat(r) / 255, green: CGFloat(g) / 255, blue: CGFloat(b) / 255, alpha: 1)
        }
    }
}
#endif
