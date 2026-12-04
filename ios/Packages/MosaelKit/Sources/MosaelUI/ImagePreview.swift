import MosaelCore
import SwiftUI
#if canImport(UIKit)
import UIKit
#endif

/// 点图看大图(维护者:「移动端所有图片都没法点击放大预览」)。一个全屏查看器,各处的图挂同一个修饰符:
/// 对话里的附件、助手回复里的图、作品、参考图、素材库。
///
/// - 从那张图「长出来」(系统的缩放转场),关掉时缩回去;
/// - 双指缩放、双击放大到点按的位置,放大后拖动看细节;
/// - 一组图时像系统相册一样左右滑翻页;没放大时上下拖仍是关闭,底色跟着变淡;
/// - 右上角存进相册:存的是原文件,只有系统确认写进去才说成功(`PhotoLibrary`)。
public enum PreviewImage: Hashable, Sendable {
    /// 素材库里的一张(带登录态去取预览图;存相册时取原文件)。
    case asset(String)
    /// 一个网址(助手回复里引用的外链图)。
    case url(URL)
}

public extension View {
    /// 点这块内容打开大图;`image` 是 nil 时什么都不做(还没出图的作品)。
    /// `gallery` 是同一份清单里的图:给了就支持全屏里左右滑切换,不给就是单张。
    func previewOnTap(_ image: PreviewImage?, gallery: [PreviewImage] = []) -> some View {
        modifier(PreviewOnTap(image: image, gallery: gallery))
    }
}

#if os(iOS)
private struct PreviewOnTap: ViewModifier {
    let image: PreviewImage?
    let gallery: [PreviewImage]
    @State private var presented = false
    @Namespace private var namespace

    func body(content: Content) -> some View {
        if let image {
            content
                .contentShape(.rect)
                .onTapGesture { presented = true }
                .matchedTransitionSource(id: image, in: namespace)
                .accessibilityAddTraits(.isButton)
                .accessibilityHint(Text("查看大图", bundle: .module))
                .fullScreenCover(isPresented: $presented) {
                    ImageViewer(image: image, gallery: gallery)
                        .navigationTransition(.zoom(sourceID: image, in: namespace))
                }
        } else {
            content
        }
    }
}
#else
/// 没有全屏盖层的平台(包的 macOS 测试构建):不加点按。
private struct PreviewOnTap: ViewModifier {
    let image: PreviewImage?
    let gallery: [PreviewImage]
    func body(content: Content) -> some View { content }
}
#endif

#if canImport(UIKit)
/// 全屏查看器。
struct ImageViewer: View {
    private let images: [PreviewImage]
    @State private var index: Int
    /// 这次切换的方向:1 下一张(-右向左),-1 上一张。新图落到位时据此从对应一侧滑入。
    @State private var slideDirection: Int = 0
    @Environment(\.dismiss) private var dismiss
    @Environment(SessionStore.self) private var session
    @Environment(ToastCenter.self) private var toasts
    @Environment(\.openURL) private var openURL
    @State private var loaded: UIImage?
    @State private var broken = false
    /// 没放大时拖了多远(0…1):底色跟着变淡,告诉人松手就关。
    @State private var pull: CGFloat = 0
    @State private var saving = false
    @State private var photosDenied = false

    init(image: PreviewImage, gallery: [PreviewImage] = []) {
        let all = gallery.contains(image) ? gallery : [image]
        self.images = all
        _index = State(initialValue: all.firstIndex(of: image) ?? 0)
    }

    private var image: PreviewImage { images[index] }

    var body: some View {
        ZStack {
            Color.black.opacity(1 - pull * 0.7).ignoresSafeArea()
            if let loaded {
                ZoomableImage(image: loaded, pull: $pull, slideDirection: slideDirection,
                              onDismiss: { dismiss() },
                              onSwipe: images.count > 1 ? { move($0) } : nil)
                    .ignoresSafeArea()
            } else if broken {
                ContentUnavailableView {
                    Label(String(localized: "图片打不开", bundle: .module), systemImage: "photo.badge.exclamationmark")
                }
                .foregroundStyle(.white)
            } else {
                ProgressView().tint(.white)
            }
        }
        //: 相册的控件落在顶上的一条暗色渐变上:白色图标在浅色照片(天气截图、白底成片)上也看得见。
        .overlay(alignment: .top) {
            LinearGradient(colors: [.black.opacity(0.42), .clear], startPoint: .top, endPoint: .bottom)
                .frame(height: 150)
                .ignoresSafeArea(edges: .top)
                .allowsHitTesting(false)
        }
        .overlay(alignment: .top) { controls.opacity(1 - pull) }
        .toastHost(toasts)
        .statusBarHidden()
        //: 全屏盖层自己的交互式关闭会把**任意位置的左滑**当成「退出」,和相册式左右翻页冲突。
        //: 关闭仍走 X 和上下拖(见下面 ZoomableImage 的 pull)。
        .interactiveDismissDisabled()
        .task(id: index) { await load() }
        .alert(String(localized: "没有相册权限", bundle: .module), isPresented: $photosDenied) {
            Button(String(localized: "去设置", bundle: .module)) {
                if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
            }
            Button(String(localized: "取消", bundle: .module), role: .cancel) {}
        } message: {
            Text(PhotoLibrary.Failure.denied.localizedDescription)
        }
    }

    private var controls: some View {
        HStack {
            Button { dismiss() } label: {
                Image(systemName: "xmark").font(.body.weight(.semibold)).frame(width: 40, height: 40)
            }
            .glassEffect(.regular.interactive(), in: .circle)
            .background(.black.opacity(0.24), in: .circle)
            .accessibilityLabel(Text("关闭", bundle: .module))
            Spacer()
            if images.count > 1 {
                Text(verbatim: "\(index + 1) / \(images.count)")
                    .font(.footnote.monospacedDigit())
                    .foregroundStyle(.white.opacity(0.92))
                    .padding(.horizontal, Spacing.block)
                    .padding(.vertical, Spacing.inline / 2)
                    .background(.black.opacity(0.24), in: .capsule)
            }
            Spacer()
            if loaded != nil {
                Button { save() } label: {
                    Group {
                        if saving { ProgressView() } else { Image(systemName: "square.and.arrow.down") }
                    }
                    .font(.body.weight(.semibold))
                    .frame(width: 40, height: 40)
                }
                .glassEffect(.regular.interactive(), in: .circle)
                .background(.black.opacity(0.24), in: .circle)
                .disabled(saving)
                .accessibilityLabel(Text("存到相册", bundle: .module))
            }
        }
        .foregroundStyle(.white)
        .padding(.horizontal, Spacing.section)
        .padding(.top, Spacing.block)
    }

    private func load() async {
        let target = image
        broken = false
        pull = 0
        do {
            let data = try await previewData(target)
            guard target == image else { return }
            if let image = UIImage(data: data) {
                loaded = image
            } else {
                loaded = nil
                broken = true
            }
            prefetchNeighbors()
        } catch {
            guard target == image else { return }
            loaded = nil
            broken = true
        }
    }

    /// 预先取相邻两张的预览字节。切图时缓存里已经有了,不会每滑一次都先看到一块骨架。
    private func prefetchNeighbors() {
        guard images.count > 1, let connection = session.connection else { return }
        for offset in [-1, 1] {
            let neighbor = index + offset
            guard images.indices.contains(neighbor) else { continue }
            switch images[neighbor] {
            case let .asset(id):
                Task { _ = try? await AssetImageCache.shared.data(connection: connection, assetID: id, variant: .preview) }
            case .url:
                continue
            }
        }
    }

    /// 左右滑:下一张 / 上一张。到头就不动,不把「换图」误当成关闭。
    private func move(_ direction: Int) {
        let next = index + direction
        guard images.indices.contains(next) else { return }
        slideDirection = direction
        index = next
    }

    private func previewData(_ target: PreviewImage) async throws -> Data {
        switch target {
        case let .asset(id):
            guard let connection = session.connection else { throw PhotoLibrary.Failure.failed("") }
            return try await AssetImageCache.shared.data(connection: connection, assetID: id, variant: .preview)
        case let .url(url):
            return try await URLSession.shared.data(from: url).0
        }
    }

    /// 存原文件:素材取 `/file`(预览图是压过的),外链图就是下载到的那份。
    private func save() {
        guard let connection = session.connection else { return }
        saving = true
        Task {
            defer { saving = false }
            do {
                let data: Data = switch image {
                case let .asset(id): try await connection.data(path: "api/assets/\(id)/file")
                case let .url(url): try await URLSession.shared.data(from: url).0
                }
                try await PhotoLibrary.save(data, as: .photo)
                toasts.show(String(localized: "已存到相册", bundle: .module), style: .success)
            } catch PhotoLibrary.Failure.denied {
                photosDenied = true
            } catch {
                toasts.show(error.userMessage, style: .failure)
            }
        }
    }
}

/// 一张能缩放的图:`UIScrollView` 管缩放与拖动(双指、惯性、回弹都是系统的),双击在点按处放大 / 还原。
/// 没放大时上下拖是「关掉」:拖过一段距离松手就走,拖的过程报给外面让底色变淡。左右滑翻页。
private struct ZoomableImage: UIViewRepresentable {
    let image: UIImage
    @Binding var pull: CGFloat
    let slideDirection: Int
    let onDismiss: () -> Void
    /// 有一组图时,左右滑交给它翻页;上下拖仍走「拖过一段距离关闭」。
    let onSwipe: ((Int) -> Void)?

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> UIScrollView {
        let scroll = LayoutReportingScrollView()
        //: 第一次 updateUIView 时还没有尺寸:等系统排好版(以及转屏后)再把图装进屏幕。
        scroll.onLayout = { [weak coordinator = context.coordinator] scroll in coordinator?.layout(in: scroll) }
        scroll.delegate = context.coordinator
        scroll.minimumZoomScale = 1
        scroll.maximumZoomScale = 4
        scroll.alwaysBounceVertical = true
        scroll.showsVerticalScrollIndicator = false
        scroll.showsHorizontalScrollIndicator = false
        scroll.contentInsetAdjustmentBehavior = .never
        scroll.backgroundColor = .clear
        let view = UIImageView(image: image)
        view.contentMode = .scaleAspectFit
        view.isUserInteractionEnabled = true
        scroll.addSubview(view)
        context.coordinator.imageView = view
        let doubleTap = UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.doubleTapped(_:)))
        doubleTap.numberOfTapsRequired = 2
        scroll.addGestureRecognizer(doubleTap)
        if onSwipe != nil {
            //: 像系统相册:左右滑翻上一张 / 下一张。上下拖仍是关闭查看器。
            for direction in [UISwipeGestureRecognizer.Direction.left, .right] {
                let swipe = UISwipeGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.swiped(_:)))
                swipe.direction = direction
                swipe.cancelsTouchesInView = false
                swipe.delegate = context.coordinator
                scroll.addGestureRecognizer(swipe)
            }
        }
        return scroll
    }

    func updateUIView(_ scroll: UIScrollView, context: Context) {
        context.coordinator.parent = self
        context.coordinator.show(image, in: scroll)
    }

    /// 排版完成时报一声的 UIScrollView(SwiftUI 不会在尺寸定下来之后再调一次 updateUIView)。
    final class LayoutReportingScrollView: UIScrollView {
        var onLayout: ((UIScrollView) -> Void)?

        override func layoutSubviews() {
            super.layoutSubviews()
            onLayout?(self)
        }
    }

    final class Coordinator: NSObject, UIScrollViewDelegate, UIGestureRecognizerDelegate {
        var parent: ZoomableImage
        weak var imageView: UIImageView?
        private var laidOutFor: CGSize = .zero

        init(_ parent: ZoomableImage) {
            self.parent = parent
        }

        /// 换了一张图:在原位淡入淡出,不把整个查看器重建掉(重建会先闪一块空底)。
        func show(_ image: UIImage, in scroll: UIScrollView) {
            guard let imageView, imageView.image !== image else { return }
            laidOutFor = .zero
            layout(in: scroll)
            if parent.slideDirection != 0 {
                imageView.transform = CGAffineTransform(
                    translationX: CGFloat(parent.slideDirection) * scroll.bounds.width * 0.16,
                    y: 0
                )
            }
            UIView.transition(with: imageView, duration: 0.22,
                              options: [.transitionCrossDissolve, .allowUserInteraction]) {
                imageView.image = image
            }
            if parent.slideDirection != 0 {
                UIView.animate(withDuration: 0.22, delay: 0, options: [.curveEaseOut, .allowUserInteraction]) {
                    imageView.transform = .identity
                }
            }
        }

        /// 图按比例装进屏幕;尺寸变了(转屏)重新装。
        func layout(in scroll: UIScrollView) {
            guard let imageView, scroll.bounds.size != .zero, scroll.bounds.size != laidOutFor else { return }
            laidOutFor = scroll.bounds.size
            scroll.zoomScale = 1
            let size = parent.image.size
            let fit = min(scroll.bounds.width / max(size.width, 1), scroll.bounds.height / max(size.height, 1))
            imageView.frame = CGRect(x: 0, y: 0, width: size.width * fit, height: size.height * fit)
            scroll.contentSize = imageView.frame.size
            center(scroll)
        }

        func viewForZooming(in scrollView: UIScrollView) -> UIView? { imageView }

        func scrollViewDidZoom(_ scrollView: UIScrollView) { center(scrollView) }

        func scrollViewDidScroll(_ scrollView: UIScrollView) {
            guard scrollView.zoomScale <= 1.01 else { return }
            let distance = abs(scrollView.contentOffset.y + scrollView.adjustedContentInset.top)
            parent.pull = min(1, distance / 240)
        }

        func scrollViewWillEndDragging(_ scrollView: UIScrollView, withVelocity velocity: CGPoint,
                                       targetContentOffset: UnsafeMutablePointer<CGPoint>) {
            guard scrollView.zoomScale <= 1.01 else { return }
            let delta = scrollView.contentOffset.y + scrollView.adjustedContentInset.top
            //: 只有竖向意图才关闭。横向甩动是翻页,不是退出。
            let horizontal = abs(velocity.x) > 1.2 && abs(velocity.x) > abs(velocity.y)
            if !horizontal, abs(delta) > 80 || abs(velocity.y) > 1.2 {
                parent.onDismiss()
            }
        }

        /// 图比屏幕小的那个方向居中(缩放后也是)。
        private func center(_ scroll: UIScrollView) {
            guard let imageView else { return }
            let x = max(0, (scroll.bounds.width - imageView.frame.width) / 2)
            let y = max(0, (scroll.bounds.height - imageView.frame.height) / 2)
            scroll.contentInset = UIEdgeInsets(top: y, left: x, bottom: y, right: x)
        }

        @objc func swiped(_ gesture: UISwipeGestureRecognizer) {
            guard let scroll = gesture.view as? UIScrollView, scroll.zoomScale <= 1.01 else { return }
            parent.onSwipe?(gesture.direction == .left ? 1 : -1)
        }

        func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer,
                               shouldRecognizeSimultaneouslyWith otherGestureRecognizer: UIGestureRecognizer) -> Bool {
            true
        }

        @objc func doubleTapped(_ gesture: UITapGestureRecognizer) {
            guard let scroll = gesture.view as? UIScrollView, let imageView else { return }
            if scroll.zoomScale > 1.01 {
                scroll.setZoomScale(1, animated: true)
            } else {
                let point = gesture.location(in: imageView)
                let scale: CGFloat = 2.5
                let size = CGSize(width: scroll.bounds.width / scale, height: scroll.bounds.height / scale)
                scroll.zoom(to: CGRect(x: point.x - size.width / 2, y: point.y - size.height / 2,
                                       width: size.width, height: size.height), animated: true)
            }
        }
    }
}
#else
struct ImageViewer: View {
    init(image: PreviewImage, gallery: [PreviewImage] = []) {}
    var body: some View { EmptyView() }
}
#endif
