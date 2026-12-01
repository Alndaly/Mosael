import MosaelCore
import SwiftUI

/// 素材的一张图(缩略图 / 预览):带登录态去取(`AssetImageCache`),取到前是一块柔和的底,取不到是一个破图记号 —— 不是一片空白。
public struct AssetImage: View {
    @Environment(SessionStore.self) private var session
    private let assetID: String
    private let variant: AssetImageCache.Variant
    private let contentMode: ContentMode
    @State private var image: Image?
    @State private var broken = false

    public init(_ assetID: String, variant: AssetImageCache.Variant = .thumbnail, contentMode: ContentMode = .fill) {
        self.assetID = assetID
        self.variant = variant
        self.contentMode = contentMode
    }

    public var body: some View {
        ZStack {
            if let image {
                image.resizable().aspectRatio(contentMode: contentMode)
            } else {
                Rectangle().fill(.quaternary)
                if broken {
                    Image(systemName: "photo.badge.exclamationmark").foregroundStyle(.secondary)
                }
            }
        }
        .task(id: assetID + variant.rawValue) { await load() }
    }

    private func load() async {
        guard case let .signedIn(stored) = session.phase else { return }
        do {
            let data = try await AssetImageCache.shared.data(server: stored.server, token: stored.token, assetID: assetID, variant: variant)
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
