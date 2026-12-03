import MosaelCore
import SwiftUI

/// 素材的一张图(缩略图 / 预览):带登录态去取(`AssetImageCache`),取到前是一块柔和的底,取不到是一个破图记号 —— 不是一片空白。
public struct AssetImage: View {
    @Environment(SessionStore.self) private var session
    private let assetID: String
    private let variant: AssetImageCache.Variant
    private let contentMode: ContentMode
    /// 取到图之前占多大。详情页的大图没有别的固定尺寸,不给比例的话骨架会先塌成一条线,
    /// 图到了再把版面撑开 —— 那一下跳动比多等半秒更明显。缩略图有父格子的尺寸,不用给。
    private let placeholderAspectRatio: CGFloat?
    @State private var image: Image?
    @State private var broken = false

    public init(
        _ assetID: String,
        variant: AssetImageCache.Variant = .thumbnail,
        contentMode: ContentMode = .fill,
        placeholderAspectRatio: CGFloat? = nil
    ) {
        self.assetID = assetID
        self.variant = variant
        self.contentMode = contentMode
        self.placeholderAspectRatio = placeholderAspectRatio
    }

    public var body: some View {
        ZStack {
            if let image {
                image.resizable().aspectRatio(contentMode: contentMode)
            } else {
                if let placeholderAspectRatio {
                    SkeletonBlock(cornerRadius: 0)
                        .aspectRatio(placeholderAspectRatio, contentMode: .fit)
                } else {
                    SkeletonBlock(cornerRadius: 0)
                }
                if broken {
                    Image(systemName: "photo.badge.exclamationmark").foregroundStyle(.secondary)
                }
            }
        }
        .task(id: assetID + variant.rawValue) { await load() }
    }

    private func load() async {
        guard let connection = session.connection else { return }
        do {
            let data = try await AssetImageCache.shared.data(connection: connection, assetID: assetID, variant: variant)
            #if canImport(UIKit)
            if let ui = UIImage(data: data) { image = Image(uiImage: ui) } else { broken = true }
            #else
            if let ns = NSImage(data: data) { image = Image(nsImage: ns) } else { broken = true }
            #endif
        } catch {
            broken = true
        }
    }
}
