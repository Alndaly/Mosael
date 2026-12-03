import MosaelCore
import MosaelUI
import SwiftUI

/// 连上「我的 Mosael」(ADR 0114 §2、ADR 0115):三条路,一屏一件事。
///
/// - **用 MosaelCloud 账号连自己的电脑**(主路):登录 Cloud → 选电脑 → 第一次在电脑上点「允许」(两边显示同一串配对码);
/// - **扫电脑上的二维码**:同一个 Wi‑Fi 里、不需要 Cloud 账号;
/// - **填服务器地址**:团队服务器,或模拟器里的本机桌面版。
///
/// 每一屏:品牌、一组输入、一颗主按钮;失败原因用对面说的那句,紧贴在按钮上面。不一进来就弹键盘。没有底部分页 —— 登录之前没有分区可去。
public struct ConnectView: View {
    @Environment(SessionStore.self) private var session
    @State private var address = ""
    @State private var username = ""
    @State private var password = ""
    @State private var email = ""
    @State private var phone = ""
    @State private var code = ""
    @State private var method: CloudMethod = .password
    @State private var codeSent = false
    @State private var sendingCode = false
    /// 重新发码前还要等几秒(和桌面版一样,60 秒)。
    @State private var cooldown = 0
    @State private var cloudAddress = ""
    @State private var otherCloud = false
    @State private var working = false
    @State private var scanning = false
    @State private var failure: String?
    @FocusState private var focus: Field?

    private enum Field { case address, username, password, email, phone, code, cloud }

    /// 登录 Cloud 的三种方式,和桌面版「设置 → Cloud 账号」一致。
    private enum CloudMethod: CaseIterable {
        case password, sms, email

        var title: String {
            switch self {
            case .password: String(localized: "密码", bundle: .module)
            case .sms: String(localized: "手机验证码", bundle: .module)
            case .email: String(localized: "邮箱验证码", bundle: .module)
            }
        }
    }

    public init() {}

    /// 一屏分上下两块:品牌在上三分之一,这一步要做的事(主按钮、输入)贴在下面、拇指够得着的地方 ——
    /// 不再全挤在屏幕上半截、下面空一大片。品牌下面的空白是上面的两倍(两个弹簧);屏幕不够高(小屏、键盘弹起)时
    /// 空白先收,再滚动。
    public var body: some View {
        GeometryReader { screen in
            ScrollView {
                VStack(spacing: 0) {
                    Spacer(minLength: Spacing.section)
                    header
                    Spacer(minLength: Spacing.section)
                    Spacer(minLength: 0)
                    Group {
                        switch session.phase {
                        case .welcome, .signedIn, .cloudOnly: welcome
                        case .enteringServer: serverStep
                        case let .signingIn(server): signInStep(server)
                        case let .cloudSignIn(cloud): cloudStep(cloud)
                        case .cloudCode: codeStep
                        case let .choosingHost(signedIn): hostStep(signedIn)
                        case let .pairing(hostName, code): pairingStep(hostName: hostName, code: code)
                        case let .joining(hostName): joiningStep(hostName: hostName)
                        }
                    }
                    .transition(.opacity.combined(with: .move(edge: .trailing)))
                }
                .padding(.horizontal, 24)
                .padding(.bottom, Spacing.section)
                .frame(maxWidth: 520, minHeight: screen.size.height)
                .frame(maxWidth: .infinity)
                .dismissesKeyboardOnBackgroundTap()
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .background(Color(.systemGroupedBackground))
        .tint(.mosaelAccent)
        .disabled(working && !isPairing)
        .animation(.smooth, value: session.phase)
        .onChange(of: session.phase) { _, _ in failure = nil }
        .sheet(isPresented: $scanning) {
            QRScanner { invite in Task { await session.join(invite, deviceName: ThisDevice.name) } }
        }
    }

    private var isPairing: Bool {
        if case .pairing = session.phase { true } else { false }
    }

    // MARK: - 几屏

    private var header: some View {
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
    }

    private var welcome: some View {
        VStack(spacing: Spacing.section) {
            if let notice = session.notice {
                Label(notice, systemImage: "exclamationmark.triangle.fill")
                    .font(.footnote)
                    .foregroundStyle(.red)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Spacing.inline)
            }
            //: 登录着 Cloud(选电脑时点了返回、或在「我的」页断开了电脑):不再要人重新登录,直接去选电脑。
            if let login = session.cloudLogin {
                PrimaryButton(String(localized: "选择电脑", bundle: .module), working: working, enabled: true) {
                    session.dismissNotice()
                    run { try await session.chooseHost() }
                }
                Text("已登录 MosaelCloud(\(login.cloud.display))", bundle: .module)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, Spacing.block)
            } else {
                PrimaryButton(String(localized: "用 MosaelCloud 账号登录", bundle: .module), working: false, enabled: true) {
                    session.dismissNotice()
                    session.startCloud()
                }
                Text("登录电脑上用的同一个账号,就能连到你自己的电脑;内容端到端加密。", bundle: .module)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, Spacing.block)
            }
            //: 两条次要的路叠在主按钮下面:同一个形状(文字按钮)、同一种分量。竖着放 —— 并排时英文会折成两行。
            VStack(spacing: Spacing.section) {
                Button {
                    session.dismissNotice()
                    scanning = true
                } label: {
                    Label(String(localized: "扫电脑上的二维码", bundle: .module), systemImage: "qrcode.viewfinder")
                }
                Button {
                    session.dismissNotice()
                    session.enterServer()
                } label: {
                    Label(String(localized: "填服务器地址", bundle: .module), systemImage: "server.rack")
                }
            }
            .font(.subheadline.weight(.medium))
            .padding(.top, Spacing.block)
        }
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
                        .onSubmit(connectServer)
                }
            }
            failureLine
            PrimaryButton(String(localized: "连接", bundle: .module), working: working, enabled: ServerAddress(address) != nil, action: connectServer)
            Text("团队服务器的地址;模拟器里可以直接连本机桌面版(127.0.0.1:8800)。", bundle: .module)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .padding(.horizontal, Spacing.block)
            BackButton { session.back() }
        }
    }

    private func signInStep(_ server: ServerAddress) -> some View {
        VStack(spacing: Spacing.section) {
            ConfirmedLine(text: server.display) { session.enterServer() }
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
                        .onSubmit(signInServer)
                }
            }
            failureLine
            PrimaryButton(String(localized: "登录", bundle: .module), working: working,
                          enabled: !username.isEmpty && !password.isEmpty, action: signInServer)
        }
    }

    private func cloudStep(_ cloud: ServerAddress) -> some View {
        VStack(spacing: Spacing.section) {
            Picker(selection: $method) {
                ForEach(CloudMethod.allCases, id: \.self) { Text($0.title).tag($0) }
            } label: {
                EmptyView()
            }
            .pickerStyle(.segmented)
            .onChange(of: method) { _, _ in
                code = ""
                codeSent = false
                failure = nil
            }
            FieldGroup {
                switch method {
                case .password:
                    FieldRow(symbol: "person") {
                        TextField(String(localized: "邮箱或手机号", bundle: .module), text: $email)
                            .textContentType(.username)
                            .keyboardType(.emailAddress)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($focus, equals: .email)
                            .submitLabel(.next)
                            .onSubmit { focus = .password }
                    }
                    Divider().padding(.leading, 44)
                    FieldRow(symbol: "lock") {
                        SecureField(String(localized: "密码", bundle: .module), text: $password)
                            .textContentType(.password)
                            .focused($focus, equals: .password)
                            .submitLabel(.go)
                            .onSubmit(signInCloud)
                    }
                case .sms:
                    FieldRow(symbol: "iphone") {
                        TextField(String(localized: "手机号", bundle: .module), text: $phone)
                            .textContentType(.telephoneNumber)
                            .keyboardType(.phonePad)
                            .focused($focus, equals: .phone)
                    }
                    Divider().padding(.leading, 44)
                    codeRow(recipient: phone)
                case .email:
                    FieldRow(symbol: "envelope") {
                        TextField(String(localized: "邮箱", bundle: .module), text: $email)
                            .textContentType(.username)
                            .keyboardType(.emailAddress)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($focus, equals: .email)
                    }
                    Divider().padding(.leading, 44)
                    codeRow(recipient: email)
                }
                if otherCloud {
                    Divider().padding(.leading, 44)
                    FieldRow(symbol: "cloud") {
                        TextField(String(localized: "Cloud 地址", bundle: .module), text: $cloudAddress,
                                  prompt: Text(verbatim: cloud.display))
                            .keyboardType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($focus, equals: .cloud)
                    }
                }
            }
            if codeSent {
                Text(method == .sms ? String(localized: "短信验证码已发出,请查收手机(10 分钟内有效)。", bundle: .module)
                                    : String(localized: "验证码已发出,请查收邮箱(10 分钟内有效)。", bundle: .module))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Spacing.inline)
            }
            failureLine
            PrimaryButton(method == .password ? String(localized: "登录", bundle: .module) : String(localized: "验证并登录", bundle: .module),
                          working: working, enabled: canSignInCloud, action: signInCloud)
            HStack {
                BackButton { session.back() }
                Spacer()
                if !otherCloud {
                    Button(String(localized: "其他 Cloud 地址", bundle: .module)) { otherCloud = true }
                        .font(.footnote)
                }
            }
        }
    }

    /// 验证码那一行:右边是「发送验证码」,发过之后倒数 60 秒才能再发。
    private func codeRow(recipient: String) -> some View {
        FieldRow(symbol: "number") {
            TextField(String(localized: "六位验证码", bundle: .module), text: $code)
                .textContentType(.oneTimeCode)
                .keyboardType(.numberPad)
                .focused($focus, equals: .code)
            Button(cooldown > 0 ? String(localized: "重新发送(\(cooldown)s)", bundle: .module)
                                : String(localized: "发送验证码", bundle: .module)) {
                sendCloudCode(to: recipient)
            }
            .font(.subheadline.weight(.medium))
            .disabled(recipient.trimmingCharacters(in: .whitespaces).isEmpty || cooldown > 0 || sendingCode || working)
        }
    }

    private var codeStep: some View {
        VStack(spacing: Spacing.section) {
            Text("这个账号开了双因素认证:输入认证器里的六位数。", bundle: .module)
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            FieldGroup {
                FieldRow(symbol: "number") {
                    TextField(String(localized: "六位验证码", bundle: .module), text: $code)
                        .textContentType(.oneTimeCode)
                        .keyboardType(.numberPad)
                        .focused($focus, equals: .code)
                }
            }
            failureLine
            PrimaryButton(String(localized: "验证", bundle: .module), working: working,
                          enabled: code.trimmingCharacters(in: .whitespaces).count >= 6, action: verifyCode)
            BackButton { session.back() }
        }
    }

    private func hostStep(_ signedIn: CloudSignedIn) -> some View {
        VStack(spacing: Spacing.section) {
            if signedIn.hosts.isEmpty {
                Text("账号下还没有能连的电脑。在电脑上打开 Mosael 的「设置 → 连接手机」,打开「允许我的其他设备连接」。", bundle: .module)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
            } else {
                FieldGroup {
                    ForEach(Array(signedIn.hosts.enumerated()), id: \.element.id) { index, host in
                        if index > 0 { Divider().padding(.leading, 44) }
                        Button { connectHost(host) } label: { HostRow(host: host) }
                            .buttonStyle(.plain)
                            .disabled(!host.online)
                    }
                }
            }
            failureLine
            HStack {
                BackButton { session.back() }
                Spacer()
                Button(String(localized: "刷新", bundle: .module)) { run { try await session.refreshHosts() } }
                    .font(.subheadline.weight(.medium))
            }
            //: 返回只是回到起点,账号还登录着;要换账号得明说。
            Button(String(localized: "退出 Cloud 账号", bundle: .module), role: .destructive) {
                run { await session.signOutOfCloud() }
            }
            .font(.footnote)
        }
    }

    private func pairingStep(hostName: String, code: String) -> some View {
        VStack(spacing: Spacing.section) {
            Text("在「\(hostName)」上点「允许」", bundle: .module)
                .font(.headline)
            Text(code)
                .font(.system(.largeTitle, design: .monospaced, weight: .semibold))
                .tracking(4)
                .padding(.vertical, Spacing.block)
            Text("电脑上会显示同样的六位数。两边一致再允许。", bundle: .module)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            ProgressView().padding(.top, Spacing.block)
        }
    }

    private func joiningStep(hostName: String) -> some View {
        VStack(spacing: Spacing.section) {
            Text("正在连接「\(hostName)」", bundle: .module)
                .font(.headline)
            ProgressView().padding(.vertical, Spacing.block)
            Text("手机和电脑要在同一个 Wi‑Fi 里。", bundle: .module)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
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

    // MARK: - 动作

    private func connectServer() {
        guard let server = ServerAddress(address) else { return }
        run { try await session.choose(server: server) }
    }

    private func signInServer() {
        guard !username.isEmpty, !password.isEmpty else { return }
        run {
            try await session.signIn(username: username, password: password)
            password = ""
        }
    }

    private var canSignInCloud: Bool {
        switch method {
        case .password: !email.isEmpty && !password.isEmpty
        case .sms, .email: codeSent && code.trimmingCharacters(in: .whitespaces).count >= 6
        }
    }

    private func signInCloud() {
        guard canSignInCloud else { return }
        if otherCloud, let custom = ServerAddress(cloudAddress) { session.startCloud(custom) }
        let credential: CloudAccount.Credential = switch method {
        case .password: .password(identifier: email.trimmingCharacters(in: .whitespaces), password: password)
        case .sms: .code(.sms, to: phone.trimmingCharacters(in: .whitespaces), code: code.trimmingCharacters(in: .whitespaces))
        case .email: .code(.email, to: email.trimmingCharacters(in: .whitespaces), code: code.trimmingCharacters(in: .whitespaces))
        }
        run {
            try await session.signInCloud(with: credential, deviceName: ThisDevice.name)
            password = ""
            code = ""
        }
    }

    private func sendCloudCode(to recipient: String) {
        if otherCloud, let custom = ServerAddress(cloudAddress) { session.startCloud(custom) }
        let channel: CloudAccount.CodeChannel = method == .sms ? .sms : .email
        //: 发码不锁整屏(不走 `run`):只有这颗按钮在忙,人可以接着改号码;发出去之后光标直接落到验证码框。
        failure = nil
        sendingCode = true
        Task {
            defer { sendingCode = false }
            do {
                try await session.sendCloudCode(via: channel, to: recipient.trimmingCharacters(in: .whitespaces))
                codeSent = true
                startCooldown()
                focus = .code
            } catch {
                failure = error.userMessage
            }
        }
    }

    /// 倒数自己跑,不占着 `working`(那会把整屏禁用一分钟)。
    private func startCooldown() {
        cooldown = 60
        Task {
            while cooldown > 0 {
                try? await Task.sleep(for: .seconds(1))
                cooldown -= 1
            }
        }
    }

    private func verifyCode() {
        run { try await session.verifyCloud(code: code.trimmingCharacters(in: .whitespaces), deviceName: ThisDevice.name) }
    }

    private func connectHost(_ host: RemoteHost) {
        run { try await session.connect(host: host, deviceName: ThisDevice.name) }
    }

    private func run(_ work: @escaping @MainActor () async throws -> Void) {
        failure = nil
        working = true
        focus = nil
        Task {
            defer { working = false }
            do { try await work() } catch { failure = error.userMessage }
        }
    }

}

// MARK: - 小块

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

/// 账号下的一台电脑:在线的可以点,不在线的说上次什么时候在。
struct HostRow: View {
    let host: RemoteHost

    var body: some View {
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

/// 上一步认过的东西缩成一行(对勾 + 名字 + 「更换」)。
private struct ConfirmedLine: View {
    let text: String
    let change: () -> Void

    var body: some View {
        HStack(spacing: Spacing.block) {
            Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
            Text(text).font(.subheadline.weight(.medium))
            Spacer()
            Button(String(localized: "更换", bundle: .module), action: change)
                .font(.subheadline)
        }
        .padding(.horizontal, Spacing.inline)
    }
}

private struct BackButton: View {
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(String(localized: "返回", bundle: .module), systemImage: "chevron.left")
        }
        .font(.subheadline)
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
