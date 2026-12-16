"""导出完成后的自动语义视觉质检。

渲染 worker 在成片入库后调用这里的钩子:用用户已配置的视觉连接看 4 帧画面,检查主体裁切、字幕遮挡、
文字截断、空镜/黑屏和排版冲突。没有视觉提供方、抽帧失败或模型出错时返回 skipped/error,绝不把
已经成功导出的成片判失败。
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Asset
from app.domain.analysis.service import (
    AnalysisError,
    build_messages,
    call_vision_model,
    extract_video_frames,
    select_analysis_connection,
)
from app.domain.billing.usage import billable, once
from app.media.image_preview import browser_compatible_image
from app.media.paths import resolve_key

QA_FRAMES = 4
QA_PROMPT = """你是 Mosael 的成片质检员。看下面按时间顺序均匀抽出的成片画面,只检查会影响成片观感的问题:
1. 主体被裁掉、被字幕/花字/其他元素挡住,或焦点跑偏;
2. 字幕/花字超出安全区、被画面边缘截断、互相重叠或过小难读;
3. 明显黑屏、空镜、重复帧或与成片内容不符的画面;
4. 其他明显排版或合成错误。
不要评价创意、风格、演技或剧情;没有问题时 verdict 为 pass。
只返回一个 JSON 对象,不要 markdown 代码块,格式:
{"verdict":"pass|warn|fail","summary":"一句话结论","issues":[{"severity":"low|medium|high","code":"subject_cropped|subtitle_occluded|text_clipped|black_frame|empty_frame|layout|other","at_seconds":0,"note":"..."}]}"""


def parse_qa_answer(answer: str) -> dict[str, Any]:
    """把模型的回答解析成稳定结构;模型偶发非 JSON 时保留摘要而不是让质检崩掉。"""
    text = (answer or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            raw = json.loads(text[start:end + 1])
        except (TypeError, ValueError):
            raw = None
    else:
        raw = None
    if not isinstance(raw, dict):
        return {"verdict": "unknown", "summary": answer.strip()[:500], "issues": []}
    verdict = str(raw.get("verdict") or "warn").lower()
    if verdict not in ("pass", "warn", "fail"):
        verdict = "warn"
    issues: list[dict[str, Any]] = []
    for item in raw.get("issues") if isinstance(raw.get("issues"), list) else []:
        if not isinstance(item, dict):
            continue
        severity = str(item.get("severity") or "low").lower()
        if severity not in ("low", "medium", "high"):
            severity = "low"
        at = item.get("at_seconds")
        try:
            seconds = float(at) if at is not None else None
        except (TypeError, ValueError):
            seconds = None
        issues.append({
            "severity": severity,
            "code": str(item.get("code") or "other")[:40],
            "at_seconds": round(seconds, 2) if seconds is not None and seconds == seconds else None,
            "note": str(item.get("note") or "")[:500],
        })
    return {"verdict": verdict, "summary": str(raw.get("summary") or "")[:500], "issues": issues[:12]}


def review_export(db: Session, asset: Asset, user_id: str | None) -> dict[str, Any]:
    """渲染完成后的自动语义视觉质检(尽力而为,不抛异常给渲染 worker)。"""
    if asset.kind not in ("image", "video") or not asset.file_key:
        return {"status": "skipped", "reason": "unsupported_asset"}
    path = resolve_key(asset.file_key)
    if not path.is_file():
        return {"status": "skipped", "reason": "file_missing"}
    try:
        if asset.kind == "image":
            compatible = browser_compatible_image(path, path.parent)
            if compatible is None:
                return {"status": "skipped", "reason": "image_unconvertible"}
            images = [compatible[0].read_bytes()]
        else:
            images = extract_video_frames(path, count=QA_FRAMES)
    except (AnalysisError, Exception) as exc:  # noqa: BLE001 抽帧/ffmpeg 失败不拖垮导出
        return {"status": "skipped", "reason": "frame_extract_failed", "error": str(exc)[:200]}
    if not images:
        return {"status": "skipped", "reason": "no_frames"}
    try:
        profile = select_analysis_connection(db, None, user_id)
    except AnalysisError as exc:
        return {"status": "skipped", "reason": "no_vision_provider", "detail": str(exc)[:200]}
    messages = build_messages(asset, QA_PROMPT, images)
    try:
        with billable(
            db, user_id=user_id, capability="chat", operation="analyze_asset",
            workspace_id=asset.workspace_id, idempotency_key=once("export_visual_qa"),
            source_type="asset", source_id=asset.id,
        ) as call:
            answer = call_vision_model(db, profile, messages, call)
    except Exception as exc:  # noqa: BLE001 视觉服务失败时保留成片成功状态
        return {"status": "error", "provider": profile.vendor, "error": str(exc)[:300]}
    parsed = parse_qa_answer(answer)
    return {"status": "ok", "provider": profile.vendor, "frames": len(images), **parsed}
