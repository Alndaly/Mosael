import MosaelCore
import MosaelUI
import PhotosUI
import SwiftUI

/// 创作页:从作品流右下角的「创作」进来,写完发出去就回到作品流(新的那件已经在流里转着进度)。
///
/// 一页只做这一件事,所以不出现分区栏。层级:页面底(分组底色)→ 一张内容卡(写的字、参考图)→ 卡里的控件(模型胶囊),
/// 最下面浮着一颗玻璃「生成」;从上到下是做决定的顺序 —— 出什么(图 / 片)、写什么、照着哪张图、用哪个模型。提示词是多行的(回车是换行):拖动内容或点空白处收起键盘。
struct CreatePage: View {
    @Environment(SessionStore.self) private var session
    @Environment(\.dismiss) private var dismiss
    let studio: StudioStore

    @State private var kind: GenerationKind = .image
    @State private var prompt = ""
    @State private var modelID: String?
    @State private var picks: [PhotosPickerItem] = []
    @State private var references: [AssetSummary] = []
    @State private var uploading = false
    @State private var sending = false
    @Environment(ToastCenter.self) private var toasts
    @FocusState private var writing: Bool

    private var model: GenerationModel? {
        studio.models(for: kind).first { $0.id == modelID } ?? studio.defaultModel(for: kind)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Spacing.section) {
                Picker(selection: $kind) {
                    Text("图片", bundle: .module).tag(GenerationKind.image)
                    Text("视频", bundle: .module).tag(GenerationKind.video)
                    Text("音频", bundle: .module).tag(GenerationKind.audio)
                } label: {
                    Text("出什么", bundle: .module)
                }
                .pickerStyle(.segmented)

                composeCard
            }
            .padding(Spacing.section)
            .dismissesKeyboardOnBackgroundTap()
        }
        .scrollDismissesKeyboard(.interactively)
        .background(Color(.systemGroupedBackground))
        .navigationTitle(Text("创作", bundle: .module))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.visible, for: .navigationBar)
        //: 这一页在写东西:不让分区栏抢位置、引人跳走。返回键回作品流。
        .toolbarVisibility(.hidden, for: .tabBar)
        .safeAreaInset(edge: .bottom) { generateButton }
        .onChange(of: picks) { _, items in upload(items) }
        .onChange(of: kind) { _, _ in modelID = nil }
        .onAppear { writing = true }
    }

    // MARK: - 几块

    /// 一张内容卡,里面分三层:写的字(正文)、参考图(内容)、控件条(模型)。
    /// 控件不再是和正文一样的白色大块 —— 层级用「容器 → 内容 → 控件」区分:卡是次级面,控件是更淡的胶囊。
    private var composeCard: some View {
        VStack(alignment: .leading, spacing: Spacing.section) {
            TextField(promptPlaceholder, text: $prompt, axis: .vertical)
                .lineLimit(6...14)
                .focused($writing)
            if model?.takesReferences == true {
                referenceRow
            }
            HStack(spacing: Spacing.block) {
                modelChip
                Spacer(minLength: 0)
            }
        }
        .padding(Spacing.section + 4)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(Color(.secondarySystemGroupedBackground), in: .rect(cornerRadius: 20))
    }

    /// 参考图:内容层,小方块(比卡小一级的圆角);「+」是控件,用控件那一档的淡底。
    private var referenceRow: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Spacing.block) {
                ForEach(references) { reference in
                    AssetImage(reference.id)
                        .frame(width: 64, height: 64)
                        .clipShape(.rect(cornerRadius: 10))
                        .previewOnTap(.asset(reference.id))
                        .overlay(alignment: .topTrailing) {
                            Button {
                                references.removeAll { $0.id == reference.id }
                            } label: {
                                Image(systemName: "xmark.circle.fill")
                                    .symbolRenderingMode(.palette)
                                    .foregroundStyle(.white, .black.opacity(0.55))
                            }
                            .padding(Spacing.inline)
                            .accessibilityLabel(Text("去掉这张参考图", bundle: .module))
                        }
                }
                PhotosPicker(selection: $picks, maxSelectionCount: 4, matching: .images) {
                    VStack(spacing: 2) {
                        if uploading { ProgressView() } else { Image(systemName: "photo.badge.plus").font(.title3) }
                        Text("参考图", bundle: .module).font(.caption2)
                    }
                    .frame(width: 64, height: 64)
                    .foregroundStyle(.secondary)
                    .background(.quaternary, in: .rect(cornerRadius: 10))
                }
                .disabled(uploading)
                .accessibilityLabel(Text("从相册带参考图", bundle: .module))
            }
        }
    }

    /// 模型:控件层的胶囊(淡底、小字),点开是系统菜单。和网页端输入面板里的模型选择同一个位置、同一个意思。
    private var modelChip: some View {
        Menu {
            Picker(selection: Binding(get: { model?.id }, set: { modelID = $0 })) {
                ForEach(studio.models(for: kind)) { option in
                    Text(option.label).tag(Optional(option.id))
                }
            } label: {
                Text("模型", bundle: .module)
            }
            .pickerStyle(.inline)
        } label: {
            HStack(spacing: Spacing.inline + 2) {
                Image(systemName: kindIcon).foregroundStyle(.secondary)
                Text(model?.label ?? String(localized: "没有可用的模型", bundle: .module)).lineLimit(1)
                Image(systemName: "chevron.up.chevron.down").font(.caption2).foregroundStyle(.tertiary)
            }
            .font(.footnote.weight(.medium))
            .padding(.horizontal, Spacing.section)
            .frame(height: 32)
            .background(.quaternary, in: .capsule)
        }
        //: Menu 会把整个标签染成强调色;这是「当前选的是什么」,不是链接。
        .tint(.primary)
        .disabled(studio.models(for: kind).isEmpty)
        .accessibilityLabel(Text("模型", bundle: .module))
    }

    private var generateButton: some View {
        Button(action: generate) {
            ZStack {
                Label(String(localized: "生成", bundle: .module), systemImage: "sparkles").opacity(sending ? 0 : 1)
                if sending { ProgressView().tint(.white) }
            }
            .font(.headline)
            .frame(maxWidth: .infinity)
            .frame(height: 52)
        }
        .buttonStyle(.glassProminent)
        .disabled(!canGenerate)
        .padding(.horizontal, Spacing.section)
        .padding(.bottom, Spacing.block)
    }

    // MARK: - 动作

    private var promptPlaceholder: LocalizedStringKey {
        switch kind {
        case .image: "描述你想要的画面…"
        case .video: "描述你想要的镜头…"
        case .audio: "描述你想要的音乐…"
        }
    }

    private var kindIcon: String {
        switch kind {
        case .image: "photo"
        case .video: "film"
        case .audio: "waveform"
        }
    }

    private var canGenerate: Bool {
        !sending && !uploading && model != nil && !prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func generate() {
        guard let connection = session.connection, let workspace = session.workspace, let model else { return }
        let text = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        sending = true
        writing = false
        Task {
            defer { sending = false }
            do {
                try await studio.generate(connection: connection, workspaceID: workspace.id, prompt: text, model: model,
                                          references: model.takesReferences ? references.map(\.id) : [])
                dismiss()
            } catch {
                toasts.show(error.userMessage, style: .failure)
            }
        }
    }

    /// 相册里挑的图先传进素材库(和网页端同一个接口),拿到的素材当参考图。
    private func upload(_ items: [PhotosPickerItem]) {
        guard !items.isEmpty, let client = session.client, let workspace = session.workspace else { return }
        picks = []
        uploading = true
        Task {
            defer { uploading = false }
            for item in await PickedFiles.items(from: items) {
                do {
                    references.append(try await AssetUpload.upload(client: client, workspaceID: workspace.id, item: item))
                } catch {
                    toasts.show(error.userMessage, style: .failure)
                }
            }
        }
    }
}
