import MosaelCore
import SwiftUI

/// 「未连接 · 显示的是 HH:mm 的内容」(ADR 0120):列表显示着快照而这一轮刷新因为连不上失败时,挂在列表上方的一行。
///
/// 只有一行字和一个图标:不加框、不加底色 —— 它说明的是下面那份内容「是什么时候的」,不是又一块要看的东西。
/// 不是今天的内容带上日期。没连不上时(`freshness.offlineSince == nil`)什么都不画,调用处不必判断。
public struct OfflineNotice: View {
    private let since: Date?

    public init(_ freshness: Freshness) {
        since = freshness.offlineSince
    }

    public var body: some View {
        if let since {
            Label {
                Text("未连接 · 显示的是 \(Self.moment(since)) 的内容", bundle: .module)
            } icon: {
                Image(systemName: "wifi.slash")
            }
            .font(.footnote)
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            .transition(.opacity)
        }
    }

    private static func moment(_ date: Date) -> String {
        date.formatted(date: Calendar.current.isDateInToday(date) ? .omitted : .abbreviated, time: .shortened)
    }
}
