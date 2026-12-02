import MosaelCore
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

/// 相册 / 「文件」里挑出来的东西 → 待传的 `AssetUpload.Item`。文件名的后缀和类型跟着系统给的类型走(HEIC 就是 heic,
/// 不硬写成 jpg),素材库、创作页、对话三处共用这一份。
public enum PickedFiles {
    /// 相册里挑的照片 / 视频。读不出来的那一个跳过。
    public static func items(from picks: [PhotosPickerItem]) async -> [AssetUpload.Item] {
        var items: [AssetUpload.Item] = []
        for pick in picks {
            guard let data = try? await pick.loadTransferable(type: Data.self) else { continue }
            let type = pick.supportedContentTypes.first ?? .jpeg
            let base = type.conforms(to: .movie) ? "video" : "photo"
            items.append(AssetUpload.Item(
                data: data,
                filename: "\(base)-\(UUID().uuidString.prefix(8)).\(type.preferredFilenameExtension ?? "jpg")",
                contentType: type.preferredMIMEType ?? "application/octet-stream"
            ))
        }
        return items
    }

    /// 「文件」里选的文件(`fileImporter` 给的是带安全范围的地址,读之前要先申请)。
    public static func item(from url: URL) -> AssetUpload.Item? {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else { return nil }
        let type = UTType(filenameExtension: url.pathExtension)
        return AssetUpload.Item(data: data, filename: url.lastPathComponent,
                                contentType: type?.preferredMIMEType ?? "application/octet-stream")
    }
}
