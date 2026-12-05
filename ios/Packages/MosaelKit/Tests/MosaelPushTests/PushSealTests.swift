import CryptoKit
import Foundation
import Testing
import UserNotifications
@testable import MosaelPush

/// 封装格式跑 `contracts/push-seal-cases.json`(后端 `tests/test_remote_notices.py` 跑同一份);改写通知看拆得开 / 拆不开两种。
struct PushSealTests {
    struct Corpus: Decodable {
        struct Case: Decodable {
            let host_public: String
            let device_private: String
            let seal_key: String
            let sealed: String
        }

        let cases: [Case]
    }

    static let corpus: Corpus = {
        let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appending(path: "../../../../../contracts/push-seal-cases.json").standardized
        return try! JSONDecoder().decode(Corpus.self, from: Data(contentsOf: repo))
    }()

    static func key(_ entry: Corpus.Case) throws -> SymmetricKey {
        try PushSeal.key(devicePrivateKey: Data(base64URL: entry.device_private)!, hostPublicKey: Data(base64URL: entry.host_public)!)
    }

    @Test func 契约__手机这一面算出同一把钥匙__拆开电脑封的详情() throws {
        for entry in Self.corpus.cases {
            let key = try Self.key(entry)
            #expect(key.withUnsafeBytes { Data($0) } == Data(base64URL: entry.seal_key))
            let detail = try JSONDecoder().decode(NotificationDetail.self, from: PushSeal.open(entry.sealed, key: key))
            #expect(detail.text(for: ["zh-Hans-CN"])?.title == "海报配色")
            #expect(detail.link == .conversation(workspace: "w-1", id: "s-1"))
        }
    }

    @Test func 改写__拆得开就换上标题_subtitle_正文_分组和点开去哪儿() throws {
        let entry = Self.corpus.cases[0]
        let rewriter = NotificationRewriter(keys: MemorySealKeyStore(try Self.key(entry)), languages: { ["en-US"] })
        let content = plain(sealed: entry.sealed)
        #expect(rewriter.rewrite(content))
        #expect(content.title == "海报配色")
        #expect(content.subtitle == "Studio-Mac · 默认工作区")
        #expect(content.body == "换成了暖色调,标题字号加大。")
        #expect(content.threadIdentifier == "chat:s-1")
        #expect(content.userInfo["sealed"] == nil, "密文拆完就不留在通知里")
        #expect(NotificationLink(userInfo: content.userInfo) == .conversation(workspace: "w-1", id: "s-1"))
    }

    @Test func 改写__没钥匙_钥匙不对_没有密文时原样不动__显示明文层() throws {
        let entry = Self.corpus.cases[0]
        for (keys, sealed) in [(MemorySealKeyStore(), entry.sealed),
                               (MemorySealKeyStore(SymmetricKey(size: .bits256)), entry.sealed),
                               (MemorySealKeyStore(try Self.key(entry)), nil)] as [(MemorySealKeyStore, String?)] {
            let content = plain(sealed: sealed)
            #expect(!NotificationRewriter(keys: keys).rewrite(content))
            #expect(content.title == "Mosael" && content.body == "智能体回复了" && content.threadIdentifier == "replies")
            #expect(NotificationLink(userInfo: content.userInfo) == nil)
        }
    }

    @Test func 点开去哪儿__认不出的形状是_nil() {
        #expect(NotificationLink(userInfo: ["mosael.link": ["to": "work", "workspace": "w", "job": "j"]]) == .work(workspace: "w", job: "j"))
        #expect(NotificationLink(userInfo: ["mosael.link": ["to": "board", "workspace": "w", "id": "b"]]) == nil)
        #expect(NotificationLink(userInfo: ["mosael.link": ["to": "conversation", "workspace": "", "id": "s"]]) == nil)
    }

    private func plain(sealed: String?) -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        content.title = "Mosael"
        content.body = "智能体回复了"
        content.threadIdentifier = "replies"
        if let sealed { content.userInfo = ["sealed": sealed] }
        return content
    }
}
