import Foundation
import OpenAPIRuntime

/// 后端时间的读法:**没带时区的就是 UTC**(带了就照它的),秒后面可以有小数。
///
/// 和网页端 `frontend/src/lib/time.ts` 的 `parseServerTime` 同一条规矩 —— 后端存的是 UTC、序列化时常常不带 `Z`,
/// 按本地时间读就差了八小时。生成的客户端默认只认带时区的 ISO-8601,这里换成它。
public struct ServerDateTranscoder: DateTranscoder {
    public init() {}

    public func encode(_ date: Date) throws -> String {
        date.formatted(.iso8601.year().month().day().time(includingFractionalSeconds: true).timeZone(separator: .omitted))
    }

    public func decode(_ text: String) throws -> Date {
        guard let date = ServerTime.parse(text) else {
            throw DecodingError.dataCorrupted(.init(codingPath: [], debugDescription: "不是后端的时间格式:\(text)"))
        }
        return date
    }
}

public enum ServerTime {
    /// `2026-10-08T03:00:00`、`2026-10-08T03:00:00.123456`、`2026-10-08T03:00:00Z`、`…+08:00` 都认。
    public static func parse(_ text: String) -> Date? {
        let zoned = text.hasSuffix("Z") || text.range(of: #"[+-]\d\d:?\d\d$"#, options: .regularExpression) != nil
        let value = zoned ? text : text + "Z"
        let fractional = Date.ISO8601FormatStyle(includingFractionalSeconds: true)
        return (try? fractional.parse(value)) ?? (try? Date.ISO8601FormatStyle().parse(value))
    }
}
