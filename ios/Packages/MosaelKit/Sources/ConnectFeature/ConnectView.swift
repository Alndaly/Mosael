import MosaelCore
import MosaelUI
import SwiftUI

/// 连服务器、登录(ADR 0114 §1):先认服务器(探活),再登录 —— 和网页端 `ServerPicker` 在登录页之前同一个先后。
///
/// 一屏一件事:品牌、一组输入、一颗主按钮。没选服务器时只问地址;认过了只问账号,地址缩成一行、旁边「更换」。
/// 不一进来就弹键盘(先让人看清这是哪儿);失败原因用后端说的那句,紧贴在按钮上面。没有底部分页 —— 登录之前没有分区可去。
public struct ConnectView: View {
    @Environment(SessionStore.self) private var session
    @State private var address = ""
    @State private var username = ""
    @State private var password = ""
    @State private var working = false
    @State private var failure: String?
    @FocusState private var focus: Field?

    private enum Field { case address, username, password }

    public init() {}

    public var body: some View {
        ScrollView {
            VStack(spacing: 28) {
                VStack(spacing: Spacing.section) {
                    Image("BrandMark", bundle: .module)
                        .resizable()
                        .frame(width: 76, height: 76)
                        .clipShape(.rect(cornerRadius: 18))
                        .shadow(color: .black.opacity(0.12), radius: 12, y: 6)
                    VStack(spacing: Spacing.inline) {
                        Text(verbatim: "Mosael").font(.largeTitle.weight(.bold))
                        Text("连上你的 Mosael,随时随地接着创作", bundle: .module)
                            .font(.callout)
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                    }
                }
                .padding(.top, 72)

                switch session.phase {
                case .choosingServer, .signedIn:
                    serverStep
                case let .signingIn(server):
                    signInStep(server)
                }
            }
            .padding(.horizontal, 24)
            .frame(maxWidth: 520)
            .frame(maxWidth: .infinity)
            .dismissesKeyboardOnBackgroundTap()
        }
        .scrollDismissesKeyboard(.interactively)
        .background(Color(.systemGroupedBackground))
        .tint(.mosaelAccent)
        .disabled(working)
        .animation(.smooth, value: session.phase)
    }

    private var serverStep: some View {
        VStack(spacing: Spacing.section) {
            FieldGroup {
                FieldRow(symbol: "server.rack") {
                    TextField(String(localized: "服务器地址", bundle: .module), text: $address,
                              prompt: Text("127.0.0.1:8800 或 team.example.com", bundle: .module))
                        .textContentType(.URL)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .focused($focus, equals: .address)
                        .submitLabel(.go)
                        .onSubmit(connect)
                }
            }
            failureLine
            PrimaryButton(String(localized: "连接", bundle: .module), working: working, enabled: ServerAddress(address) != nil, action: connect)
            Text("模拟器里可以直接连本机桌面版(127.0.0.1:8800);真机请填团队服务器地址。用 MosaelCloud 账号连自己的电脑即将支持。", bundle: .module)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .padding(.horizontal, Spacing.block)
        }
        .transition(.opacity.combined(with: .move(edge: .trailing)))
    }

    private func signInStep(_ server: ServerAddress) -> some View {
        VStack(spacing: Spacing.section) {
            HStack(spacing: Spacing.block) {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                Text(server.display).font(.subheadline.weight(.medium))
                Spacer()
                Button(String(localized: "更换", bundle: .module)) {
                    failure = nil
                    session.changeServer()
                }
                .font(.subheadline)
            }
            .padding(.horizontal, Spacing.inline)
            FieldGroup {
                FieldRow(symbol: "person") {
                    TextField(String(localized: "用户名", bundle: .module), text: $username)
                        .textContentType(.username)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .focused($focus, equals: .username)
                        .submitLabel(.next)
                        .onSubmit { focus = .password }
                }
                Divider().padding(.leading, 44)
                FieldRow(symbol: "lock") {
                    SecureField(String(localized: "密码", bundle: .module), text: $password)
                        .textContentType(.password)
                        .focused($focus, equals: .password)
                        .submitLabel(.go)
                        .onSubmit(signIn)
                }
            }
            failureLine
            PrimaryButton(String(localized: "登录", bundle: .module), working: working,
                          enabled: !username.isEmpty && !password.isEmpty, action: signIn)
        }
        .transition(.opacity.combined(with: .move(edge: .trailing)))
    }

    @ViewBuilder private var failureLine: some View {
        if let failure {
            Label(failure, systemImage: "exclamationmark.triangle.fill")
                .font(.footnote)
                .foregroundStyle(.red)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, Spacing.inline)
        }
    }

    private func connect() {
        guard let server = ServerAddress(address) else { return }
        run { try await session.choose(server: server) }
    }

    private func signIn() {
        guard !username.isEmpty, !password.isEmpty else { return }
        run {
            try await session.signIn(username: username, password: password)
            password = ""
        }
    }

    private func run(_ work: @escaping @MainActor () async throws -> Void) {
        failure = nil
        working = true
        focus = nil
        Task {
            defer { working = false }
            do { try await work() } catch { failure = error.localizedDescription }
        }
    }
}

/// 一组输入:一块圆角的次级面,里面几行、行间一条分隔线 —— 不再给每一行各画一个框。
private struct FieldGroup<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: 0) { content }
            .background(Color(.secondarySystemGroupedBackground), in: .rect(cornerRadius: 16))
    }
}

/// 一行输入:左边一个淡色图标说这是什么,右边是输入框。
private struct FieldRow<Content: View>: View {
    let symbol: String
    @ViewBuilder let content: Content

    var body: some View {
        HStack(spacing: Spacing.section) {
            Image(systemName: symbol)
                .foregroundStyle(.secondary)
                .frame(width: 20)
            content
        }
        .padding(.horizontal, Spacing.section + 4)
        .frame(minHeight: 52)
    }
}

/// 整宽的主按钮(这一屏唯一的一颗)。
private struct PrimaryButton: View {
    let title: String
    let working: Bool
    let enabled: Bool
    let action: () -> Void

    init(_ title: String, working: Bool, enabled: Bool, action: @escaping () -> Void) {
        self.title = title
        self.working = working
        self.enabled = enabled
        self.action = action
    }

    var body: some View {
        Button(action: action) {
            ZStack {
                Text(title).opacity(working ? 0 : 1)
                if working { ProgressView().tint(.white) }
            }
            .font(.headline)
            .frame(maxWidth: .infinity)
            .frame(height: 52)
        }
        .buttonStyle(.glassProminent)
        .disabled(!enabled || working)
    }
}
