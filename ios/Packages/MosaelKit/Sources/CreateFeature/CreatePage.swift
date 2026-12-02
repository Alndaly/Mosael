import MosaelCore
import MosaelUI
import PhotosUI
import SwiftUI

/// 创作页:从作品流右下角的「创作」进来,写完发出去就回到作品流(新的那件已经在流里转着进度)。
///
/// 一页只做这一件事,所以不出现分区栏;从上到下就是做决定的顺序 —— 出什么(图 / 片)、写什么、照着哪张图(模型收参考图时才出现)、
/// 用哪个模型,最下面一颗「生成」。提示词是多行的(回车是换行):拖动内容或点空白处收起键盘。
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
    @State private var failure: String?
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
                } label: {
                    Text("出什么", bundle: .module)
                }
                .pickerStyle(.segmented)

                promptCard

                if model?.takesReferences == true {
                    referenceRow
                }

                modelRow

                if let failure {
                    Label(failure, systemImage: "exclamationmark.triangle.fill")
                        .font(.footnote)
                        .foregroundStyle(.red)
                }
            }
            .padding(Spacing.section)
            .dismissesKeyboardOnBackgroundTap()
        }
        .scrollDismissesKeyboard(.interactively)
        .background(Color(.systemGroupedBackground))
        .navigationTitle(Text("创作", bundle: .module))
        .navigationBarTitleDisplayMode(.inline)
        //: 这一页在写东西:不让分区栏抢位置、引人跳走。返回键回作品流。
        .toolbarVisibility(.hidden, for: .tabBar)
        .safeAreaInset(edge: .bottom) { generateButton }
        .onChange(of: picks) { _, items in upload(items) }
        .onChange(of: kind) { _, _ in modelID = nil }
        .onAppear { writing = true }
    }

    // MARK: - 几块

    private var promptCard: some View {
        TextField(String(localized: kind == .image ? "描述你想要的画面…" : "描述你想要的镜头…", bundle: .module),
                  text: $prompt, axis: .vertical)
            .lineLimit(6...14)
            .focused($writing)
            .padding(Spacing.section + 4)
            .frame(maxWidth: .infinity, alignment: .topLeading)
            .background(Color(.secondarySystemGroupedBackground), in: .rect(cornerRadius: 16))
    }

    private var referenceRow: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            Text("参考图", bundle: .module)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.secondary)
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: Spacing.block) {
                    ForEach(references) { reference in
                        AssetImage(reference.id)
                            .frame(width: 72, height: 72)
                            .clipShape(.rect(cornerRadius: 12))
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
                        Group {
                            if uploading { ProgressView() } else { Image(systemName: "plus").font(.title3) }
                        }
                        .frame(width: 72, height: 72)
                        .foregroundStyle(.secondary)
                        .background(Color(.secondarySystemGroupedBackground), in: .rect(cornerRadius: 12))
                    }
                    .disabled(uploading)
                    .accessibilityLabel(Text("从相册带参考图", bundle: .module))
                }
            }
        }
    }

    private var modelRow: some View {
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
            HStack(spacing: Spacing.section) {
                Image(systemName: kind == .image ? "photo" : "film")
                    .foregroundStyle(.secondary)
                    .frame(width: 20)
                VStack(alignment: .leading, spacing: 2) {
                    Text(model?.label ?? String(localized: "没有可用的模型", bundle: .module))
                        .foregroundStyle(.primary)
                    if let source = model?.source, !source.isEmpty {
                        Text(source).font(.footnote).foregroundStyle(.secondary)
                    }
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.up.chevron.down").font(.footnote).foregroundStyle(.tertiary)
            }
            .padding(.horizontal, Spacing.section + 4)
            .frame(minHeight: 56)
            .background(Color(.secondarySystemGroupedBackground), in: .rect(cornerRadius: 16))
        }
        //: Menu 会把整个标签染成强调色;这一行是「当前选的是什么」,不是链接。
        .tint(.primary)
        .disabled(studio.models(for: kind).isEmpty)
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

    private var canGenerate: Bool {
        !sending && !uploading && model != nil && !prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func generate() {
        guard let client = session.client, let workspace = session.workspace, let model else { return }
        let text = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        sending = true
        failure = nil
        writing = false
        Task {
            defer { sending = false }
            do {
                try await studio.generate(client: client, workspaceID: workspace.id, prompt: text, model: model,
                                          references: model.takesReferences ? references.map(\.id) : [])
                dismiss()
            } catch {
                failure = error.localizedDescription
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
                    failure = error.localizedDescription
                }
            }
        }
    }
}
