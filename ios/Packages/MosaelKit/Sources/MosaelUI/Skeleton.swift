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

/// 一行字的骨架:**高度就是这个字号真实的行高**(跟着动态字体走),中间一条略窄的亮块。
/// 用它拼骨架,数据到了换成同字号的 `Text` 时这一行不高不矮、版面不跳。
public struct SkeletonText: View {
    private let font: Font
    private let width: CGFloat?

    /// - Parameters:
    ///   - font: 将要换上的那行字的字号。
    ///   - width: 定宽;`nil` 是占满一行(段落正文的前几行)。
    public init(_ font: Font, width: CGFloat? = nil) {
        self.font = font
        self.width = width
    }

    public var body: some View {
        //: 一个看不见的空格撑出真实行高;亮块上下各让出一点,像一行字而不是一块板。
        Text(verbatim: " ")
            .font(font)
            .hidden()
            .frame(width: width)
            .frame(maxWidth: width == nil ? .infinity : nil, alignment: .leading)
            .overlay { SkeletonBlock(cornerRadius: 4).padding(.vertical, 3) }
    }
}

/// 列表的一行骨架,照着真实那一行的结构画:左边的记号(圆 / 圆角方块 / 缩略图)、一长一短两行字、右边的尾巴。
/// 外边距不在这里:调用处套上**真实行用的同一组** padding,骨架和真行才对得上。
public struct SkeletonRow: View {
    /// 左边的记号。
    public enum Mark: Sendable {
        /// 圆形记号(任务进度环之类)。
        case circle(CGFloat)
        /// 圆角方块(会话图标、画板缩略图……)。
        case rounded(CGFloat, cornerRadius: CGFloat)
    }

    /// 右边的尾巴。
    public enum Trailing: Sendable {
        /// 进入下一层的箭头:真实那一行也有,照画(它不是数据)。
        case chevron
        /// 一小段说明字(相对时间、百分比……)。
        case caption
    }

    private let mark: Mark?
    private let title: Font
    private let titleWidth: CGFloat?
    private let subtitle: Font?
    private let subtitleWidth: CGFloat
    private let lineSpacing: CGFloat
    private let trailing: Trailing?

    public init(
        mark: Mark? = nil,
        title: Font = .body.weight(.medium),
        titleWidth: CGFloat? = nil,
        subtitle: Font? = .footnote,
        subtitleWidth: CGFloat = 140,
        lineSpacing: CGFloat = Spacing.inline,
        trailing: Trailing? = nil
    ) {
        self.mark = mark
        self.title = title
        self.titleWidth = titleWidth
        self.subtitle = subtitle
        self.subtitleWidth = subtitleWidth
        self.lineSpacing = lineSpacing
        self.trailing = trailing
    }

    public var body: some View {
        HStack(spacing: Spacing.section) {
            switch mark {
            case let .circle(size):
                SkeletonBlock(cornerRadius: size / 2).frame(width: size, height: size)
            case let .rounded(size, cornerRadius):
                SkeletonBlock(cornerRadius: cornerRadius).frame(width: size, height: size)
            case nil:
                EmptyView()
            }
            VStack(alignment: .leading, spacing: lineSpacing) {
                SkeletonText(title, width: titleWidth)
                if let subtitle {
                    SkeletonText(subtitle, width: subtitleWidth)
                }
            }
            Spacer(minLength: Spacing.block)
            switch trailing {
            case .chevron:
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.quaternary)
            case .caption:
                SkeletonText(.caption, width: 40)
            case nil:
                EmptyView()
            }
        }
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

/// 骨架相关的动效,全仓同一套:
/// - **换上**:骨架和真内容之间是一次短的淡入淡出(不滑、不弹)—— 两者形状一样,只需要「亮起来」;
/// - **扫光**:整屏**同一道**柔光从左往右扫过,每块骨架只露出光扫到自己的那一段。
///   此前每块按自己的宽度各扫各的,宽窄不同的块步调对不上,满屏闪烁。
public enum SkeletonMotion {
    /// 骨架 → 真内容。挂在装着两者的容器上:`.animation(SkeletonMotion.reveal, value: loaded)`。
    public static let reveal: Animation = .easeOut(duration: 0.22)
    /// 扫一遍的时长。
    static let sweepDuration: Double = 1.4
    /// 光带宽度(pt)。
    static let bandWidth: CGFloat = 220
    /// 光带走过的横向距离:比任何手机 / 平板竖屏都宽,横屏时只是一轮之间多停一会。
    static let travel: CGFloat = 1400
}

public extension View {
    /// 一道柔光从左往右缓缓扫过(减弱动态效果时不扫,只是静止的底色)。
    func shimmering() -> some View {
        modifier(Shimmer())
    }
}

private struct Shimmer: ViewModifier {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        if reduceMotion {
            content
        } else {
            content
                .overlay {
                    //: 按**屏幕坐标**和**绝对时间**算光带位置:同一时刻所有骨架看到的是同一道光,
                    //: 不管各自什么时候出现、多宽、在哪。
                    TimelineView(.animation) { timeline in
                        GeometryReader { proxy in
                            let frame = proxy.frame(in: .global)
                            let phase = timeline.date.timeIntervalSinceReferenceDate
                                .truncatingRemainder(dividingBy: SkeletonMotion.sweepDuration) / SkeletonMotion.sweepDuration
                            let bandX = CGFloat(phase) * SkeletonMotion.travel - SkeletonMotion.bandWidth
                            LinearGradient(colors: [.clear, .white.opacity(0.28), .clear], startPoint: .leading, endPoint: .trailing)
                                .frame(width: SkeletonMotion.bandWidth)
                                .offset(x: bandX - frame.minX)
                        }
                    }
                    .mask(content)
                    .allowsHitTesting(false)
                }
                .transition(.opacity)
        }
    }
}
