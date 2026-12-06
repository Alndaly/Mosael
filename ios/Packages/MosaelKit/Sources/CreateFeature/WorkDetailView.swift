import MosaelCore
import MosaelUI
import SwiftUI

/// 点开一件作品:大图(点一下全屏看,能缩放)、它是照哪句话哪个模型出的,以及接着做的几件事 —— 再来一次、存到相册。
/// 做完的结果用轻提示说一声;没有相册权限是要人拿主意的,弹窗给「去设置」。
/// 「拿它做视频 / 当参考图」这类接着创作的动作放在下一步(要先有图生视频的入口)。
struct WorkDetailView: View {
    @Environment(SessionStore.self) private var session
    let item: GenerationItem
    let studio: StudioStore
    @State private var working = false
    @State private var photosDenied = false
    @State private var audioURL: URL?
    @State private var audioFailed = false
    @State private var showingAudio = false
    @Environment(\.openURL) private var openURL
    @Environment(ToastCenter.self) private var toasts

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Spacing.section) {
                if item.kind == .audio, let cover = item.coverAssetID {
                    audioPlayer(cover: cover)
                } else if let cover = item.coverAssetID {
                    AssetImage(
                        cover,
                        variant: .preview,
                        contentMode: .fit,
                        placeholderAspectRatio: WorkCard.aspectRatio(of: item.kind)
                    )
                    .clipShape(.rect(cornerRadius: 14))
                    .previewOnTap(item.kind == .image ? .asset(cover) : nil)
                } else if case let .running(progress) = item.status {
                    //: 还在做:整宽一块「舞台」,按成品的比例占位,进度居中写在上面。提示词在下面单独一段,舞台上不再重复。
                    RunningStage(kind: item.kind, progress: progress, startedAt: item.createdAt)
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
            }
            .padding(Spacing.section)
        }
        //: 和作品流同一块页面底:从流里点进来,底色不跳。
        .background(Color.mosaelPageBackground.ignoresSafeArea())
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.visible, for: .navigationBar)
        .alert(String(localized: "没有相册权限", bundle: .module), isPresented: $photosDenied) {
            Button(String(localized: "去设置", bundle: .module)) {
                if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
            }
            Button(String(localized: "取消", bundle: .module), role: .cancel) {}
        } message: {
            Text(PhotoLibrary.Failure.denied.localizedDescription)
        }
        //: 看一件作品时满屏给它;底栏换成这件作品自己的动作(再来一次、存到相册),不和分区栏叠两层。
        .sheet(isPresented: $showingAudio) {
            if let audioURL {
                FullscreenAudioPlayer(url: audioURL, title: item.prompt.isEmpty ? String(localized: "音频", bundle: .module) : item.prompt)
            }
        }
        .toolbarVisibility(.hidden, for: .tabBar)
        .toolbar {
            ToolbarItemGroup(placement: .bottomBar) {
                //: 还在做的那件没有「再来一次」可言:等它出结果(或失败)再给。
                if !item.isRunning {
                    Button {
                        again()
                    } label: {
                        Label(String(localized: "再来一次", bundle: .module), systemImage: "arrow.clockwise")
                    }
                    .disabled(!item.repeatable || working)
                }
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

    /// 音频作品:用和作品卡同一块「这是一段声音」的脸,点播放再取音频代理进全屏播放器。
    private func audioPlayer(cover: String) -> some View {
        AudioArtwork(prompt: item.prompt, modelLabel: item.modelLabel)
            .aspectRatio(1, contentMode: .fit)
            .clipShape(.rect(cornerRadius: 14))
            .overlay {
                Button {
                    if audioURL != nil {
                        showingAudio = true
                    } else {
                        Task { await prepareAudio(cover) }
                    }
                } label: {
                    Image(systemName: audioURL == nil ? "arrow.down.circle" : "play.fill")
                        .font(.title2.weight(.semibold))
                        .foregroundStyle(.white)
                        .frame(width: 56, height: 56)
                        .background(.black.opacity(0.34), in: .circle)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text("播放音频", bundle: .module))
            }
            .overlay(alignment: .bottom) {
                if audioFailed {
                    Text("音频暂时打不开", bundle: .module)
                        .font(.caption)
                        .foregroundStyle(.white)
                        .padding(Spacing.inline)
                        .background(.black.opacity(0.45), in: .capsule)
                        .padding(Spacing.block)
                }
            }
            .task(id: cover) { await prepareAudio(cover) }
    }

    private func prepareAudio(_ assetID: String) async {
        guard audioURL == nil, let connection = session.connection else { return }
        do {
            let detail = try await AssetBytes.shared.detail(connection: connection, assetID: assetID)
            audioURL = try await AssetBytes.shared.mediaFile(connection: connection, assetID: assetID, detail: detail)
            audioFailed = false
        } catch {
            audioFailed = true
        }
    }

    private func again() {
        guard let connection = session.connection, let workspace = session.workspace else { return }
        working = true
        Task {
            defer { working = false }
            do {
                try await studio.again(connection: connection, workspaceID: workspace.id, item: item)
                toasts.show(String(localized: "已经发出去了,新的一张会出现在作品流里", bundle: .module), style: .success)
            } catch {
                toasts.show(error.userMessage, style: .failure)
            }
        }
    }

    /// 存**原文件**(不是预览图):只有系统确认写进相册才说成功;没有权限就说清楚、给去「设置」的按钮。
    private func save(_ assetID: String) {
        guard let connection = session.connection else { return }
        working = true
        Task {
            defer { working = false }
            do {
                let data = try await connection.data(path: "api/assets/\(assetID)/file")
                try await PhotoLibrary.save(data, as: item.kind == .video ? .video : .photo)
                toasts.show(String(localized: "已存到相册", bundle: .module), style: .success)
            } catch PhotoLibrary.Failure.denied {
                photosDenied = true
            } catch {
                toasts.show(error.userMessage, style: .failure)
            }
        }
    }
}

/// 详情页里还在做的那件:一块整宽的舞台(成品的比例,太高的视频封顶),柔光底上居中三行 ——
/// 转圈或百分比、「正在生成」、已经用了多久。底色和作品流里那张卡同一块,点进来认得出是同一件。
private struct RunningStage: View {
    let kind: GenerationKind
    let progress: Double?
    let startedAt: Date

    var body: some View {
        Color.clear
            .aspectRatio(WorkCard.aspectRatio(of: kind), contentMode: .fit)
            .frame(maxWidth: .infinity, maxHeight: 460)
            .background { Generating() }
            .overlay { status }
            .clipShape(.rect(cornerRadius: 16))
    }

    private var status: some View {
        VStack(spacing: Spacing.block) {
            if let progress {
                Text(progress, format: .percent.precision(.fractionLength(0)))
                    .font(.largeTitle.weight(.semibold).monospacedDigit())
                    .contentTransition(.numericText())
                ProgressView(value: progress)
                    .frame(width: 160)
            } else {
                ProgressView().controlSize(.large)
            }
            Text("正在生成", bundle: .module).font(.headline)
            Text("已用 \(Text(startedAt, style: .timer))", bundle: .module)
                .font(.footnote.monospacedDigit())
                .foregroundStyle(.secondary)
        }
        .multilineTextAlignment(.center)
        .accessibilityElement(children: .combine)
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
