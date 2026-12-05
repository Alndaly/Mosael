import MosaelCore
import MosaelUI
import PhotosUI
import SwiftUI

/// 创作页:从作品流右下角的「创作」进来,写完发出去就回到作品流(新的那件已经在流里转着进度)。
///
/// 一页只做这一件事,所以不出现分区栏。从上到下是做决定的顺序:出什么(图 / 片 / 声)→ 写什么 → 照着哪张图、用哪个模型 → 生成。
///
/// 布局:页面底(分组底色)上只有一张卡,卡**撑满**分段控件与底部「生成」之间的全部高度 —— 写字的地方随屏幕和键盘伸缩,
/// 不是固定几行、下半截空着。卡里只分两层,中间一条分隔线:上面是内容(提示词,有参考图时贴在它下面),
/// 下面是一条控件栏(左边带参考图、右边选模型)。控件栏一直在,换模型时写字区不会跳。
/// 提示词是多行的(回车是换行):在写字区里往下拖、或点卡外空白处收起键盘。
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

    private var models: [GenerationModel] { studio.models(for: kind) }

    private var model: GenerationModel? {
        models.first { $0.id == modelID } ?? studio.defaultModel(for: kind)
    }

    /// 参考图只对吃参考图的模型有意义;换到不吃的模型时已选的图留着(换回来还在),只是不显示、不发送。
    private var takesReferences: Bool { model?.takesReferences == true }

    var body: some View {
        VStack(spacing: Spacing.section) {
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
        .padding([.horizontal, .top], Spacing.section)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .dismissesKeyboardOnBackgroundTap()
        .background(Color(.systemGroupedBackground))
        .navigationTitle(Text("创作", bundle: .module))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.visible, for: .navigationBar)
        //: 这一页在写东西:不让分区栏抢位置、引人跳走。返回键回作品流。
        .toolbarVisibility(.hidden, for: .tabBar)
        .safeAreaInset(edge: .bottom, spacing: 0) { generateButton }
        .onChange(of: picks) { _, items in upload(items) }
        .onChange(of: kind) { _, _ in modelID = nil }
        .onAppear { writing = true }
    }

    // MARK: - 几块

    /// 一张卡:内容(提示词 + 参考图)/ 一条分隔线 / 控件栏。卡只画一层底色,不再套第二圈框。
    private var composeCard: some View {
        VStack(spacing: 0) {
            promptEditor
                .frame(maxHeight: .infinity)
            if takesReferences, !references.isEmpty {
                referenceStrip
                    .padding(.horizontal, Spacing.section)
                    .padding(.bottom, Spacing.section)
            }
            Divider()
            controlBar
                .padding(.horizontal, Spacing.section)
                .padding(.vertical, Spacing.block)
        }
        .background(Color(.secondarySystemGroupedBackground), in: .rect(cornerRadius: 20))
    }

    /// 写字区:`TextEditor` 撑满并在内部滚动(`TextField` 只能按行数长高,长到上限就截住,撑不满一张卡)。
    private var promptEditor: some View {
        TextEditor(text: $prompt)
            .focused($writing)
            .scrollContentBackground(.hidden)
            .scrollDismissesKeyboard(.interactively)
            .overlay(alignment: .topLeading) {
                if prompt.isEmpty {
                    Text(promptPlaceholder, bundle: .module)
                        .foregroundStyle(.tertiary)
                        //: 对齐 TextEditor 自带的文字内边距(上 8、左 5),占位字和光标落在同一处。
                        .padding(.top, 8)
                        .padding(.leading, 5)
                        .allowsHitTesting(false)
                }
            }
            .padding(Spacing.block)
    }

    /// 已带上的参考图:内容层,小方块(比卡小一级的圆角),角上一个「去掉」。
    private var referenceStrip: some View {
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
            }
        }
    }

    /// 控件栏:左边带参考图(模型吃参考图时才有),右边选模型。一个模型都没有时,这一栏改成一句说明:去哪里加。
    @ViewBuilder
    private var controlBar: some View {
        if models.isEmpty {
            Label {
                Text(noModelHint, bundle: .module)
            } icon: {
                Image(systemName: "exclamationmark.circle")
            }
            .font(.footnote)
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, minHeight: chipHeight, alignment: .leading)
        } else {
            HStack(spacing: Spacing.block) {
                if takesReferences { referencePicker }
                Spacer(minLength: 0)
                modelChip
            }
        }
    }

    /// 带参考图:控件层的胶囊,和模型胶囊同高、同底。
    private var referencePicker: some View {
        PhotosPicker(selection: $picks, maxSelectionCount: 4, matching: .images) {
            HStack(spacing: Spacing.inline) {
                if uploading { ProgressView().controlSize(.small) } else { Image(systemName: "photo.badge.plus") }
                Text("参考图", bundle: .module)
            }
            .modifier(ChipStyle())
        }
        .tint(.primary)
        .disabled(uploading)
        .accessibilityLabel(Text("从相册带参考图", bundle: .module))
    }

    /// 模型:控件层的胶囊,点开是系统菜单。和网页端输入面板里的模型选择同一个意思。
    private var modelChip: some View {
        Menu {
            Picker(selection: Binding(get: { model?.id }, set: { modelID = $0 })) {
                ForEach(models) { option in
                    Text(option.label).tag(Optional(option.id))
                }
            } label: {
                Text("模型", bundle: .module)
            }
            .pickerStyle(.inline)
        } label: {
            HStack(spacing: Spacing.inline) {
                Image(systemName: kindIcon).foregroundStyle(.secondary)
                Text(model?.label ?? "").lineLimit(1)
                Image(systemName: "chevron.up.chevron.down").font(.caption2).foregroundStyle(.tertiary)
            }
            .modifier(ChipStyle())
        }
        //: Menu 会把整个标签染成强调色;这是「当前选的是什么」,不是链接。
        .tint(.primary)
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
        //: 和卡之间、和屏幕两边都是段间距;离底边只留一格块间距(底下已经有 Home 条的安全区)。
        .padding([.horizontal, .top], Spacing.section)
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

    private var noModelHint: LocalizedStringKey {
        switch kind {
        case .image: "还没有能出图的模型。在电脑上的「设置 → 供应商」里添加一个。"
        case .video: "还没有能出视频的模型。在电脑上的「设置 → 供应商」里添加一个。"
        case .audio: "还没有能出音频的模型。在电脑上的「设置 → 供应商」里添加一个。"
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

/// 控件栏的高度:两颗胶囊、以及没有模型时那句说明,都占这么高,换来换去写字区不跳。
private let chipHeight: CGFloat = 32

/// 控件栏胶囊的统一外形:小字、淡底、固定高度。
private struct ChipStyle: ViewModifier {
    func body(content: Content) -> some View {
        content
            .font(.footnote.weight(.medium))
            .padding(.horizontal, Spacing.section)
            .frame(height: chipHeight)
            .background(.quaternary, in: .capsule)
    }
}
