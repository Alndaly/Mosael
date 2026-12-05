import Foundation

/// 旧消息里模型把 DeepSeek DSML 工具调用写进正文时,展示前扣掉。
///
/// 新轮次由 sidecar 的 DSML recovery 处理;这里只负责已经落库的历史消息。标记可能是
/// `<｜｜​DSML｜｜ calls>`、`<｜​DSML｜function_calls>` 或带空格 / ASCII 的变体。
public enum DSMLText {
    private static let invoke = try! NSRegularExpression(
        pattern: #"<[^>]*DSML[^>]*invoke[^>]*>[\s\S]*?</[^>]*DSML[^>]*invoke\s*>"#,
        options: [.caseInsensitive]
    )
    private static let tags = try! NSRegularExpression(
        pattern: #"<[^>]*DSML[^>]*>"#,
        options: [.caseInsensitive]
    )
    private static let blankLines = try! NSRegularExpression(pattern: #"\n{3,}"#)

    public static func strip(_ text: String) -> String {
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        let withoutInvokes = invoke.stringByReplacingMatches(in: text, options: [], range: range, withTemplate: "")
        let range2 = NSRange(withoutInvokes.startIndex..<withoutInvokes.endIndex, in: withoutInvokes)
        let withoutTags = tags.stringByReplacingMatches(in: withoutInvokes, options: [], range: range2, withTemplate: "")
        let finalRange = NSRange(withoutTags.startIndex..<withoutTags.endIndex, in: withoutTags)
        return blankLines.stringByReplacingMatches(in: withoutTags, options: [], range: finalRange, withTemplate: "\n\n")
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
