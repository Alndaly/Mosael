"""PaddleOCR 3.x, using only a local text detection and recognition model pair."""

from pathlib import Path

from offline_runtime import Unavailable, markdown, message, serve, setting


def _model(key, role):
    folder = setting(key, directory=True)
    if not all((folder / name).is_file() for name in ("inference.yml", "inference.pdiparams", "inference.json")):
        raise Unavailable(
            message(f"{key} 需要完整的 Paddle 3 推理模型。", f"{key} needs a full Paddle 3 inference model.")
        )
    import yaml

    name = yaml.safe_load((folder / "inference.yml").read_text(encoding="utf-8"))["Global"]["model_name"]
    if not name.endswith("_" + role):
        raise Unavailable(message(f"{key} 模型类型错误。", f"Wrong model type for {key}."))
    return name, str(folder)


def worker(tool, payload):
    det, detection = _model("DETECTION_DIR", "det")
    rec, recognition = _model("RECOGNITION_DIR", "rec")
    from paddleocr import PaddleOCR

    engine = PaddleOCR(
        device="cpu",
        text_detection_model_name=det,
        text_detection_model_dir=detection,
        text_recognition_model_name=rec,
        text_recognition_model_dir=recognition,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )
    if tool == "check_environment":
        return {"ready": True, "detection": det, "recognition": rec}
    source = Path(payload["file"])
    if source.suffix.lower() not in (".pdf", ".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"):
        raise Unavailable(message("请提供 PDF 或扫描图。", "Provide a PDF or scan."))
    pages = engine.predict_iter(input=str(source))
    return markdown("\n\n".join(page["rec_texts"]) for page in pages)


if __name__ == "__main__":
    serve("document_parse")
