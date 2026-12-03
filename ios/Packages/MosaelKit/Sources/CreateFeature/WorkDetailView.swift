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
    @State private var note: Note?
    @Environment(\.openURL) private var openURL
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
                } else if case .running = item.status {
                    //: 还在做:同一块流动的底,矮一些 —— 详情页的主角是那句提示词和进度,不是一大块空底。
                    WorkCard(item: item).frame(maxHeight: 280)
                }
                VStack(alignment: .leading, spacing: Spacing.inline) {
                    Text(item.prompt.isEmpty ? String(localized: "(没有提示词)", bundle: .module) : item.prompt)
                        .font(.body)
                        .textSelection(.enabled)
                    Text("\(item.modelLabel) · \(item.createdAt.formatted(.relative(presentation: .named)))")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
                //: 失败 / 停下:不再放一张大卡(卡上那两行原因和这里会说两遍),只给一个说明框 —— 失败的是全文原因,能选中复制。
                switch item.status {
                case let .failed(reason):
                    StatusNote(symbol: "exclamationmark.triangle.fill", tint: .red, background: WorkCard.failureTint,
                               title: String(localized: "生成失败", bundle: .module), detail: reason)
                case .stopped:
                    StatusNote(symbol: "stop.circle", tint: .secondary, background: Color(.quaternarySystemFill),
                               title: String(localized: "已停止", bundle: .module), detail: nil)
                default:
                    EmptyView()
                }
                if let note {
                    NoteLine(note: note) {
                        if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                    }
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
                note = .done(String(localized: "已经发出去了,新的一张会出现在作品流里", bundle: .module))
            } catch {
                note = .failed(error.userMessage)
            }
        }
    }

    /// 存**原文件**(不是预览图):只有系统确认写进相册才说成功;没有权限就说清楚、给去「设置」的按钮。
    private func save(_ assetID: String) {
        guard let connection = session.connection else { return }
        working = true
        note = nil
        Task {
            defer { working = false }
            do {
                let data = try await connection.data(path: "api/assets/\(assetID)/file")
                try await PhotoLibrary.save(data, as: item.kind == .video ? .video : .photo)
                note = .done(String(localized: "已存到相册", bundle: .module))
            } catch PhotoLibrary.Failure.denied {
                note = .photosDenied
            } catch {
                note = .failed(error.userMessage)
            }
        }
    }
}

/// 详情页底部那一行说明:做成了、出错了、没有相册权限 —— 三种看起来不一样,不再都是一行灰字。
private enum Note: Equatable {
    case done(String)
    case failed(String)
    case photosDenied
}

private struct NoteLine: View {
    let note: Note
    let openSettings: () -> Void

    var body: some View {
        switch note {
        case let .done(text):
            Label(text, systemImage: "checkmark.circle.fill")
                .font(.footnote)
                .foregroundStyle(.green)
        case let .failed(text):
            Label(text, systemImage: "exclamationmark.circle.fill")
                .font(.footnote)
                .foregroundStyle(.red)
        case .photosDenied:
            VStack(alignment: .leading, spacing: Spacing.inline) {
                Label(PhotoLibrary.Failure.denied.localizedDescription, systemImage: "exclamationmark.circle.fill")
                    .font(.footnote)
                    .foregroundStyle(.red)
                Button(String(localized: "去设置", bundle: .module), action: openSettings)
                    .font(.footnote.weight(.semibold))
            }
        }
    }
}

/// 详情页里失败 / 停下的那一框:记号、结论,失败的再给全文原因(能选中复制,发给别人或贴进问题里)。
private struct StatusNote: View {
    let symbol: String
    let tint: Color
    let background: Color
    let title: String
    let detail: String?

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Spacing.block) {
            Image(systemName: symbol).foregroundStyle(tint)
            VStack(alignment: .leading, spacing: Spacing.inline) {
                Text(title).font(.subheadline.weight(.semibold))
                if let detail {
                    Text(detail).font(.footnote).foregroundStyle(.secondary).textSelection(.enabled)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(Spacing.section)
        .background(background, in: .rect(cornerRadius: 12))
    }
}
