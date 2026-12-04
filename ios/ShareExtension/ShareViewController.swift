import MosaelCore
import UIKit
import UniformTypeIdentifiers

/// 系统分享面板里的 Mosael:把链接 / 照片 / 视频放进 App Group 的投递箱,
/// 然后打开 App;由已经连着电脑的主机会话真正上传进素材库。
final class ShareViewController: UIViewController {
    private let titleLabel = UILabel()
    private let detailLabel = UILabel()
    private let importButton = UIButton(type: .system)
    private let cancelButton = UIButton(type: .system)
    private let spinner = UIActivityIndicatorView(style: .medium)
    private let queue = DispatchQueue(label: "dev.mosael.share.stage")
    private var itemCount = 0
    private var staged = false

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        configure()
        loadItemCount()
    }

    private func configure() {
        titleLabel.text = "保存到 Mosael"
        titleLabel.font = .preferredFont(forTextStyle: .title3)
        titleLabel.textAlignment = .center
        detailLabel.text = "链接、照片和视频会进入素材库"
        detailLabel.font = .preferredFont(forTextStyle: .footnote)
        detailLabel.textColor = .secondaryLabel
        detailLabel.textAlignment = .center
        detailLabel.numberOfLines = 0

        importButton.setTitle("导入", for: .normal)
        importButton.titleLabel?.font = .preferredFont(forTextStyle: .headline)
        importButton.addTarget(self, action: #selector(importItems), for: .touchUpInside)
        cancelButton.setTitle("取消", for: .normal)
        cancelButton.addTarget(self, action: #selector(cancel), for: .touchUpInside)
        cancelButton.setTitleColor(.secondaryLabel, for: .normal)

        let stack = UIStackView(arrangedSubviews: [titleLabel, detailLabel, spinner, importButton, cancelButton])
        stack.axis = .vertical
        stack.spacing = 16
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 28),
            stack.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -28),
            stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
        ])
        importButton.isEnabled = false
    }

    private func loadItemCount() {
        let providers = (extensionContext?.inputItems as? [NSExtensionItem])?
            .flatMap { $0.attachments ?? [] } ?? []
        itemCount = providers.count
        detailLabel.text = itemCount == 0 ? "没有可导入的内容" : "将导入 \(itemCount) 项到素材库"
        importButton.isEnabled = itemCount > 0
    }

    @objc private func cancel() {
        extensionContext?.cancelRequest(withError: NSError(domain: "dev.mosael.share", code: 0))
    }

    @objc private func importItems() {
        if staged {
            extensionContext?.completeRequest(returningItems: nil)
            return
        }
        importButton.isEnabled = false
        cancelButton.isEnabled = false
        spinner.startAnimating()
        detailLabel.text = "正在准备…"

        let providers = (extensionContext?.inputItems as? [NSExtensionItem])?
            .flatMap { $0.attachments ?? [] } ?? []
        let group = DispatchGroup()
        let failures = FailureCounter()

        for provider in providers {
            group.enter()
            stage(provider: provider, group: group, failures: failures)
        }

        group.notify(queue: .main) { [weak self] in
            guard let self else { return }
            self.spinner.stopAnimating()
            self.staged = failures.value < self.itemCount
            if self.staged {
                self.detailLabel.text = "已加入 Mosael,正在打开 App…"
                self.importButton.setTitle("完成", for: .normal)
                self.importButton.isEnabled = true
                self.cancelButton.isEnabled = true
                self.openApp()
            } else {
                self.detailLabel.text = "没有可导入的内容"
                self.importButton.isEnabled = false
            }
        }
    }

    private func stage(provider: NSItemProvider, group: DispatchGroup, failures: FailureCounter) {
        let types = provider.registeredTypeIdentifiers
        if types.contains(UTType.url.identifier) {
            provider.loadItem(forTypeIdentifier: UTType.url.identifier, options: nil) { [weak self] item, _ in
                defer { group.leave() }
                let url: URL? = switch item {
                case let url as URL: url
                case let string as String: URL(string: string)
                case let data as Data: URL(dataRepresentation: data, relativeTo: nil)
                default: nil
                }
                guard let url else { failures.increment(); return }
                do {
                    try self?.queue.sync { try SharedInbox.stage(url: url) }
                } catch {
                    failures.increment()
                }
            }
            return
        }

        let type = types.first ?? UTType.data.identifier
        provider.loadFileRepresentation(forTypeIdentifier: type) { [weak self] url, _ in
            defer { group.leave() }
            guard let url, let self else { failures.increment(); return }
            let filename = provider.suggestedName ?? url.lastPathComponent
            let contentType = UTType(type)?.preferredMIMEType ?? "application/octet-stream"
            guard let destination = SharedInbox.stagedFileURL(filename: filename) else {
                failures.increment()
                return
            }
            do {
                try self.queue.sync {
                    try FileManager.default.copyItem(at: url, to: destination)
                    try SharedInbox.stage(file: destination.lastPathComponent, filename: filename,
                                          contentType: contentType)
                }
            } catch {
                failures.increment()
            }
        }
    }

    private func openApp() {
        guard let url = URL(string: "mosael://share-import") else { return }
        extensionContext?.open(url) { [weak self] opened in
            guard let self else { return }
            if opened {
                self.extensionContext?.completeRequest(returningItems: nil)
            } else {
                self.detailLabel.text = "已加入 Mosael,打开 App 完成导入"
            }
        }
    }
}


private final class FailureCounter: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0
    var value: Int { lock.withLock { count } }
    func increment() { lock.withLock { count += 1 } }
}
