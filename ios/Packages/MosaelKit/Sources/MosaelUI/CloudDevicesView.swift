import MosaelCore
import SwiftUI

/// 登录 MosaelCloud 之后、还没有/暂时不连电脑时的设备页。
///
/// 电脑只是账号下的一台设备,不是进 App 的门:没有电脑也能看账号、刷新设备、之后再连。
public struct CloudDevicesView: View {
    @Environment(SessionStore.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var hosts: [RemoteHost] = []
    @State private var loading = true
    @State private var connectingID: String?
    @State private var failure: String?
    private let showsClose: Bool

    public init(showsClose: Bool = false) {
        self.showsClose = showsClose
    }

    public var body: some View {
        NavigationStack {
            List {
                if let login = session.cloudLogin {
                    Section {
                        HStack(spacing: Spacing.section) {
                            Image(systemName: "cloud.fill")
                                .font(.system(size: 40))
                                .foregroundStyle(Color.mosaelAccent)
                            VStack(alignment: .leading, spacing: Spacing.inline / 2) {
                                Text("MosaelCloud", bundle: .module).font(.headline)
                                Text(verbatim: login.cloud.display)
                                    .font(.footnote)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                }

                Section {
                    if loading, hosts.isEmpty {
                        ForEach(0..<2, id: \.self) { _ in
                            HStack(spacing: Spacing.section) {
                                SkeletonBlock(cornerRadius: 6).frame(width: 20, height: 20)
                                VStack(alignment: .leading, spacing: 6) {
                                    SkeletonBlock(cornerRadius: 4).frame(width: 120, height: 14)
                                    SkeletonBlock(cornerRadius: 4).frame(width: 72, height: 11)
                                }
                            }
                            .padding(.vertical, Spacing.inline)
                        }
                    } else if hosts.isEmpty {
                        VStack(alignment: .leading, spacing: Spacing.block) {
                            Label(String(localized: "还没有可连接的电脑", bundle: .module),
                                  systemImage: "desktopcomputer")
                                .font(.headline)
                            Text("在电脑上打开 Mosael,进入「设置 → 连接手机」,打开「允许我的其他设备连接」。之后回到这里刷新。", bundle: .module)
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                        .padding(.vertical, Spacing.inline)
                    } else {
                        ForEach(hosts) { host in
                            Button {
                                connect(host)
                            } label: {
                                HostRow(host: host)
                            }
                            .buttonStyle(.plain)
                            .disabled(!host.online || connectingID != nil)
                            .overlay(alignment: .trailing) {
                                if connectingID == host.id {
                                    ProgressView().padding(.trailing, Spacing.section + 4)
                                }
                            }
                        }
                    }
                } header: {
                    Text("我的电脑", bundle: .module)
                } footer: {
                    if !hosts.isEmpty {
                        Text("选择一台在线的电脑,第一次连接要在电脑上点一次「允许」。", bundle: .module)
                    }
                }

                if let failure {
                    Section {
                        Label(failure, systemImage: "exclamationmark.triangle.fill")
                            .font(.footnote)
                            .foregroundStyle(.red)
                    }
                }
            }
            .navigationTitle(Text("设备", bundle: .module))
            //: Cloud-only 页也是 App 内页面:用 inline 标题,不要 List 默认的大标题把首行往下推一截。
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if showsClose {
                    ToolbarItem(placement: .topBarLeading) {
                        Button(String(localized: "关闭", bundle: .module)) { dismiss() }
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Task { await refresh() }
                    } label: {
                        if loading { ProgressView() } else { Image(systemName: "arrow.clockwise") }
                    }
                    .disabled(loading || connectingID != nil)
                    .accessibilityLabel(Text("刷新设备", bundle: .module))
                }
            }
            .task { await refresh() }
            .refreshable { await refresh() }
            .onChange(of: session.phase) { _, phase in
                //: 从「我的」以 sheet 打开时,连上电脑就收起列表;作为独立设备页时 dismiss 不做事。
                if case .signedIn = phase { dismiss() }
            }
        }
        .tint(.mosaelAccent)
    }

    private func refresh() async {
        guard let login = session.cloudLogin else { return }
        loading = true
        defer { loading = false }
        do {
            hosts = try await CloudAccount.hosts(cloud: login.cloud, deviceToken: login.deviceToken)
            failure = nil
        } catch {
            failure = error.userMessage
        }
    }

    private func connect(_ host: RemoteHost) {
        guard host.online else { return }
        connectingID = host.id
        failure = nil
        Task {
            defer { connectingID = nil }
            do {
                try await session.connect(host: host, deviceName: ThisDevice.name)
            } catch {
                failure = error.userMessage
            }
        }
    }
}
