/// 每种任务的图标(SF Symbols):和网页端 `components/jobs/jobKinds.tsx` 的 `JOB_KIND_ICONS` 一一对应 ——
/// 同一种任务在两处说的是同一个意思(转写是字幕、分离是分层,见那张表的注释)。没列的用通用的「活动」。
enum TaskSymbols {
    static func symbol(for kind: String) -> String {
        table[kind] ?? "waveform.path.ecg"
    }

    private static let table: [String: String] = [
        "workflow": "arrow.triangle.branch",
        "publish": "paperplane",
        "render": "square.and.arrow.down",
        "transcribe": "captions.bubble",
        "subtitle_dub": "captions.bubble",
        "ai_generation": "sparkles",
        "tts": "waveform",
        "podcast": "dot.radiowaves.left.and.right",
        "voice_enroll": "icloud.and.arrow.up",
        "media_tool_install": "externaldrive.badge.plus",
        "url_import": "link",
        "video_to_gif": "film",
        "denoise_audio": "waveform",
        "separate_audio": "square.3.layers.3d",
        "clip_audio": "waveform",
        "document_parse": "doc.text",
        "trim": "scissors",
        "tighten_pauses": "waveform",
        "board_write": "pencil.line",
        "board_run": "wrench.and.screwdriver",
        "entity_draw": "rotate.3d",
        "proxy": "film.stack",
        "model_download": "externaldrive.badge.plus",
        "node_install": "shippingbox",
        "model_previews": "photo.badge.arrow.down",
        "shot_breakdown": "film.stack",
        "scrub_metadata": "eraser",
    ]
}
