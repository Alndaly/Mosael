import Foundation
import MosaelAPI
import OpenAPIRuntime

/// 把一个文件传进素材库(和网页端「导入」同一个接口 `/api/assets/import`)。素材库、创作页的参考图、对话的附件都从这里传 ——
/// 一处上传,文件名、类型、报错只写一遍。
public enum AssetUpload {
    /// 一份待传的文件:相册里挑的图 / 视频,或者「文件」里选的任意文件。
    public struct Item: Sendable {
        public let data: Data
        public let filename: String
        public let contentType: String

        public init(data: Data, filename: String, contentType: String) {
            self.data = data
            self.filename = filename
            self.contentType = contentType
        }
    }

    public static func upload(client: Client, workspaceID: String, item: Item) async throws -> AssetSummary {
        let parts: MultipartBody<Components.Schemas.BodyImportAssetApiAssetsImportPost> = [
            .workspaceId(.init(payload: .init(body: HTTPBody(workspaceID)))),
            .file(.init(payload: .init(body: HTTPBody(item.data)), filename: item.filename)),
        ]
        switch try await client.importAssetApiAssetsImportPost(body: .multipartForm(parts)) {
        case let .ok(ok):
            let asset = try ok.body.json
            return AssetSummary(id: asset.id, kind: AssetSummary.Kind(rawValue: asset.kind), name: asset.name,
                                aiGenerated: asset.aiGenerated == true, createdAt: asset.createdAt)
        case let .undocumented(statusCode, payload):
            throw MosaelError.server(statusCode, detail: await payload.detail())
        default:
            throw MosaelError.server(422, detail: nil)
        }
    }
}
