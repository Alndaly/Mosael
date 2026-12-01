import Foundation
import MosaelAPI
import Observation
import OpenAPIRuntime

/// 登录后的一个工作区(后端 `WorkspaceOut`)。
public struct Workspace: Identifiable, Hashable, Sendable {
    public let id: String
    public let name: String
}

/// App 现在连着哪台服务器、谁登录着、在哪个工作区。**只有这一处**知道这件事;各功能拿 `client` 和 `workspace` 用。
///
/// 和网页端同一个先后(ADR 0114 §1):先认服务器(探活 `/api/health`),再登录;登录换来的 token 进 Keychain,
/// 下次打开直接用;token 失效(401)就退回登录。
@MainActor
@Observable
public final class SessionStore {
    public enum Phase: Equatable {
        /// 还没选服务器。
        case choosingServer
        /// 服务器认过了,等登录。
        case signingIn(ServerAddress)
        /// 登录着。
        case signedIn(StoredSession)
    }

    public private(set) var phase: Phase
    public private(set) var workspaces: [Workspace] = []
    public var workspace: Workspace?

    private let vault: SessionVault
    private let urlSession: URLSession

    public init(vault: SessionVault = KeychainSessionVault(), urlSession: URLSession = .shared) {
        self.vault = vault
        self.urlSession = urlSession
        phase = vault.load().map(Phase.signedIn) ?? .choosingServer
    }

    /// 登录着的这台服务器的客户端;没登录是 nil。
    public var client: Client? {
        guard case let .signedIn(session) = phase else { return nil }
        return MosaelClient.make(server: session.server, token: session.token, session: urlSession)
    }

    /// 认一台服务器:探活通了才往下走。
    public func choose(server: ServerAddress) async throws {
        let client = MosaelClient.make(server: server, session: urlSession)
        do {
            _ = try await client.healthApiHealthGet().ok
        } catch {
            throw MosaelError.unreachable(server.display)
        }
        phase = .signingIn(server)
    }

    public func changeServer() {
        phase = .choosingServer
    }

    public func signIn(username: String, password: String) async throws {
        guard case let .signingIn(server) = phase else { return }
        let client = MosaelClient.make(server: server, session: urlSession)
        let output = try await client.loginApiAuthLoginPost(body: .json(.init(username: username, password: password)))
        switch output {
        case let .ok(ok):
            let auth = try ok.body.json
            let session = StoredSession(
                server: server,
                token: auth.token,
                username: auth.user.username,
                displayName: auth.user.displayName.isEmpty ? auth.user.username : auth.user.displayName
            )
            try vault.save(session)
            phase = .signedIn(session)
            try await loadWorkspaces()
        case let .undocumented(statusCode, payload):
            throw await MosaelError.server(statusCode, detail: payload.detail())
        case .unprocessableContent:
            throw MosaelError.server(422, detail: nil)
        }
    }

    /// 登录后取工作区;没选过就用第一个。token 失效(401)就退回登录。
    public func loadWorkspaces() async throws {
        guard let client, case let .signedIn(session) = phase else { return }
        switch try await client.listWorkspacesApiWorkspacesGet() {
        case let .ok(ok):
            workspaces = try ok.body.json.map { Workspace(id: $0.id, name: $0.name) }
            if workspace == nil || !workspaces.contains(where: { $0.id == workspace?.id }) {
                workspace = workspaces.first
            }
        case let .undocumented(statusCode, payload):
            if statusCode == 401 {
                vault.clear()
                phase = .signingIn(session.server)
            }
            throw await MosaelError.server(statusCode, detail: payload.detail())
        default:
            throw MosaelError.server(500, detail: nil)
        }
    }

    public func signOut() async {
        if let client {
            _ = try? await client.logoutApiAuthLogoutPost()
        }
        vault.clear()
        workspaces = []
        workspace = nil
        if case let .signedIn(session) = phase {
            phase = .signingIn(session.server)
        }
    }
}

/// 给人看的失败:后端说的那句(`detail`,已按界面语言)优先,没有才是我们自己的。
public enum MosaelError: LocalizedError, Equatable {
    case unreachable(String)
    case server(Int, detail: String?)

    public var errorDescription: String? {
        switch self {
        case let .unreachable(server):
            String(localized: "连不上 \(server):确认地址、端口,以及这台设备和它在同一个网络里", bundle: .module)
        case let .server(code, detail):
            detail ?? String(localized: "服务器返回了 \(code)", bundle: .module)
        }
    }
}

extension UndocumentedPayload {
    /// FastAPI 的错误体是 `{"detail": "…"}`;字符串之外的(校验错误的列表)不往界面上摆。
    func detail() async -> String? {
        guard let body, let data = try? await Data(collecting: body, upTo: 64 * 1024) else { return nil }
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? String
    }
}
