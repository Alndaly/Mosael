import AVFoundation
import AVKit
import Combine
import MosaelCore
import SwiftUI
#if canImport(UIKit)
import UIKit
#endif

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
                        .frame(maxWidth: .infinity, maxHeight: 320, alignment: .leading)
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
                        .frame(maxWidth: .infinity, maxHeight: 320, alignment: .leading)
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
                    .frame(maxWidth: .infinity, maxHeight: 320, alignment: .leading)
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
            .frame(maxWidth: .infinity, alignment: .leading)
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
            let detail = try await AssetBytes.shared.detail(connection: connection, assetID: assetID)
            self.detail = detail
            if detail.kind == .video || detail.kind == .audio {
                mediaURL = try await AssetBytes.shared.mediaFile(
                    connection: connection, assetID: assetID, detail: detail
                )
            }
        } catch {
            failed = true
        }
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

public struct FullscreenVideoPlayer: View {
    let url: URL
    let title: String
    @Environment(\.dismiss) private var dismiss
    @State private var player: AVPlayer
    @State private var playing = true
    @State private var progress: Double = 0
    @State private var duration: Double = 0
    /// 刚 seek 到的位置。播放器把旧时间再报回来时先忽略,等它真的落到附近,进度条才不会闪回去。
    @State private var seekTarget: Double?
    @State private var timeObserver: Any?
    @State private var edgeDrag: CGFloat = 0
    @State private var controlsVisible = true
    @State private var hideTask: Task<Void, Never>?

    public init(url: URL, title: String) {
        self.url = url
        self.title = title
        _player = State(initialValue: AVPlayer(url: url))
    }

    public var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            //: 不用 `VideoPlayer`:它会自带一层系统控制,和下面这套自定义进度 / 快进按钮叠在一起,
            //: 那层系统控制收不到手势时,自定义按钮也一起像「点不了」。这里只铺 AVPlayerLayer,控制全归我们。
            playerSurface
                .ignoresSafeArea()

            if duration == 0 {
                ProgressView().tint(.white)
            }

            LinearGradient(colors: [.black.opacity(0.6), .clear], startPoint: .top, endPoint: .bottom)
                .frame(height: 160)
                .frame(maxHeight: .infinity, alignment: .top)
                .allowsHitTesting(false)

            LinearGradient(colors: [.clear, .black.opacity(0.75)], startPoint: .top, endPoint: .bottom)
                .frame(height: 260)
                .frame(maxHeight: .infinity, alignment: .bottom)
                .allowsHitTesting(false)
        }
        .overlay {
            Color.clear
                .contentShape(Rectangle())
                .onTapGesture { toggleControls() }
        }
        .overlay(alignment: .top) {
            topBar
                .opacity(controlsVisible ? 1 : 0)
                .allowsHitTesting(controlsVisible)
                .accessibilityHidden(!controlsVisible)
                .animation(.easeInOut(duration: 0.2), value: controlsVisible)
        }
        .overlay(alignment: .bottom) {
            controls
                .opacity(controlsVisible ? 1 : 0)
                .allowsHitTesting(controlsVisible)
                .accessibilityHidden(!controlsVisible)
                .animation(.easeInOut(duration: 0.2), value: controlsVisible)
        }
        .gesture(edgeDismissGesture)
        .statusBarHidden()
        .onAppear { start() }
        .onDisappear { stop() }
        .onReceive(NotificationCenter.default.publisher(for: .AVPlayerItemDidPlayToEndTime, object: player.currentItem)) { _ in
            playing = false
            seekTarget = nil
            progress = duration
            showControls()
        }
        .accessibilityAction(.escape) { dismiss() }
    }

    @ViewBuilder
    private var playerSurface: some View {
        #if canImport(UIKit)
        PlayerSurface(player: player)
            .allowsHitTesting(false)
        #else
        VideoPlayer(player: player)
            .allowsHitTesting(false)
        #endif
    }

    private var topBar: some View {
        HStack(spacing: Spacing.block) {
            Button { dismiss() } label: {
                Image(systemName: "chevron.left")
                    .font(.body.weight(.semibold))
                    .foregroundStyle(.white)
                    .frame(width: 40, height: 40)
                    .background(.black.opacity(0.35), in: .circle)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text("返回", bundle: .module))

            Text(title)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.white)
                .lineLimit(1)
                .shadow(color: .black.opacity(0.35), radius: 2, y: 1)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, Spacing.section)
        .padding(.top, Spacing.block)
    }

    private var controls: some View {
        MediaTransportControls(
            progress: progress,
            duration: duration,
            isPlaying: playing,
            isFinished: isFinished,
            accent: .white,
            backSeconds: 10,
            forwardSeconds: 10,
            playDiameter: 58,
            onToggle: { togglePlayback(); showControls() },
            onSeek: { seek(to: $0) },
            onSkip: { skip(by: $0) },
            onInteraction: { showControls() }
        )
        .padding(.horizontal, Spacing.section)
        .padding(.bottom, Spacing.section + 4)
    }

    private var isFinished: Bool {
        duration > 0 && progress >= duration - 0.2
    }

    private func start() {
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        try? AVAudioSession.sharedInstance().setActive(true)
        player.play()
        let initial = player.currentItem?.duration.seconds ?? 0
        duration = initial.isFinite ? max(0, initial) : 0
        timeObserver = player.addPeriodicTimeObserver(
            forInterval: CMTime(seconds: 0.25, preferredTimescale: 600),
            queue: .main
        ) { time in
            MainActor.assumeIsolated {
                if time.seconds.isFinite {
                    if let target = seekTarget {
                        if abs(time.seconds - target) <= 0.6 {
                            seekTarget = nil
                            progress = max(0, time.seconds)
                        }
                    } else {
                        progress = max(0, time.seconds)
                    }
                }
                if let item = player.currentItem, item.duration.seconds.isFinite {
                    duration = max(0, item.duration.seconds)
                }
            }
        }
        scheduleHide()
    }

    private func stop() {
        hideTask?.cancel()
        if let timeObserver { player.removeTimeObserver(timeObserver); self.timeObserver = nil }
        player.pause()
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    private func toggleControls() {
        if controlsVisible {
            hideTask?.cancel()
            controlsVisible = false
        } else {
            showControls()
        }
    }

    private func showControls() {
        controlsVisible = true
        scheduleHide()
    }

    private func scheduleHide() {
        hideTask?.cancel()
        guard playing else { return }
        hideTask = Task { @MainActor in
            try? await Task.sleep(for: .seconds(5))
            guard !Task.isCancelled, playing else { return }
            withAnimation(.easeInOut(duration: 0.2)) { controlsVisible = false }
        }
    }

    private func togglePlayback() {
        if playing {
            player.pause()
            playing = false
            hideTask?.cancel()
            controlsVisible = true
            return
        }
        if isFinished {
            seek(to: 0, tolerance: 0.25)
        }
        player.play()
        playing = true
        scheduleHide()
    }

    private func seek(to seconds: Double, tolerance: Double = 0) {
        let target = min(max(seconds, 0), duration > 0 ? duration : max(seconds, 0))
        progress = target
        seekTarget = target
        let slack = CMTime(seconds: tolerance, preferredTimescale: 600)
        player.seek(to: CMTime(seconds: target, preferredTimescale: 600),
                    toleranceBefore: slack, toleranceAfter: slack)
    }

    private func skip(by seconds: Double) {
        //: 以播放器**此刻的真实时间**为基准,不用 0.25 秒抽样出来的 `progress`:
        //: 抽样还没跑到(或暂停时被 seek 改过)会让快退 / 快进都落回同一个旧位置,看起来像按钮没反应。
        let now = player.currentTime().seconds
        let base = seekTarget ?? (now.isFinite ? now : progress)
        //: 压缩视频要精确到某一帧时,零容差可能等很久;给四分之一秒容差,跳转立即生效。
        seek(to: base + seconds, tolerance: 0.25)
        showControls()
    }

    private var edgeDismissGesture: some Gesture {
        DragGesture(minimumDistance: 8)
            .onChanged { value in
                guard value.startLocation.x < 20 else { return }
                edgeDrag = max(0, value.translation.width)
            }
            .onEnded { value in
                guard value.startLocation.x < 20 else {
                    withAnimation(.snappy) { edgeDrag = 0 }
                    return
                }
                let shouldDismiss = edgeDrag > 96 || value.predictedEndTranslation.width > 220
                if shouldDismiss {
                    dismiss()
                } else {
                    withAnimation(.snappy) { edgeDrag = 0 }
                }
            }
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
                    .foregroundStyle(Color.mosaelOnAccent)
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

/// 素材库里的音频全屏:唱片封面、标题、进度和传输控制。背景用唱片色晕开,
/// 和其他音乐 App 一样把「正在听什么」放在视觉中心,而不是一块播放器面板。
public struct FullscreenAudioPlayer: View {
    let url: URL
    let title: String
    @Environment(\.dismiss) private var dismiss
    @State private var player: AVPlayer
    @State private var playing = true
    @State private var progress: Double = 0
    @State private var duration: Double = 0
    /// 和视频同一份:seek 落地前先忽略播放器报回来的旧时间。
    @State private var seekTarget: Double?
    @State private var timeObserver: Any?

    public init(url: URL, title: String) {
        self.url = url
        self.title = title
        _player = State(initialValue: AVPlayer(url: url))
    }

    public var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            RadialGradient(
                colors: [Color.mosaelAccent.opacity(0.48), .black],
                center: .top,
                startRadius: 0,
                endRadius: 620
            )
            .ignoresSafeArea()

            VStack(spacing: 0) {
                topBar
                Spacer(minLength: Spacing.section)
                artwork
                VStack(spacing: Spacing.inline) {
                    Text(title)
                        .font(.title2.weight(.bold))
                        .foregroundStyle(.white)
                        .multilineTextAlignment(.center)
                        .lineLimit(2)
                    Text("Mosael · 音频", bundle: .module)
                        .font(.footnote)
                        .foregroundStyle(.white.opacity(0.55))
                }
                .padding(.horizontal, Spacing.section)
                .padding(.top, Spacing.section)
                Spacer(minLength: Spacing.section)
                MediaTransportControls(
                    progress: progress,
                    duration: duration,
                    isPlaying: playing,
                    isFinished: isFinished,
                    accent: .white,
                    backSeconds: 15,
                    forwardSeconds: 30,
                    playDiameter: 72,
                    onToggle: togglePlayback,
                    onSeek: { seek(to: $0) },
                    onSkip: { skip(by: $0) }
                )
                .padding(.horizontal, Spacing.section + 8)
                .padding(.bottom, Spacing.section)
            }
        }
        .statusBarHidden()
        .onAppear { start() }
        .onDisappear { stop() }
        .onReceive(NotificationCenter.default.publisher(for: .AVPlayerItemDidPlayToEndTime, object: player.currentItem)) { _ in
            playing = false
            seekTarget = nil
            progress = duration
        }
        .accessibilityAction(.escape) { dismiss() }
    }

    private var topBar: some View {
        HStack {
            Button { dismiss() } label: {
                Image(systemName: "chevron.down")
                    .font(.body.weight(.semibold))
                    .foregroundStyle(.white)
                    .frame(width: 40, height: 40)
                    .background(.white.opacity(0.12), in: .circle)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text("关闭", bundle: .module))

            Spacer()
            Text("正在播放", bundle: .module)
                .font(.caption.weight(.medium))
                .foregroundStyle(.white.opacity(0.55))
            Spacer()

            Color.clear.frame(width: 40, height: 40)
        }
        .padding(.horizontal, Spacing.section)
        .padding(.top, Spacing.block)
    }

    private var artwork: some View {
        RoundedRectangle(cornerRadius: 30, style: .continuous)
            .fill(
                LinearGradient(
                    colors: [Color.mosaelAccent, Color(red: 0.30, green: 0.18, blue: 0.72), .black],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
            )
            .aspectRatio(1, contentMode: .fit)
            .frame(maxWidth: 300)
            .overlay {
                Image(systemName: "waveform")
                    .font(.system(size: 76, weight: .light))
                    .foregroundStyle(.white.opacity(0.9))
            }
            .overlay(alignment: .bottomLeading) {
                Text("MOSAEL AUDIO")
                    .font(.caption2.weight(.semibold))
                    .tracking(1.4)
                    .foregroundStyle(.white.opacity(0.55))
                    .padding(Spacing.section)
            }
            .shadow(color: .black.opacity(0.55), radius: 36, y: 20)
            .padding(.horizontal, Spacing.section + 8)
    }

    private var isFinished: Bool {
        duration > 0 && progress >= duration - 0.2
    }

    private func start() {
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .default)
        try? AVAudioSession.sharedInstance().setActive(true)
        player.play()
        let initial = player.currentItem?.duration.seconds ?? 0
        duration = initial.isFinite ? max(0, initial) : 0
        timeObserver = player.addPeriodicTimeObserver(
            forInterval: CMTime(seconds: 0.25, preferredTimescale: 600),
            queue: .main
        ) { time in
            MainActor.assumeIsolated {
                if time.seconds.isFinite {
                    if let target = seekTarget {
                        if abs(time.seconds - target) <= 0.6 {
                            seekTarget = nil
                            progress = max(0, time.seconds)
                        }
                    } else {
                        progress = max(0, time.seconds)
                    }
                }
                if let item = player.currentItem, item.duration.seconds.isFinite {
                    duration = max(0, item.duration.seconds)
                }
            }
        }
    }

    private func stop() {
        if let timeObserver { player.removeTimeObserver(timeObserver); self.timeObserver = nil }
        player.pause()
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    private func togglePlayback() {
        if playing {
            player.pause()
            playing = false
            return
        }
        if isFinished {
            seek(to: 0, tolerance: 0.25)
        }
        player.play()
        playing = true
    }

    private func seek(to seconds: Double, tolerance: Double = 0) {
        let target = min(max(seconds, 0), duration > 0 ? duration : max(seconds, 0))
        progress = target
        seekTarget = target
        let slack = CMTime(seconds: tolerance, preferredTimescale: 600)
        player.seek(to: CMTime(seconds: target, preferredTimescale: 600),
                    toleranceBefore: slack, toleranceAfter: slack)
    }

    private func skip(by seconds: Double) {
        //: 和视频同一份修法:相对跳转以播放器真实时间为准,并给压缩音频一点定位容差。
        let now = player.currentTime().seconds
        let base = seekTarget ?? (now.isFinite ? now : progress)
        seek(to: base + seconds, tolerance: 0.25)
    }
}


#if canImport(UIKit)
/// 只负责画 `AVPlayerLayer`;播放 / 暂停 / 进度全由上面的 SwiftUI 控制条驱动,不夹带系统控制层。
private struct PlayerSurface: UIViewRepresentable {
    let player: AVPlayer

    func makeUIView(context: Context) -> PlayerLayerView {
        let view = PlayerLayerView()
        view.player = player
        return view
    }

    func updateUIView(_ view: PlayerLayerView, context: Context) {
        view.player = player
    }
}

private final class PlayerLayerView: UIView {
    override class var layerClass: AnyClass { AVPlayerLayer.self }

    var playerLayer: AVPlayerLayer { layer as! AVPlayerLayer }

    var player: AVPlayer? {
        get { playerLayer.player }
        set {
            playerLayer.player = newValue
            playerLayer.videoGravity = .resizeAspect
        }
    }
}
#endif
