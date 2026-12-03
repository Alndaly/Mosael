import SwiftUI

/// 骨架屏:第一次取数据、还什么都没有的时候,画出**将要出现的那个形状**(几行列表、一格格方块),而不是一片空白
/// 或一个居中的转圈 —— 数据到了是原地换上,版面不跳。
///
/// 只在「第一页还没到」时用:刷新、翻页时旧内容还在,不再盖一层骨架。

/// 一块会缓缓发亮的占位。圆角跟着它替代的东西走(一行字是小圆角,头像是圆)。
public struct SkeletonBlock: View {
    private let cornerRadius: CGFloat

    public init(cornerRadius: CGFloat = 6) {
        self.cornerRadius = cornerRadius
    }

    public var body: some View {
        RoundedRectangle(cornerRadius: cornerRadius).fill(.quaternary).shimmering()
    }
}

/// 列表的一行骨架:左边可选一个方块(记号 / 缩略图),右边一长一短两行字。
public struct SkeletonRow: View {
    private let leading: CGFloat?

    public init(leading: CGFloat? = nil) {
        self.leading = leading
    }

    public var body: some View {
        HStack(spacing: Spacing.section) {
            if let leading {
                SkeletonBlock(cornerRadius: leading / 2).frame(width: leading, height: leading)
            }
            VStack(alignment: .leading, spacing: Spacing.block) {
                SkeletonBlock().frame(height: 14).frame(maxWidth: .infinity, alignment: .leading)
                SkeletonBlock().frame(width: 140, height: 10)
            }
        }
        .padding(.vertical, Spacing.inline)
        .accessibilityHidden(true)
    }
}

/// 方格的骨架(素材库):`count` 格正方形。
public struct SkeletonGrid: View {
    private let columns: Int
    private let count: Int
    private let spacing: CGFloat

    public init(columns: Int = 3, count: Int = 12, spacing: CGFloat = 2) {
        self.columns = columns
        self.count = count
        self.spacing = spacing
    }

    public var body: some View {
        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: spacing), count: columns), spacing: spacing) {
            ForEach(0..<count, id: \.self) { _ in
                //: 和真正的 AssetCell 同一个定高方式:先由 aspectRatio 占出一格,再把骨架叠进去。
                //: 直接给 Rectangle 加 aspectRatio,在 LazyVGrid 里没有可参照的高度时会塌成 0。
                Color.clear
                    .aspectRatio(1, contentMode: .fit)
                    .overlay { SkeletonBlock(cornerRadius: 0) }
            }
        }
        .accessibilityHidden(true)
    }
}

public extension View {
    /// 一道柔光从左往右缓缓扫过(减弱动态效果时不扫,只是静止的底色)。
    func shimmering() -> some View {
        modifier(Shimmer())
    }
}

private struct Shimmer: ViewModifier {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var phase: CGFloat = -1

    func body(content: Content) -> some View {
        if reduceMotion {
            content
        } else {
            content
                .overlay {
                    GeometryReader { proxy in
                        LinearGradient(colors: [.clear, .white.opacity(0.35), .clear], startPoint: .leading, endPoint: .trailing)
                            .frame(width: proxy.size.width * 0.6)
                            .offset(x: phase * proxy.size.width * 1.6)
                    }
                    .mask(content)
                    .allowsHitTesting(false)
                }
                .onAppear {
                    withAnimation(.linear(duration: 1.3).repeatForever(autoreverses: false)) { phase = 1 }
                }
        }
    }
}
