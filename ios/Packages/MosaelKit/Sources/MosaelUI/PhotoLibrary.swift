import Foundation
#if canImport(Photos)
import Photos
#endif

/// 往系统相册里存东西。**只有系统说写进去了才算成功**:此前用 `UIImageWriteToSavedPhotosAlbum` 不接回调、调完就提示「已存到相册」,
/// 用户拒绝了相册权限也照样说成功(维护者真机反馈)。
///
/// 只要「仅添加」权限(`.addOnly`,对应 Info.plist 的 `NSPhotoLibraryAddUsageDescription`):存作品不需要读用户的相册。
/// 存的是原文件的字节(`PHAssetCreationRequest` 按数据建),格式和画质不被 `UIImage` 重新编码一遍。
public enum PhotoLibrary {
    public enum Failure: LocalizedError, Equatable {
        /// 用户拒绝过、或被家长控制 / 设备管理限制:只能去「设置」里打开。
        case denied
        case failed(String)

        public var errorDescription: String? {
            switch self {
            case .denied: String(localized: "没有相册权限,作品没有存进去。到「设置」里允许 Mosael 添加照片后再试。", bundle: .module)
            case let .failed(reason): reason
            }
        }
    }

    public enum Kind: Sendable {
        case photo, video
    }

    /// 存一份图片 / 视频的原始字节。第一次用会弹系统的权限询问;被拒抛 `.denied`,写入失败抛 `.failed`。
    public static func save(_ data: Data, as kind: Kind) async throws {
        #if canImport(Photos) && os(iOS)
        guard await authorized() else { throw Failure.denied }
        do {
            try await PHPhotoLibrary.shared().performChanges {
                let request = PHAssetCreationRequest.forAsset()
                request.addResource(with: kind == .photo ? .photo : .video, data: data, options: nil)
            }
        } catch {
            throw Failure.failed(error.localizedDescription)
        }
        #else
        throw Failure.failed("Photos is not available on this platform")
        #endif
    }

    #if canImport(Photos) && os(iOS)
    private static func authorized() async -> Bool {
        var status = PHPhotoLibrary.authorizationStatus(for: .addOnly)
        if status == .notDetermined {
            status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
        }
        return status == .authorized || status == .limited
    }
    #endif
}
