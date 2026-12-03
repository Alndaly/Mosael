import MosaelCore
import MosaelUI
import SwiftUI

/// 当前对话里等人拍板的确认卡。智能体被一张卡拦着,卡必须一直看得到。
struct PendingConfirmationsView: View {
    let store: ConfirmationStore
    let connection: Connection
    let workspaceID: String
    let sessionID: String

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            ForEach(store.cards) { card in
                PendingConfirmationCard(
                    card: card,
                    busy: store.busyID == card.id,
                    onApprove: { choices in
                        Task {
                            await store.approve(
                                connection: connection, card: card, choices: choices,
                                workspaceID: workspaceID, sessionID: sessionID
                            )
                        }
                    },
                    onReject: {
                        Task {
                            await store.reject(
                                connection: connection, card: card,
                                workspaceID: workspaceID, sessionID: sessionID
                            )
                        }
                    }
                )
            }
        }
    }
}

private struct PendingConfirmationCard: View {
    let card: PendingConfirmation
    let busy: Bool
    let onApprove: ([String: Bool]) -> Void
    let onReject: () -> Void

    @State private var choices: [String: Bool]

    init(card: PendingConfirmation, busy: Bool,
         onApprove: @escaping ([String: Bool]) -> Void, onReject: @escaping () -> Void) {
        self.card = card
        self.busy = busy
        self.onApprove = onApprove
        self.onReject = onReject
        _choices = State(initialValue: card.choices)
    }

    private var permissionLabel: String {
        switch card.permission {
        case "edit": String(localized: "编辑", bundle: .module)
        case "destroy": String(localized: "永久删除", bundle: .module)
        case "ai-cost": String(localized: "AI 成本", bundle: .module)
        case "render-cost": String(localized: "渲染成本", bundle: .module)
        case "external": String(localized: "对外生效", bundle: .module)
        default: card.permission
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.block) {
            HStack(spacing: Spacing.inline) {
                Image(systemName: "exclamationmark.shield")
                    .foregroundStyle(.orange)
                Text("需要你确认", bundle: .module)
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                Spacer(minLength: 0)
                Text(permissionLabel)
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
            }

            Text(card.headline)
                .font(.subheadline.weight(.semibold))
                .fixedSize(horizontal: false, vertical: true)

            if !card.warning.isEmpty {
                Label(card.warning, systemImage: "exclamationmark.triangle.fill")
                    .font(.caption)
                    .foregroundStyle(.orange)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if card.summary != card.headline, !card.summary.isEmpty {
                Text(card.summary)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(4)
                    .fixedSize(horizontal: false, vertical: true)
            }

            ForEach(choices.keys.sorted(), id: \.self) { key in
                Toggle(isOn: Binding(
                    get: { choices[key] ?? false },
                    set: { choices[key] = $0 }
                )) {
                    Text(key == "enable" ? String(localized: "建好就启用", bundle: .module) : key)
                        .font(.footnote)
                }
                .tint(.mosaelAccent)
            }

            HStack(spacing: Spacing.block) {
                Button {
                    onApprove(choices)
                } label: {
                    Group {
                        if busy { ProgressView() } else { Text("允许一次", bundle: .module) }
                    }
                    .frame(minWidth: 72)
                }
                .buttonStyle(.borderedProminent)
                .disabled(busy)

                Button(role: .destructive) {
                    onReject()
                } label: {
                    Text("拒绝", bundle: .module)
                }
                .buttonStyle(.bordered)
                .disabled(busy)

                Spacer(minLength: 0)
            }
        }
        .padding(Spacing.section)
        .background(.quaternary, in: .rect(cornerRadius: 16))
        .onChange(of: card.choices) { _, next in
            choices = next
        }
    }
}
