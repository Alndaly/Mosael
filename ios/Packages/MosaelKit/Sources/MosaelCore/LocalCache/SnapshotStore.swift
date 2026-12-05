import Foundation

/// 列表快照(ADR 0120 §1、§5):每类列表落盘一份「上次看到的」,进页先显示它,同时后台刷新,回来后整份替换。
///
/// - 一个键一份 JSON:`{formatVersion, savedAt, value}`;
/// - `formatVersion` 跟着 App 构建走(版本号 + 构建号)。读到不一致的、或解不开的,直接删掉当作没有 ——
///   快照不是用户数据,丢一次只是首屏慢一次,**不写迁移、不写兼容分支**;
/// - 读写都在这个 actor 里排队:解码大段对话不占主线程,同一个键先写的不会盖掉后写的。
///
/// 只认「键 → Codable 值」,不知道会话、作品是什么;有哪些键见 `Key` 的静态成员(一处列全)。
public actor SnapshotStore {
    /// 一份快照的键。`folder` 用来把「一类很多份」的(每段对话的消息)放进同一个子目录,好整批清理。
    public struct Key: Hashable, Sendable {
        public let folder: String?
        public let name: String

        init(folder: String? = nil, _ name: String) {
            for segment in [folder, name].compactMap(\.self) {
                precondition(!segment.isEmpty && !segment.contains("/") && segment != "." && segment != "..",
                             "SnapshotStore.Key 的每一段都必须是单段文件名")
            }
            self.folder = folder
            self.name = name
        }
    }

    /// 读出来的一份:值,和它是什么时候存的(界面写「显示的是 HH:mm 的内容」)。
    public struct Snapshot<Value: Sendable>: Sendable {
        public let value: Value
        public let savedAt: Date
    }

    /// 这一版 App 的构建身份。换了构建就当作快照形状可能变了。
    public static let buildIdentity: String = {
        let info = Bundle.main.infoDictionary ?? [:]
        let version = info["CFBundleShortVersionString"] as? String ?? "0"
        let build = info["CFBundleVersion"] as? String ?? "0"
        return "\(version)-\(build)"
    }()

    private struct Envelope<Value: Codable>: Codable {
        let formatVersion: String
        let savedAt: Date
        let value: Value
    }

    private let directory: URL
    private let formatVersion: String
    private let files = FileManager.default
    /// 每个键最后写进去的那份是什么时候的:晚到的旧值不盖新值。
    private var written: [Key: Date] = [:]

    public init(directory: URL, formatVersion: String = SnapshotStore.buildIdentity) {
        self.directory = directory
        self.formatVersion = formatVersion
    }

    /// 读一份;没有、形状不符(换了构建)、或文件坏了都是 nil,后两种顺手删掉。
    public func load<Value: Codable & Sendable>(_ type: Value.Type, for key: Key) -> Snapshot<Value>? {
        let url = location(of: key)
        guard let data = try? Data(contentsOf: url) else { return nil }
        guard let envelope = try? JSONDecoder().decode(Envelope<Value>.self, from: data),
              envelope.formatVersion == formatVersion else {
            try? files.removeItem(at: url)
            return nil
        }
        return Snapshot(value: envelope.value, savedAt: envelope.savedAt)
    }

    /// 存一份。`savedAt` 是这份数据从服务器拿到的时刻;同一个键已经写过更晚的,这份就不写了。
    public func save<Value: Codable & Sendable>(_ value: Value, for key: Key, savedAt: Date = .now) {
        if let last = written[key], last > savedAt { return }
        let url = location(of: key)
        do {
            let data = try JSONEncoder().encode(Envelope(formatVersion: formatVersion, savedAt: savedAt, value: value))
            try files.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try data.write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
            written[key] = savedAt
        } catch {
            //: 写不进去只是下次冷启动看不到这一份,不影响眼前的界面。
        }
    }

    /// 删掉一份(它对应的东西已经不在了)。
    public func remove(_ key: Key) {
        try? files.removeItem(at: location(of: key))
        written[key] = nil
    }

    /// 一个子目录里只留 `names` 这几份,其余删掉(对话列表刷新后,清掉已经不在列表里的那些对话的消息)。
    public func retain(folder: String, names: Set<String>) {
        let folderURL = directory.appending(path: folder, directoryHint: .isDirectory)
        let children = (try? files.contentsOfDirectory(at: folderURL, includingPropertiesForKeys: nil)) ?? []
        for child in children where !names.contains(child.deletingPathExtension().lastPathComponent) {
            try? files.removeItem(at: child)
            written[Key(folder: folder, child.deletingPathExtension().lastPathComponent)] = nil
        }
    }

    /// 所有快照加起来占多少字节。
    public func usage() -> Int {
        guard let enumerator = files.enumerator(at: directory, includingPropertiesForKeys: [.fileSizeKey, .isRegularFileKey]) else {
            return 0
        }
        var total = 0
        for case let url as URL in enumerator {
            let values = try? url.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
            if values?.isRegularFile == true { total += values?.fileSize ?? 0 }
        }
        return total
    }

    /// 全部清空(「清除缓存」、退出登录)。
    public func removeAll() {
        written = [:]
        try? files.removeItem(at: directory)
    }

    private func location(of key: Key) -> URL {
        var url = directory
        if let folder = key.folder { url = url.appending(path: folder, directoryHint: .isDirectory) }
        return url.appending(path: key.name + ".json")
    }
}

// MARK: - 有哪些快照

public extension SnapshotStore.Key {
    /// 工作区列表:离线冷启动时各页要靠它知道有哪几个工作区。
    static let workspaces = Self("workspaces")
    /// 对话列表(所有工作区合并,最近 200 段)。
    static let sessions = Self("sessions")
    /// 每段对话的消息放在这个子目录里,一段一份。
    static let messagesFolder = "messages"
    /// 一段对话最近 200 条消息。
    static func messages(sessionID: String) -> Self { Self(folder: messagesFolder, sessionID) }
    /// 作品流首屏(一个工作区一份)。
    static func works(workspaceID: String) -> Self { Self("works-\(workspaceID)") }
    /// 任务中心的列表(一个工作区一份)。
    static func jobs(workspaceID: String) -> Self { Self("jobs-\(workspaceID)") }
    /// 画板清单(所有工作区合并)。
    static let boards = Self("boards")
    /// 素材库首屏(所有工作区合并,不带筛选时才存)。
    static let assets = Self("assets")
}
