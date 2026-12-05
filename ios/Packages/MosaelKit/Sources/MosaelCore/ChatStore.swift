import Foundation
import MosaelAPI
import Observation

/// 一条对话(后端 `AgentSessionOut` 里要的那几格)。
public struct ChatSession: Identifiable, Hashable, Codable, Sendable {
    public let id: String
    public let title: String
    /// 它住在哪儿(AI Studio、某个项目、某块画板……,ADR 0044):列表上第二行。
    public let place: String
    /// 这条对话属于哪个工作区。手机默认可能停在较新的工作区,而电脑的历史在另一个工作区;
    /// 列表合并所有工作区时,这一行负责让人看出它来自哪儿。
    public let workspaceID: String
    public let workspaceName: String
    public let running: Bool
    public let updatedAt: Date
    /// 它在列表里的位置(后端给的游标):翻下一页时把这一页最后一段的它传回去。
    public let cursor: String
}

/// 一轮回复里的一个过程步骤(思考 / 工具调用)。实时流和落库后的 payload.timeline 用同一种形状。
public struct TurnStep: Identifiable, Hashable, Codable, Sendable {
    public enum Kind: String, Codable, Sendable {
        case thinking, tool
    }

    public let id: String
    public let kind: Kind
    public let title: String
    public let detail: String
    public let running: Bool
    public let failed: Bool
    public let duration: Double?
    /// 这次工具调用的输入 / 输出(展开时看)。思考步骤为空。
    public let args: String?
    public let result: String?

    public init(id: String, kind: Kind, title: String, detail: String,
                running: Bool, failed: Bool, duration: Double?,
                args: String? = nil, result: String? = nil) {
        self.id = id
        self.kind = kind
        self.title = title
        self.detail = detail
        self.running = running
        self.failed = failed
        self.duration = duration
        self.args = args
        self.result = result
    }
}

/// 一轮回复里的一个渲染块:旁白文字,或一段连续的过程(思考 / 工具)。
/// 顺序与电脑端 `turnBlocks` 一致:文字留在它出现的位置,不把整轮过程拉到正文前面。
public struct TurnBlock: Identifiable, Hashable, Codable, Sendable {
    public enum Kind: String, Codable, Sendable {
        case text, steps
    }

    public let id: String
    public let kind: Kind
    public let text: String
    public let steps: [TurnStep]

    public init(id: String, kind: Kind, text: String = "", steps: [TurnStep] = []) {
        self.id = id
        self.kind = kind
        self.text = text
        self.steps = steps
    }

    /// 一段连续工具的摘要用时:和电脑端 ToolStepGroup 的 total 同一口径。
    public var duration: Double? {
        let values = steps.compactMap(\.duration)
        return values.isEmpty ? nil : values.reduce(0, +)
    }

    /// 没有时间线的老消息把整轮过程画成一段;这一段的展开键。优先用第一个工具调用的 id(全局唯一),
    /// 流着的和落库后的是同一个键。
    public static func legacyKey(_ steps: [TurnStep]) -> String {
        "steps-\((steps.first { $0.kind == .tool } ?? steps.first)?.id ?? "empty")"
    }
}

/// 对话里的一句。
public struct ChatMessage: Identifiable, Hashable, Codable, Sendable {
    public enum Role: String, Codable, Sendable {
        case user, assistant, tool, system
    }

    public let id: String
    public let role: Role
    public let content: String
    public let error: String?
    public let createdAt: Date
    /// 这一轮的过程(工具调用 / 思考)。实时流里从 SSE 来,落库后从 payload.timeline 来。
    public let steps: [TurnStep]
    /// 时间线的有序块(旁白 / 过程)。有它时按它画,正文不再单独占一条气泡。
    public let blocks: [TurnBlock]
    /// 这一轮的总用时(`payload.usage.duration_seconds`),写进过程摘要。
    public let durationSeconds: Double?
    /// 这一轮的计量:总数与输入 / 输出拆分,来自 `payload.usage.metering`。
    public let inputTokens: Int?
    public let outputTokens: Int?
    public let totalTokens: Int?
    /// 这一轮的花费(`payload.usage.cost`);未定价 / 免费时为空。
    public let costMicros: Int?
    public let currency: String?

    /// 有东西可看:正文、过程、附件标记或报错。这一轮还在跑时,后端先落一行空的助手消息占位 —— 它不画成一个空气泡。
    public var hasContent: Bool {
        !content.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || error != nil || !steps.isEmpty
            || blocks.contains { $0.kind == .text && !$0.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    }
}

/// 正在回复的这一段(SSE 的快照):还没出字时 `text` 是空的,界面画「回复中」。一轮回复里每做一次工具调用,段号加一。
public struct LiveReply: Equatable, Sendable {
    public let segment: Int
    public let text: String
    public let steps: [TurnStep]
    public let blocks: [TurnBlock]

    public init(segment: Int, text: String, steps: [TurnStep], blocks: [TurnBlock] = []) {
        self.segment = segment
        self.text = text
        self.steps = steps
        self.blocks = blocks
    }
}

/// 对话(ADR 0114 §6 第 3 步):会话列表、一条会话的消息、发一句。和 AI Studio「对话」同一份数据(`/api/agent/*`)。
///
/// 回复是逐字流(SSE,`/stream`,和网页端同一条):每一帧是这一段到此为止的全文(快照),换段说明上一段已经落库。
/// 一条流只属于一轮;这一轮收尾后会话还在跑(回执、答完问题会接着起一轮),就接上下一轮的流。
@MainActor
@Observable
public final class ChatStore {
    private struct Conversation {
        var messages: [ChatMessage] = []
        var live: LiveReply?
        var replying = false
        /// 第一次取消息有结果了(成功或失败),或者摆上了快照。之前是「还在取」(画骨架),之后空着才是「真没有」。
        var loaded = false
        var freshness: Freshness = .empty
    }

    public private(set) var sessions: [ChatSession] = []
    /// 每条会话各存一份消息 / 流 / 是否在回复。正在跟的一轮属于它自己的会话,
    /// 不能因为用户切到另一条对话,就把那一轮的过程画到当前这条上。
    private var conversations: [String: Conversation] = [:]
    /// 正在后台跟流的会话(不是自己刚发消息那一条,那条由 `send` 自己跟)。
    private var resuming: [String: Task<Void, Never>] = [:]
    /// 界面当前打开的那一条。所有 `messages / live / replying` 只读它。
    public private(set) var openedSession: String?

    public var messages: [ChatMessage] {
        openedSession.flatMap { conversations[$0]?.messages } ?? []
    }

    /// 正在回复的那一段;不在回复时是 nil。
    public var live: LiveReply? {
        openedSession.flatMap { conversations[$0]?.live }
    }

    public var replying: Bool {
        openedSession.flatMap { conversations[$0]?.replying } ?? false
    }

    /// 打开着的这条对话第一页消息到过了没有。`openedSession` 一打开就设上,不能拿它判断「还在取」——
    /// 此前就是这么判断的,骨架一帧都没画出来过,进对话先是一片空白。
    public var transcriptLoaded: Bool {
        openedSession.flatMap { conversations[$0]?.loaded } ?? false
    }

    /// 打开着的这条对话显示的是不是快照、连没连上(ADR 0120)。
    public var transcriptFreshness: Freshness {
        openedSession.flatMap { conversations[$0]?.freshness } ?? .empty
    }

    /// 画出来的那几句:不含还在跑那一轮的空占位。
    public var transcript: [ChatMessage] { messages.filter(\.hasContent) }
    public private(set) var failure: String?

    /// 列表到过了(或摆上了快照):之前空着是「还在取」(画骨架),之后空着才是「真没有」。
    public private(set) var sessionsLoaded = false
    /// 对话列表显示的是不是快照、连没连上(ADR 0120)。
    public private(set) var sessionsFreshness: Freshness = .empty
    /// 一页几条。后端单页最多 200;这里把**所有页**都取完,手机上的列表才是电脑上的全部历史,
    /// 而不是「最近的 50 段」。200 是后端上限,页数因此最少。
    static let pageSize = 200
    /// 快照只存这么多:对话列表最近 200 段、每段对话最近 200 条消息(ADR 0120 §4),不随历史增长。
    static let snapshotLimit = 200

    public init() {}

    /// 从头取**所有工作区**的全部会话(进页面、下拉刷新、新建之后)。
    ///
    /// 以前只取当前工作区第一页,滚到底才由列表尾行触发下一页。手机默认会停在较新的工作区,
    /// 而电脑上的历史常在另一个工作区,于是看起来「只有手机上建的对话」。现在按 200/页把所有
    /// 工作区的所有分页都取完,再按最近更新排一次;同一段被共享到多个工作区时按 id 去重。
    ///
    /// 手里还什么都没有时先摆上次的快照(ADR 0120):断网冷启动看到的是上次的列表,而不是骨架。
    public func refreshSessions(connection: Connection, workspaces: [Workspace]) async {
        let snapshots = connection.cache.snapshots
        if sessionsFreshness == .empty, let snapshot = await snapshots.load([ChatSession].self, for: .sessions) {
            sessions = snapshot.value
            sessionsFreshness = .cached(asOf: snapshot.savedAt)
            sessionsLoaded = true
        }
        var collected: [ChatSession] = []
        var lastError: Error?
        var failedWorkspaces = 0
        //: 已经有列表时,后台刷新失败只保留旧列表:连接抖一下不该用一条红字打断正在看的会话。
        let hadSessions = sessionsLoaded && !sessions.isEmpty
        let fetchedAt = Date.now
        for workspace in workspaces {
            var before: String?
            do {
                while true {
                    let rows = try await page(client: connection.client, workspace: workspace, before: before)
                    collected += rows.filter { row in !collected.contains { $0.id == row.id } }
                    guard rows.count == Self.pageSize, let cursor = rows.last?.cursor else { break }
                    before = cursor
                }
            } catch {
                //: 一个工作区取不到,不该把别的已经取到的整批丢掉。
                lastError = error
                failedWorkspaces += 1
            }
        }
        defer { sessionsLoaded = true }
        if let lastError, failedWorkspaces == workspaces.count {
            //: 一个都没取到(断网、通道断开):手里的列表原样留着,不拿空列表盖掉快照。
            sessionsFreshness = sessionsFreshness.failed(lastError)
            failure = hadSessions ? nil : lastError.userMessage
            return
        }
        sessions = collected.sorted { $0.updatedAt > $1.updatedAt }
        sessionsFreshness = .live(asOf: fetchedAt)
        if lastError == nil || hadSessions { failure = nil } else { failure = lastError?.userMessage }
        //: 有工作区没取到时这份列表是残缺的,不存成快照(下次冷启动宁可看上一份完整的)。
        guard lastError == nil else { return }
        let kept = Array(sessions.prefix(Self.snapshotLimit))
        await snapshots.save(kept, for: .sessions, savedAt: fetchedAt)
        //: 不在列表里的对话(删了、或挤出最近 200 段)的消息快照一起清掉。
        await snapshots.retain(folder: SnapshotStore.Key.messagesFolder, names: Set(kept.map(\.id)))
    }

    private func page(client: Client, workspace: Workspace, before: String?) async throws -> [ChatSession] {
        let rows = try await client.listAgentSessionsApiAgentSessionsGet(
            query: .init(workspaceId: workspace.id, before: before, limit: Self.pageSize)
        ).ok.body.json
        return rows.map {
            ChatSession(id: $0.id, title: $0.title.isEmpty ? $0.homeName : $0.title, place: $0.homeName,
                        workspaceID: workspace.id, workspaceName: workspace.name,
                        running: $0.status == "running", updatedAt: $0.updatedAt, cursor: $0.cursor)
        }
    }

    /// 把这次失败交出去(界面弹一次轻提示)并清掉,不在页面上一直挂着。
    public func takeFailure() -> String? {
        defer { failure = nil }
        return failure
    }

    /// 新开一条 AI Studio 里的对话。
    public func newSession(client: Client, workspaceID: String) async throws -> String {
        let body = Components.Schemas.AgentSessionCreate(workspaceId: workspaceID, home: .init(kind: .studio))
        let session = try await client.createAgentSessionApiAgentSessionsPost(body: .json(body)).ok.body.json
        return session.id
    }

    /// 打开一条对话:手里还没有它的消息就先摆上次的快照(没有快照才画骨架气泡),再去取最新的。
    public func open(connection: Connection, sessionID: String) async {
        openedSession = sessionID
        update(sessionID) { _ in }
        if conversations[sessionID]?.freshness == .empty,
           let snapshot = await connection.cache.snapshots.load([ChatMessage].self, for: .messages(sessionID: sessionID)),
           conversations[sessionID]?.freshness == .empty {
            update(sessionID) {
                $0.messages = snapshot.value
                $0.loaded = true
                $0.freshness = .cached(asOf: snapshot.savedAt)
            }
        }
        await load(connection: connection, sessionID: sessionID)
    }

    /// 打开一条已经在跑的会话(它可能是电脑上发起的,也可能是手机离开后又回来):
    /// 接着跟它的 SSE;否则界面只能看到落库的半截消息,永远等不到正在流的这一段。
    public func resume(connection: Connection, sessionID: String) async {
        guard resuming[sessionID] == nil, conversations[sessionID]?.replying != true else { return }
        guard let session = try? await connection.client.getAgentSessionApiAgentSessionsSessionIdGet(
            path: .init(sessionId: sessionID)
        ).ok.body.json, session.status == "running" else { return }

        update(sessionID) {
            $0.replying = true
            if $0.live == nil { $0.live = LiveReply(segment: 0, text: "", steps: [], blocks: []) }
        }
        resuming[sessionID] = Task { [weak self] in
            guard let self else { return }
            defer {
                self.resuming[sessionID] = nil
                self.update(sessionID) {
                    $0.replying = false
                    $0.live = nil
                }
            }
            while !Task.isCancelled {
                await self.follow(connection: connection, sessionID: sessionID)
                await self.load(connection: connection, sessionID: sessionID)
                guard let current = try? await connection.client.getAgentSessionApiAgentSessionsSessionIdGet(
                    path: .init(sessionId: sessionID)
                ).ok.body.json, current.status == "running" else { break }
                self.update(sessionID) { $0.live = LiveReply(segment: 0, text: "", steps: [], blocks: []) }
            }
        }
    }

    /// 只更新指定会话的落库消息,不改变当前打开的会话 —— 后台那一条在跑完 / 换段时
    /// 不能把用户正在看的另一条顶掉。取到了就把最近 200 条存成这段对话的快照。
    private func load(connection: Connection, sessionID: String) async {
        let hadMessages = !(conversations[sessionID]?.messages.isEmpty ?? true)
        let fetchedAt = Date.now
        do {
            let rows = try await connection.client.listAgentMessagesApiAgentSessionsSessionIdMessagesGet(
                path: .init(sessionId: sessionID)
            ).ok.body.json
            let loaded: [ChatMessage] = rows.compactMap { row in
                guard let role = ChatMessage.Role(rawValue: row.role), role == .user || role == .assistant else { return nil }
                let usage = usage(from: row.payload)
                return ChatMessage(id: row.id, role: role, content: row.content, error: row.error,
                                   createdAt: row.createdAt, steps: steps(from: row.payload),
                                   blocks: blocks(from: row.payload),
                                   durationSeconds: usage.duration, inputTokens: usage.inputTokens,
                                   outputTokens: usage.outputTokens, totalTokens: usage.totalTokens,
                                   costMicros: usage.costMicros, currency: usage.currency)
            }
            update(sessionID) {
                $0.messages = loaded
                $0.loaded = true
                $0.freshness = .live(asOf: fetchedAt)
            }
            failure = nil
            await connection.cache.snapshots.save(Array(loaded.suffix(Self.snapshotLimit)),
                                                  for: .messages(sessionID: sessionID), savedAt: fetchedAt)
        } catch {
            //: 已经有一份消息时,这次只是刷新失败;保留旧的,别把整段对话变成一条报错。
            if !hadMessages { failure = error.userMessage }
            //: 读不到也结束骨架:报错走轻提示,界面停在空对话上,而不是一直闪。
            update(sessionID) {
                $0.loaded = true
                $0.freshness = $0.freshness.failed(error)
            }
        }
    }

    private func update(_ sessionID: String, _ body: (inout Conversation) -> Void) {
        //: 必须整体重新赋值,不能只做 `conversations[id] = state` 的下标写:
        //: `@Observable` 记录的是这个存储属性的访问/替换,下标 in-place 写不会通知界面。
        var next = conversations
        var state = next[sessionID] ?? Conversation()
        body(&state)
        next[sessionID] = state
        conversations = next
    }

    /// 发一句(可带附件,见 `ChatAttachment`),逐字跟到会话停下来。
    public func send(connection: Connection, sessionID: String, text: String, attachments: [ChatAttachment] = []) async {
        let client = connection.client
        let content = (text + attachments.map(\.token).joined()).trimmingCharacters(in: .whitespacesAndNewlines)
        do {
            _ = try await client.postAgentMessageApiAgentSessionsSessionIdMessagesPost(
                path: .init(sessionId: sessionID), body: .json(.init(content: content))
            ).ok
        } catch {
            failure = error.userMessage
            return
        }
        update(sessionID) {
            $0.replying = true
            $0.live = LiveReply(segment: 0, text: "", steps: [], blocks: [])
        }
        defer {
            update(sessionID) {
                $0.replying = false
                $0.live = nil
            }
        }
        await load(connection: connection, sessionID: sessionID)
        while !Task.isCancelled {
            await follow(connection: connection, sessionID: sessionID)
            await load(connection: connection, sessionID: sessionID)
            guard let session = try? await client.getAgentSessionApiAgentSessionsSessionIdGet(path: .init(sessionId: sessionID)).ok.body.json,
                  session.status == "running" else { break }
            update(sessionID) { $0.live = LiveReply(segment: 0, text: "", steps: [], blocks: []) }
        }
    }

    /// 跟一轮的逐字流,到这一轮收尾(或流断了)为止。
    private func follow(connection: Connection, sessionID: String) async {
        do {
            for try await data in try await connection.events(path: "api/agent/sessions/\(sessionID)/stream") {
                guard let frame = try? JSONDecoder().decode(StreamFrame.self, from: data) else { continue }
                if let current = conversations[sessionID]?.live, frame.segment != current.segment {
                    await load(connection: connection, sessionID: sessionID)  // 上一段已经落库,从库里补上
                }
                update(sessionID) {
                    let timeline = frame.timeline ?? []
                    $0.live = LiveReply(segment: frame.segment, text: frame.text,
                                        steps: timeline.enumerated().compactMap { step(from: $1, index: $0) },
                                        blocks: blocks(from: timeline))
                }
                if frame.done { return }
            }
        } catch {
            //: 流断了(换网络、通道重连):退一步隔一会儿再看会话,调用方会接着接流。
            try? await Task.sleep(for: .seconds(1))
        }
    }

    /// 工具参数 / 结果 → 展开里可读的一段。太长的结果只留开头,不把一条消息撑成几屏。
    private func pretty(_ value: Any?) -> String? {
        guard let value else { return nil }
        let object: Any
        if let record = value as? [String: Any],
           let details = record["details"] as? [String: Any],
           let data = details["data"] {
            object = data
        } else {
            object = value
        }
        guard JSONSerialization.isValidJSONObject(object) else { return nil }
        guard let data = try? JSONSerialization.data(withJSONObject: object, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]),
              var text = String(data: data, encoding: .utf8) else { return nil }
        text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.count > 4_000 { text = String(text.prefix(4_000)) + "\n…" }
        return text.isEmpty ? nil : text
    }

    private struct MessageUsage {
        var duration: Double?
        var inputTokens: Int?
        var outputTokens: Int?
        var totalTokens: Int?
        var costMicros: Int?
        var currency: String?
    }

    /// 落库消息的 `payload.usage`:耗时、metering 的 token 拆分、以及算出来的花费。
    private func usage(from payload: Components.Schemas.AgentMessageOut.PayloadPayload) -> MessageUsage {
        guard let usage = payload.additionalProperties.value["usage"] as? [String: Any] else {
            return MessageUsage()
        }
        let metering = usage["metering"] as? [String: Any] ?? [:]
        let input = (metering["input_tokens"] as? NSNumber)?.intValue
        let output = (metering["output_tokens"] as? NSNumber)?.intValue
        let total = (metering["total_tokens"] as? NSNumber)?.intValue ?? input.flatMap { i in output.map { i + $0 } }
        let cost = usage["cost"] as? [String: Any]
        return MessageUsage(
            duration: usage["duration_seconds"] as? Double,
            inputTokens: input,
            outputTokens: output,
            totalTokens: total,
            costMicros: (cost?["cost_micros"] as? NSNumber)?.intValue,
            currency: cost?["currency"] as? String
        )
    }

    /// 落库消息的 `payload.timeline` → 过程步骤。payload 是任意 JSON,只取 UI 需要的三样。
    private func steps(from payload: Components.Schemas.AgentMessageOut.PayloadPayload) -> [TurnStep] {
        guard let timeline = payload.additionalProperties.value["timeline"] as? [[String: Any]] else { return [] }
        return timeline.enumerated().compactMap { index, item in
            let type = item["type"] as? String ?? ""
            if type == "thinking" {
                let text = (item["text"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                guard !text.isEmpty else { return nil }
                return TurnStep(id: "thinking-\(index)", kind: .thinking,
                                title: (item["done"] as? Bool) == false ? "思考中" : "思考",
                                detail: text, running: (item["done"] as? Bool) == false, failed: false,
                                duration: item["duration_seconds"] as? Double)
            }
            guard type == "tool" || type == "subtool",
                  let tool = item["tool"] as? [String: Any] else { return nil }
            let status = tool["status"] as? String ?? "running"
            let usage = tool["usage"] as? [String: Any]
            return TurnStep(
                id: tool["id"] as? String ?? "tool-\(index)",
                kind: .tool,
                title: (tool["name"] as? String ?? "工具").replacingOccurrences(of: "_", with: " "),
                detail: status == "running" ? "正在运行" : (status == "error" ? "失败" : ""),
                running: status == "running", failed: status == "error",
                duration: usage?["duration_seconds"] as? Double,
                args: pretty(tool["args"]), result: pretty(tool["result"])
            )
        }
    }

    /// `/stream` 的一帧(后端 `AgentStreamEvent` 里要的那几格)。
    private struct StreamFrame: Decodable {
        let text: String
        let segment: Int
        let done: Bool
        let timeline: [RawStep]?
    }

    private struct RawStep: Decodable {
        let type: String
        let text: String?
        let done: Bool?
        let durationSeconds: Double?
        let tool: RawTool?

        enum CodingKeys: String, CodingKey {
            case type, text, done, tool
            case durationSeconds = "duration_seconds"
        }
    }

    private struct RawTool: Decodable {
        let id: String?
        let name: String?
        let status: String?
        let usage: RawUsage?
        let args: JSONValue?
        let result: JSONValue?
    }

    /// 流里的工具参数 / 结果是任意 JSON;解成可再序列化的值,展开时和落库消息同一套显示。
    private enum JSONValue: Decodable {
        case object([String: JSONValue])
        case array([JSONValue])
        case string(String)
        case number(Double)
        case bool(Bool)
        case null

        init(from decoder: any Decoder) throws {
            let container = try decoder.singleValueContainer()
            if container.decodeNil() {
                self = .null
            } else if let value = try? container.decode(Bool.self) {
                self = .bool(value)
            } else if let value = try? container.decode(Double.self) {
                self = .number(value)
            } else if let value = try? container.decode(String.self) {
                self = .string(value)
            } else if let value = try? container.decode([String: JSONValue].self) {
                self = .object(value)
            } else {
                self = .array(try container.decode([JSONValue].self))
            }
        }

        var any: Any {
            switch self {
            case let .object(value): value.mapValues(\.any)
            case let .array(value): value.map(\.any)
            case let .string(value): value
            case let .number(value): value
            case let .bool(value): value
            case .null: NSNull()
            }
        }
    }

    private struct RawUsage: Decodable {
        let durationSeconds: Double?

        enum CodingKeys: String, CodingKey {
            case durationSeconds = "duration_seconds"
        }
    }

    /// 落库时间线的一格 → TurnStep(和流里的 `step(from:RawStep)` 同一套显示)。
    private func step(from item: [String: Any], index: Int) -> TurnStep? {
        let type = item["type"] as? String ?? ""
        if type == "thinking" {
            let text = (item["text"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !text.isEmpty else { return nil }
            return TurnStep(id: "thinking-\(index)", kind: .thinking,
                            title: (item["done"] as? Bool) == false ? "思考中" : "思考",
                            detail: text, running: (item["done"] as? Bool) == false, failed: false,
                            duration: item["duration_seconds"] as? Double)
        }
        guard type == "tool" || type == "subtool", let tool = item["tool"] as? [String: Any] else { return nil }
        let status = tool["status"] as? String ?? "running"
        let usage = tool["usage"] as? [String: Any]
        return TurnStep(
            id: tool["id"] as? String ?? "tool-\(index)",
            kind: .tool,
            title: (tool["name"] as? String ?? "工具").replacingOccurrences(of: "_", with: " "),
            detail: status == "running" ? "正在运行" : (status == "error" ? "失败" : ""),
            running: status == "running", failed: status == "error",
            duration: usage?["duration_seconds"] as? Double,
            args: pretty(tool["args"]), result: pretty(tool["result"])
        )
    }

    /// 落库消息的时间线 → 有序块(和流里同一条规则,见 `TimelineItem.blocks`)。
    private func blocks(from payload: Components.Schemas.AgentMessageOut.PayloadPayload) -> [TurnBlock] {
        guard let timeline = payload.additionalProperties.value["timeline"] as? [[String: Any]] else { return [] }
        return TimelineItem.blocks(timeline.enumerated().map { index, item in
            (item["type"] as? String) == "text"
                ? .text((item["text"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines))
                : step(from: item, index: index).map(TimelineItem.step) ?? .skipped
        })
    }

    /// 流里的时间线 → 有序块(和落库消息同一条规则)。
    private func blocks(from timeline: [RawStep]) -> [TurnBlock] {
        TimelineItem.blocks(timeline.enumerated().map { index, raw in
            raw.type == "text"
                ? .text((raw.text ?? "").trimmingCharacters(in: .whitespacesAndNewlines))
                : step(from: raw, index: index).map(TimelineItem.step) ?? .skipped
        })
    }

    private func step(from raw: RawStep, index: Int) -> TurnStep? {
        if raw.type == "thinking" {
            let text = (raw.text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !text.isEmpty else { return nil }
            return TurnStep(id: "thinking-\(index)", kind: .thinking,
                            title: raw.done == false ? "思考中" : "思考",
                            detail: text, running: raw.done == false, failed: false, duration: raw.durationSeconds)
        }
        guard raw.type == "tool" || raw.type == "subtool", let tool = raw.tool else { return nil }
        let status = tool.status ?? "running"
        return TurnStep(
            id: tool.id ?? "tool-\(index)",
            kind: .tool,
            title: (tool.name ?? "工具").replacingOccurrences(of: "_", with: " "),
            detail: status == "running" ? "正在运行" : (status == "error" ? "失败" : ""),
            running: status == "running", failed: status == "error",
            duration: tool.usage?.durationSeconds,
            args: pretty(tool.args?.any), result: pretty(tool.result?.any)
        )
    }
}

/// 时间线的一格。落库的 `payload.timeline` 和流里的 `timeline` 先解成同一种形状,再由**同一个**函数分块 ——
/// 两边分出来的块、块的 id 一模一样:正在流的这一轮落库后,点开的过程不会因为 id 换了而自己收起来。
enum TimelineItem {
    case text(String)
    case step(TurnStep)
    /// 认不出 / 空的那一格:不画,但占着下标(下标是块 id 的一部分,两边要数得一样)。
    case skipped

    /// 一段连续工具按 8 个一段切(和电脑端 STEP_GROUP_SIZE 一致),文字 / 思考把它们打断,停在各自真实的位置。
    ///
    /// **块的 id 在这一轮里唯一、并且不随流的进度变**:工具段用这一段**第一个工具调用的 id**(智能体给的,全局唯一);
    /// 文字和思考用它在时间线里的下标。此前工具段用「段内起点」当 id —— 同一轮里每一段工具都叫 `…-tools-0`,
    /// 点开一段其余几段跟着开,`ForEach` 也因为 id 重复画乱;流里的块又叫 `live-…`,落库后换了 id,点开的过程自己收起,
    /// 下一轮的过程反倒一出来就是开着的。
    static func blocks(_ items: [TimelineItem]) -> [TurnBlock] {
        var result: [TurnBlock] = []
        var tools: [TurnStep] = []
        func flushTools() {
            for start in stride(from: 0, to: tools.count, by: 8) {
                let slice = Array(tools[start..<min(start + 8, tools.count)])
                result.append(TurnBlock(id: "tools-\(slice[0].id)", kind: .steps, steps: slice))
            }
            tools = []
        }
        for (index, item) in items.enumerated() {
            switch item {
            case let .text(text):
                guard !text.isEmpty else { continue }
                flushTools()
                result.append(TurnBlock(id: "text-\(index)", kind: .text, text: text))
            case let .step(step) where step.kind == .tool:
                tools.append(step)
            case let .step(step):
                flushTools()
                result.append(TurnBlock(id: "step-\(index)", kind: .steps, steps: [step]))
            case .skipped:
                continue
            }
        }
        flushTools()
        return result
    }
}
