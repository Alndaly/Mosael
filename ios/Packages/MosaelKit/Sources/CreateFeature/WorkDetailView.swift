import MosaelCore
import MosaelUI
import SwiftUI

/// 点开一件作品:大图(双指放大)、它是照哪句话哪个模型出的,以及接着做的几件事 —— 再来一次、存到相册。
/// 「拿它做视频 / 当参考图」这类接着创作的动作放在下一步(要先有图生视频的入口)。
struct WorkDetailView: View {
    @Environment(SessionStore.self) private var session
    let item: GenerationItem
    let studio: StudioStore
    @State private var working = false
    @State private var note: String?
    @State private var zoom: CGFloat = 1

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Spacing.section) {
                if let cover = item.coverAssetID {
                    AssetImage(cover, variant: .preview, contentMode: .fit)
                        .clipShape(.rect(cornerRadius: 14))
                        .scaleEffect(zoom)
                        .gesture(MagnifyGesture().onChanged { zoom = max(1, $0.magnification) }.onEnded { _ in
                            withAnimation(.smooth) { zoom = 1 }
                        })
                } else {
                    WorkCard(item: item)
                }
                VStack(alignment: .leading, spacing: Spacing.inline) {
                    Text(item.prompt.isEmpty ? String(localized: "(没有提示词)", bundle: .module) : item.prompt)
                        .font(.body)
                        .textSelection(.enabled)
                    Text("\(item.modelLabel) · \(item.createdAt.formatted(.relative(presentation: .named)))")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
                if let note {
                    Text(note).font(.footnote).foregroundStyle(.secondary)
                }
            }
            .padding(Spacing.section)
        }
        .navigationBarTitleDisplayMode(.inline)
        //: 看一件作品时满屏给它;底栏换成这件作品自己的动作(再来一次、存到相册),不和分区栏叠两层。
        .toolbarVisibility(.hidden, for: .tabBar)
        .toolbar {
            ToolbarItemGroup(placement: .bottomBar) {
                Button {
                    again()
                } label: {
                    Label(String(localized: "再来一次", bundle: .module), systemImage: "arrow.clockwise")
                }
                .disabled(!item.repeatable || working)
                Spacer()
                if let cover = item.coverAssetID, item.kind == .image {
                    Button {
                        save(cover)
                    } label: {
                        Label(String(localized: "存到相册", bundle: .module), systemImage: "square.and.arrow.down")
                    }
                    .disabled(working)
                }
            }
        }
    }

    private func again() {
        guard let client = session.client, let workspace = session.workspace else { return }
        working = true
        Task {
            defer { working = false }
            do {
                try await studio.again(client: client, workspaceID: workspace.id, item: item)
                note = String(localized: "已经发出去了,新的一张会出现在作品流里", bundle: .module)
            } catch {
                note = error.localizedDescription
            }
        }
    }

    private func save(_ assetID: String) {
        guard case let .signedIn(stored) = session.phase else { return }
        working = true
        Task {
            defer { working = false }
            do {
                let data = try await AssetImageCache.shared.data(server: stored.server, token: stored.token, assetID: assetID, variant: .preview)
                #if canImport(UIKit)
                guard let image = UIImage(data: data) else { return }
                UIImageWriteToSavedPhotosAlbum(image, nil, nil, nil)
                note = String(localized: "已存到相册", bundle: .module)
                #endif
            } catch {
                note = error.localizedDescription
            }
        }
    }
}
