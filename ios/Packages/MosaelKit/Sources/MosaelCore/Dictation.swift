import Foundation
import MosaelAPI
import OpenAPIRuntime

/// 输入框里的听写:把一小段录音交给 `/api/asr/dictate`,拿回一句话。**不建任务、不入素材库** ——
/// 用户要的是「把我说的话填进去」,不是留下一串几秒钟的录音(后端同一份说明见 `routes/asr.py`)。
public enum Dictation {
    /// 一小段录音转成文字。`filename` 只是让后端认出容器格式,内容仍是用户刚录的那一段。
    public static func transcribe(client: Client, audio: Data, filename: String = "dictation.m4a") async throws -> String {
        let parts: MultipartBody<Components.Schemas.BodyDictateApiAsrDictatePost> = [
            .clip(.init(payload: .init(body: HTTPBody(audio)), filename: filename)),
        ]
        switch try await client.dictateApiAsrDictatePost(body: .multipartForm(parts)) {
        case let .ok(ok):
            return try ok.body.json.additionalProperties["text"] ?? ""
        case let .undocumented(statusCode, payload):
            throw MosaelError.server(statusCode, detail: await payload.detail())
        default:
            throw MosaelError.server(422, detail: nil)
        }
    }
}
