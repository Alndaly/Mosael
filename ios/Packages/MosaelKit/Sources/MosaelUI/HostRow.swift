import MosaelCore
import SwiftUI

/// 账号下的一台电脑:在线的可以点,不在线的说上次什么时候在。
public struct HostRow: View {
    let host: RemoteHost

    public init(host: RemoteHost) { self.host = host }

    public var body: some View {
        HStack(spacing: Spacing.section) {
            Image(systemName: "desktopcomputer")
                .foregroundStyle(host.online ? Color.mosaelAccent : .secondary)
                .frame(width: 20)
            VStack(alignment: .leading, spacing: 2) {
                Text(host.name).foregroundStyle(host.online ? .primary : .secondary)
                Group {
                    if host.online {
                        Text("在线", bundle: .module)
                    } else if let seen = host.lastSeenAt {
                        Text("上次在线 \(seen.formatted(.relative(presentation: .named)))", bundle: .module)
                    } else {
                        Text("不在线", bundle: .module)
                    }
                }
                .font(.footnote)
                .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            if host.online {
                Image(systemName: "chevron.right").font(.footnote).foregroundStyle(.tertiary)
            }
        }
        .padding(.horizontal, Spacing.section + 4)
        .frame(minHeight: 60)
        .contentShape(.rect)
    }
}

