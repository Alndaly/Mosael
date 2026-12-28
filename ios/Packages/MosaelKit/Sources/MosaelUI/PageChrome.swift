import SwiftUI

/// 四个分区共用的页头和筛选条。标题字号、间距、搜索框高度、选中胶囊都只在这里定义一次,
/// 页面只决定「写什么」,不再各自拼一套。
public struct PageHeader<Trailing: View>: View {
    private let title: String
    private let subtitle: String?
    private let trailing: Trailing

    public init(_ title: String, subtitle: String? = nil, @ViewBuilder trailing: () -> Trailing) {
        self.title = title
        self.subtitle = subtitle
        self.trailing = trailing()
    }

    public var body: some View {
        HStack(alignment: .bottom, spacing: Spacing.section) {
            VStack(alignment: .leading, spacing: Spacing.inline) {
                Text(title)
                    .font(.largeTitle.weight(.bold))
                    .accessibilityAddTraits(.isHeader)
                if let subtitle {
                    Text(subtitle)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: Spacing.block)
            trailing
        }
        .padding(.top, Spacing.block)
    }
}

public extension PageHeader where Trailing == EmptyView {
    init(_ title: String, subtitle: String? = nil) {
        self.init(title, subtitle: subtitle) { EmptyView() }
    }
}

/// 页面里的搜索框:一行放大镜 + 输入 + 清除,统一 40pt 高、面板底、12pt 圆角。
public struct SearchField: View {
    private let placeholder: String
    @Binding private var text: String

    public init(_ placeholder: String, text: Binding<String>) {
        self.placeholder = placeholder
        _text = text
    }

    public var body: some View {
        HStack(spacing: Spacing.block) {
            Image(systemName: "magnifyingglass")
                .foregroundStyle(.secondary)
            TextField(placeholder, text: $text)
                .textFieldStyle(.plain)
                .autocorrectionDisabled()
            if !text.isEmpty {
                Button { text = "" } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text("清除搜索", bundle: .module))
            }
        }
        .padding(.horizontal, Spacing.section)
        .frame(height: 40)
        .background(Color.mosaelPanelBackground, in: .rect(cornerRadius: 12))
    }
}

/// 选中的筛选胶囊:和输入框同一套圆角与高度,未选中是 quaternary,选中是品牌色。
public struct FilterChip: View {
    @Environment(\.colorSchemeContrast) private var contrast
    private let title: String
    private let isSelected: Bool
    private let action: () -> Void

    public init(_ title: String, isSelected: Bool, action: @escaping () -> Void) {
        self.title = title
        self.isSelected = isSelected
        self.action = action
    }

    public var body: some View {
        let inactiveLabel = Color.primary.opacity(contrast == .increased ? 1 : 0.65)
        Button(action: action) {
            Text(title)
                .font(.footnote.weight(.medium))
                .foregroundStyle(isSelected ? Color.mosaelOnAccent : inactiveLabel)
                .padding(.horizontal, Spacing.section)
                .padding(.vertical, Spacing.inline + 2)
                .background(isSelected ? AnyShapeStyle(Color.mosaelAccent) : AnyShapeStyle(.quaternary), in: .capsule)
                .contentShape(.capsule)
        }
        .buttonStyle(.plain)
    }
}

public extension Color {
    static var mosaelPageBackground: Color {
        #if canImport(UIKit)
        Color(uiColor: .systemGroupedBackground)
        #else
        Color.secondary.opacity(0.06)
        #endif
    }

    static var mosaelPanelBackground: Color {
        #if canImport(UIKit)
        Color(uiColor: .secondarySystemGroupedBackground)
        #else
        Color.secondary.opacity(0.08)
        #endif
    }
}
