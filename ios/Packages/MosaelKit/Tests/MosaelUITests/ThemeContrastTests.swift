import SwiftUI
import Testing
@testable import MosaelUI

@Suite("品牌色实体背景上的文字和图标")
struct ThemeContrastTests {
    @Test(arguments: [ColorScheme.light, .dark])
    func labelsMeetTextContrast(_ scheme: ColorScheme) {
        var environment = EnvironmentValues()
        environment.colorScheme = scheme

        // SwiftUI 已经给出线性 sRGB 通道，无需再次做伽马转换。
        func luminance(_ color: Color) -> Float {
            let rgb = color.resolve(in: environment)
            return 0.2126 * rgb.linearRed + 0.7152 * rgb.linearGreen + 0.0722 * rgb.linearBlue
        }

        func contrast(_ foreground: Color, _ background: Color) -> Float {
            let text = luminance(foreground)
            let fill = luminance(background)
            return (max(text, fill) + 0.05) / (min(text, fill) + 0.05)
        }

        #expect(contrast(.mosaelOnAccent, .mosaelAccent) >= 4.5)
        #expect(contrast(.white, BrandPalette.indigo) >= 4.5)
        #expect(contrast(.white, BrandPalette.cardViolet) >= 4.5)
    }
}
