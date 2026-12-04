import MosaelCore
import MosaelUI
import SwiftUI

/// Cloud-only 时的账号页:账号本身、连接电脑的入口和退出。没有任务流可看,不硬塞一张空任务表。
public struct CloudAccountView: View {
    @Environment(SessionStore.self) private var session
    @State private var failure: String?
    @State private var confirmingCloudSignOut = false

    public init() {}

    public var body: some View {
        NavigationStack {
            List {
                Section {
                    HStack(spacing: Spacing.section) {
                        Image(systemName: "person.crop.circle.fill")
                            .font(.system(size: 44))
                            .foregroundStyle(Color.mosaelAccent)
                        VStack(alignment: .leading, spacing: Spacing.inline / 2) {
                            Text("MosaelCloud 账号", bundle: .module).font(.headline)
                            if let login = session.cloudLogin {
                                if let account = login.account {
                                    Text(verbatim: account).font(.subheadline)
                                }
                                Text(verbatim: login.cloud.display)
                                    .font(.footnote)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                }

                Section {
                    Button {
                        Task {
                            do { try await session.chooseHost() } catch { failure = error.userMessage }
                        }
                    } label: {
                        Label(String(localized: "连接电脑", bundle: .module), systemImage: "desktopcomputer")
                    }
                    Button {
                        session.enterServer()
                    } label: {
                        Label(String(localized: "连接服务器", bundle: .module), systemImage: "server.rack")
                    }
                } header: {
                    Text("连接", bundle: .module)
                }

                if let failure {
                    Section {
                        Label(failure, systemImage: "exclamationmark.triangle.fill")
                            .font(.footnote)
                            .foregroundStyle(.red)
                    }
                }

                Section {
                    Button(role: .destructive) {
                        confirmingCloudSignOut = true
                    } label: {
                        Label(String(localized: "退出 Cloud 账号", bundle: .module),
                              systemImage: "rectangle.portrait.and.arrow.right")
                    }
                    .confirmationDialog(String(localized: "退出 Cloud 账号?", bundle: .module),
                                        isPresented: $confirmingCloudSignOut, titleVisibility: .visible) {
                        Button(String(localized: "退出 Cloud 账号", bundle: .module), role: .destructive) {
                            Task { await session.signOutOfCloud() }
                        }
                    } message: {
                        Text("退出后,这台手机不会再从云端发现你的电脑。", bundle: .module)
                    }
                }
            }
            .navigationTitle(Text("我的", bundle: .module))
            .navigationBarTitleDisplayMode(.inline)
        }
        .tint(.mosaelAccent)
    }
}
