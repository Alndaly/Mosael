import MosaelCore
import MosaelUI
import PhotosUI
import SwiftUI

/// 钉在创作页底部的输入面板:一块玻璃(浮在作品上面,所以是玻璃、有层次),里面只有这一次要发的东西 ——
/// 参考图一排(有才出现)、提示词、底栏(带参考图、模型、发送)。发送键在右下,和网页端面板的位置一样。
struct Composer: View {
    @Environment(SessionStore.self) private var session
    let studio: StudioStore
    @State private var kind: GenerationKind = .image
    @State private var prompt = ""
    @State private var modelID: String?
    @State private var picks: [PhotosPickerItem] = []
    @State private var references: [String] = []
    @State private var uploading = false
    @State private var sending = false
    @State private var failure: String?
    /// 焦点归页面管:页面要靠它决定「点内容先收键盘」(`dismissesKeyboard`)。
    var focused: FocusState<Bool>.Binding

    private var model: GenerationModel? {
        studio.models(for: kind).first { $0.id == modelID } ?? studio.defaultModel(for: kind)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            if !references.isEmpty || uploading {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: Spacing.block) {
                        ForEach(references, id: \.self) { id in
                            AssetImage(id)
                                .frame(width: 52, height: 52)
                                .clipShape(.rect(cornerRadius: 10))
                                .overlay(alignment: .topTrailing) {
                                    Button {
                                        references.removeAll { $0 == id }
                                    } label: {
                                        Image(systemName: "xmark.circle.fill").symbolRenderingMode(.palette)
                                            .foregroundStyle(.white, .black.opacity(0.55))
                                    }
                                    .offset(x: 6, y: -6)
                                    .accessibilityLabel(Text("去掉这张参考图", bundle: .module))
                                }
                        }
                        if uploading { ProgressView().frame(width: 52, height: 52) }
                    }
                    .padding(.top, 6)
                }
            }
            TextField(String(localized: kind == .image ? "描述你想要的画面…" : "描述你想要的镜头…", bundle: .module), text: $prompt, axis: .vertical)
                .lineLimit(1...5)
                .focused(focused)
            if let failure {
                Text(failure).font(.footnote).foregroundStyle(.red)
            }
            HStack(spacing: Spacing.block) {
                PhotosPicker(selection: $picks, maxSelectionCount: 4, matching: .images) {
                    Image(systemName: "photo.badge.plus")
                        .font(.body)
                        .frame(width: 32, height: 32)
                }
                .disabled(model?.takesReferences != true)
                .accessibilityLabel(Text("从相册带参考图", bundle: .module))
                Menu {
                    Picker(selection: $kind) {
                        Label(String(localized: "图片", bundle: .module), systemImage: "photo").tag(GenerationKind.image)
                        Label(String(localized: "视频", bundle: .module), systemImage: "film").tag(GenerationKind.video)
                    } label: {
                        Text("出什么", bundle: .module)
                    }
                    .pickerStyle(.inline)
                    if !studio.models(for: kind).isEmpty {
                        Picker(selection: Binding(get: { model?.id }, set: { modelID = $0 })) {
                            ForEach(studio.models(for: kind)) { option in
                                Text(option.label).tag(Optional(option.id))
                            }
                        } label: {
                            Text("模型", bundle: .module)
                        }
                        .pickerStyle(.inline)
                    }
                } label: {
                    HStack(spacing: Spacing.inline + 2) {
                        Image(systemName: kind == .image ? "photo" : "film")
                        Text(model?.label ?? String(localized: "没有可用的模型", bundle: .module)).lineLimit(1)
                        Image(systemName: "chevron.up.chevron.down").font(.caption2).foregroundStyle(.secondary)
                    }
                    .font(.footnote.weight(.medium))
                    .padding(.horizontal, Spacing.section)
                    .frame(height: 32)
                    .background(.quaternary, in: .capsule)
                }
                Spacer(minLength: 0)
                Button(action: send) {
                    Group {
                        if sending { ProgressView().tint(.white) } else { Image(systemName: "arrow.up").font(.body.weight(.semibold)) }
                    }
                    .frame(width: 32, height: 32)
                    .foregroundStyle(.white)
                    .background(canSend ? Color.mosaelAccent : Color.secondary.opacity(0.4), in: .circle)
                }
                .disabled(!canSend)
                .accessibilityLabel(Text("生成", bundle: .module))
            }
            .foregroundStyle(.primary)
        }
        .padding(Spacing.section)
        .glassEffect(.regular, in: .rect(cornerRadius: 24))
        .onChange(of: picks) { _, items in upload(items) }
        .onChange(of: kind) { _, _ in modelID = nil }
    }

    private var canSend: Bool {
        !sending && !uploading && model != nil && !prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func send() {
        guard let client = session.client, let workspace = session.workspace, let model else { return }
        let text = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        sending = true
        failure = nil
        Task {
            defer { sending = false }
            do {
                try await studio.generate(client: client, workspaceID: workspace.id, prompt: text, model: model,
                                          references: model.takesReferences ? references : [])
                prompt = ""
                references = []
                focused.wrappedValue = false
            } catch {
                failure = error.localizedDescription
            }
        }
    }

    /// 相册里挑的图先传进素材库(和网页端「从相册上传」同一个接口),拿到 id 当参考图。
    private func upload(_ items: [PhotosPickerItem]) {
        guard !items.isEmpty, let client = session.client, let workspace = session.workspace else { return }
        picks = []
        uploading = true
        Task {
            defer { uploading = false }
            let library = AssetLibrary()
            for item in items {
                guard let data = try? await item.loadTransferable(type: Data.self) else { continue }
                do {
                    let id = try await library.importFile(client: client, workspaceID: workspace.id, data: data,
                                                          filename: "photo-\(UUID().uuidString.prefix(8)).jpg", contentType: "image/jpeg")
                    references.append(id)
                } catch {
                    failure = error.localizedDescription
                }
            }
        }
    }
}
