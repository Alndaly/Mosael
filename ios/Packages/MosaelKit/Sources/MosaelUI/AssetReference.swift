import AVFoundation
import AVKit
import Combine
import MosaelCore
import SwiftUI

/// 助手正文里的 `![说明](mosael-asset:<id>)`:先认素材种类,再画图 / 视频 / 音频。
///
/// 此前这里一律走 `AssetImage` 的 `preview` 接口,而那个接口只接受图片 ——
/// 引用视频或音频就只剩一枚破图(维护者截图)。电脑端同一件事见 `MediaPreview`。
struct AssetReferenceView: View {
    @Environment(SessionStore.self) private var session
    let assetID: String
    let alt: String

    @State private var detail: AssetDetail?
    @State private var mediaURL: URL?
    @State private var failed = false
    @State private var imagePresented = false
    @State private var videoPresented = false

    var body: some View {
        Group {
            if let detail {
                switch detail.kind {
                case .image:
                    AssetImage(detail.id, variant: .preview, contentMode: .fit, placeholderAspectRatio: 4.0 / 3.0)
                        .frame(maxWidth: .infinity, maxHeight: 280)
                        .previewOnTap(.asset(detail.id))
                        .overlay(alignment: .topTrailing) {
                            expandButton(icon: "arrow.up.left.and.arrow.down.right") { imagePresented = true }
                        }
                case .video:
                    if let mediaURL {
                        AssetVideoPoster(assetID: detail.id, title: detail.name) {
                            videoPresented = true
                        }
                        .aspectRatio(detail.aspectRatio, contentMode: .fit)
                        .frame(maxWidth: .infinity, maxHeight: 280)
                    } else if failed {
                        unavailable(detail.name)
                    } else {
                        skeleton(aspect: 16.0 / 9.0)
                    }
                case .audio:
                    if let mediaURL {
                        AssetAudio(url: mediaURL, title: detail.name)
                    } else if failed {
                        unavailable(detail.name)
                    } else {
                        skeleton(aspect: 4.0)
                    }
                case .none:
                    unavailable(alt.isEmpty ? detail.name : alt)
                }
            } else {
                //: 详情还没回来(或旧后端没有详情路由)时先按图片试:图片引用不依赖元数据,
                //: 视频 / 音频的详情到了再换成播放器。
                AssetImage(assetID, variant: .preview, contentMode: .fit, placeholderAspectRatio: 4.0 / 3.0)
                    .frame(maxWidth: .infinity, maxHeight: 280)
                    .previewOnTap(.asset(assetID))
            }
        }
        .clipShape(.rect(cornerRadius: 10))
        .fullScreenCover(isPresented: $imagePresented) {
            ImageViewer(image: .asset(assetID))
        }
        .fullScreenCover(isPresented: $videoPresented) {
            if let mediaURL, let detail {
                FullscreenVideoPlayer(url: mediaURL, title: detail.name)
            }
        }
        .task(id: assetID) { await load() }
    }

    private func expandButton(icon: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.white)
                .frame(width: 30, height: 30)
                .background(.black.opacity(0.45), in: .circle)
        }
        .buttonStyle(.plain)
        .padding(Spacing.block)
        .accessibilityLabel(Text("全屏查看", bundle: .module))
    }

    private func skeleton(aspect: CGFloat) -> some View {
        SkeletonBlock(cornerRadius: 0)
            .aspectRatio(aspect, contentMode: .fit)
            .frame(maxWidth: .infinity)
    }

    private func unavailable(_ name: String) -> some View {
        HStack(spacing: Spacing.block) {
            Image(systemName: "photo.badge.exclamationmark")
                .foregroundStyle(.secondary)
            Text(name)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .lineLimit(2)
            Spacer(minLength: 0)
        }
        .padding(Spacing.section)
        .background(.quaternary, in: .rect(cornerRadius: 10))
    }

    private func load() async {
        guard let connection = session.connection else {
            failed = true
            return
        }
        do {
            let detail = try await AssetImageCache.shared.detail(connection: connection, assetID: assetID)
            self.detail = detail
            switch detail.kind {
            case .video:
                mediaURL = try await file(
                    connection: connection,
                    preferred: "api/assets/\(assetID)/proxy",
                    fallback: "api/assets/\(assetID)/file",
                    preferredExtension: "mp4",
                    detail: detail
                )
            case .audio:
                mediaURL = try await file(
                    connection: connection,
                    preferred: "api/assets/\(assetID)/audio-proxy",
                    fallback: "api/assets/\(assetID)/file",
                    preferredExtension: "m4a",
                    detail: detail
                )
            default:
                break
            }
        } catch {
            failed = true
        }
    }

    /// 优先用后端已经做好的预览代理;没有代理才退回原文件。落成临时文件后交给 AVPlayer。
    private func file(
        connection: Connection,
        preferred: String,
        fallback: String,
        preferredExtension: String,
        detail: AssetDetail
    ) async throws -> URL {
        let originalExtension = (detail.filename as NSString).pathExtension.lowercased()
        let data: Data
        let ext: String
        do {
            data = try await AssetImageCache.shared.file(connection: connection, assetID: assetID, path: preferred)
            ext = preferredExtension
        } catch {
            data = try await AssetImageCache.shared.file(connection: connection, assetID: assetID, path: fallback)
            ext = originalExtension.isEmpty ? preferredExtension : originalExtension
        }
        guard !data.isEmpty else { throw CocoaError(.fileReadCorruptFile) }
        let suffix = preferred.split(separator: "/").last.map(String.init) ?? "file"
        let url = FileManager.default.temporaryDirectory
            .appending(path: "mosael-asset-\(assetID)-\(suffix).\(ext)")
        if !FileManager.default.fileExists(atPath: url.path) {
            try data.write(to: url, options: .atomic)
        }
        return url
    }
}

/// 视频在正文里先给一张带播放键的封面;点封面再进全屏播放器。
/// 直接内嵌 `VideoPlayer` 会和聊天气泡抢点击,也没有明确的“放大看”手势。
private struct AssetVideoPoster: View {
    let assetID: String
    let title: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack {
                AssetImage(assetID, variant: .thumbnail, contentMode: .fill)
                Color.black.opacity(0.18)
                Image(systemName: "play.fill")
                    .font(.title2.weight(.semibold))
                    .foregroundStyle(.white)
                    .frame(width: 52, height: 52)
                    .background(.black.opacity(0.38), in: .circle)
            }
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text("播放 \(title)", bundle: .module))
    }
}

private struct FullscreenVideoPlayer: View {
    let url: URL
    let title: String
    @Environment(\.dismiss) private var dismiss
    @State private var player: AVPlayer
    @State private var playing = true

    init(url: URL, title: String) {
        self.url = url
        self.title = title
        _player = State(initialValue: AVPlayer(url: url))
    }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            //: 原生控制条会盖住右上角的关闭键;这里的播放 / 暂停由下面两颗按钮负责。
            VideoPlayer(player: player)
                .allowsHitTesting(false)
                .ignoresSafeArea()
        }
        .overlay(alignment: .topLeading) {
            Button { dismiss() } label: {
                Image(systemName: "xmark")
                    .font(.body.weight(.semibold))
                    .frame(width: 40, height: 40)
                    .foregroundStyle(.white)
                    .background(.black.opacity(0.35), in: .circle)
            }
            .buttonStyle(.plain)
            .padding(Spacing.section)
            .accessibilityLabel(Text("关闭", bundle: .module))
        }
        .overlay(alignment: .bottomTrailing) {
            Button {
                if playing {
                    player.pause()
                } else {
                    player.play()
                }
                playing.toggle()
            } label: {
                Image(systemName: playing ? "pause.fill" : "play.fill")
                    .font(.body.weight(.semibold))
                    .frame(width: 44, height: 44)
                    .foregroundStyle(.white)
                    .background(.black.opacity(0.35), in: .circle)
            }
            .buttonStyle(.plain)
            .padding(Spacing.section)
            .accessibilityLabel(Text(playing ? "暂停" : "播放", bundle: .module))
        }
        .statusBarHidden()
        .onAppear { player.play() }
        .onDisappear { player.pause() }
    }
}

private struct AssetAudio: View {
    let url: URL
    let title: String
    @State private var player: AVPlayer
    @State private var playing = false

    init(url: URL, title: String) {
        self.url = url
        self.title = title
        _player = State(initialValue: AVPlayer(url: url))
    }

    var body: some View {
        HStack(spacing: Spacing.block) {
            Button {
                if playing {
                    player.pause()
                } else {
                    player.play()
                }
                playing.toggle()
            } label: {
                Image(systemName: playing ? "pause.fill" : "play.fill")
                    .font(.body.weight(.semibold))
                    .frame(width: 32, height: 32)
                    .foregroundStyle(.white)
                    .background(Color.mosaelAccent, in: .circle)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(playing ? "暂停" : "播放", bundle: .module))

            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.footnote.weight(.medium))
                    .lineLimit(1)
                Text("音频", bundle: .module)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            Image(systemName: "waveform")
                .foregroundStyle(.secondary)
        }
        .padding(Spacing.section)
        .background(.quaternary, in: .rect(cornerRadius: 10))
        .onReceive(NotificationCenter.default.publisher(for: .AVPlayerItemDidPlayToEndTime, object: player.currentItem)) { _ in
            playing = false
            player.seek(to: .zero)
        }
        .onDisappear {
            player.pause()
            playing = false
        }
    }
}
