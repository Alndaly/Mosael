import MosaelCore
import MosaelUI
import SwiftUI
#if canImport(VisionKit)
import VisionKit
#endif

/// 扫电脑上「用手机扫码添加」那张二维码(ADR 0115 §5)。认出 `mosael://pair?…` 就交回去,别的二维码不理。
///
/// 相机用不了的(模拟器、没给相机权限)退成「从剪贴板粘贴」:电脑上的二维码链接复制过来也一样。
struct QRScanner: View {
    @Environment(\.dismiss) private var dismiss
    let onInvite: (PairingInvite) -> Void
    @State private var pasteFailed = false

    var body: some View {
        NavigationStack {
            Group {
                if Self.cameraAvailable {
                    CameraScanner { invite in
                        dismiss()
                        onInvite(invite)
                    }
                    .ignoresSafeArea()
                    .overlay(alignment: .bottom) { hint.padding(.bottom, 48) }
                } else {
                    unavailable
                }
            }
            .navigationTitle(Text("扫电脑上的二维码", bundle: .module))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(String(localized: "取消", bundle: .module)) { dismiss() }
                }
            }
        }
    }

    private var hint: some View {
        Text("在电脑上打开 Mosael 的「设置 → 连接手机」,点「显示二维码」", bundle: .module)
            .font(.footnote)
            .multilineTextAlignment(.center)
            .padding(.horizontal, Spacing.section)
            .padding(.vertical, Spacing.block)
            .glassEffect(in: .capsule)
            .padding(.horizontal, Spacing.section)
    }

    private var unavailable: some View {
        VStack(spacing: Spacing.section) {
            Image(systemName: "qrcode.viewfinder")
                .font(.system(size: 44))
                .foregroundStyle(.secondary)
            Text("这台设备用不了相机扫码。可以在电脑上复制二维码的链接,再粘贴到这里。", bundle: .module)
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            Button(String(localized: "从剪贴板粘贴", bundle: .module), action: paste)
                .buttonStyle(.glass)
            if pasteFailed {
                Text("剪贴板里不是电脑上的二维码链接", bundle: .module)
                    .font(.footnote)
                    .foregroundStyle(.red)
            }
        }
        .padding(Spacing.section * 2)
    }

    private func paste() {
        #if canImport(UIKit)
        guard let text = UIPasteboard.general.string, let url = URL(string: text.trimmingCharacters(in: .whitespacesAndNewlines)),
              let invite = PairingInvite(url: url) else {
            pasteFailed = true
            return
        }
        dismiss()
        onInvite(invite)
        #endif
    }

    private static var cameraAvailable: Bool {
        #if canImport(VisionKit) && canImport(UIKit)
        DataScannerViewController.isSupported && DataScannerViewController.isAvailable
        #else
        false
        #endif
    }
}

#if canImport(VisionKit) && canImport(UIKit)
/// VisionKit 的实时扫码,只认二维码。第一个认得出的邀请交回去之后就不再报。
private struct CameraScanner: UIViewControllerRepresentable {
    let onInvite: (PairingInvite) -> Void

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(recognizedDataTypes: [.barcode(symbologies: [.qr])],
                                                qualityLevel: .balanced, isHighlightingEnabled: true)
        scanner.delegate = context.coordinator
        try? scanner.startScanning()
        return scanner
    }

    func updateUIViewController(_ controller: DataScannerViewController, context: Context) {}

    static func dismantleUIViewController(_ controller: DataScannerViewController, coordinator: Coordinator) {
        controller.stopScanning()
    }

    func makeCoordinator() -> Coordinator { Coordinator(onInvite: onInvite) }

    @MainActor
    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        private let onInvite: (PairingInvite) -> Void
        private var delivered = false

        init(onInvite: @escaping (PairingInvite) -> Void) {
            self.onInvite = onInvite
        }

        func dataScanner(_ scanner: DataScannerViewController, didAdd items: [RecognizedItem], allItems: [RecognizedItem]) {
            guard !delivered else { return }
            for item in items {
                guard case let .barcode(code) = item, let text = code.payloadStringValue, let url = URL(string: text),
                      let invite = PairingInvite(url: url) else { continue }
                delivered = true
                onInvite(invite)
                return
            }
        }
    }
}
#else
private struct CameraScanner: View {
    let onInvite: (PairingInvite) -> Void
    var body: some View { EmptyView() }
}
#endif
