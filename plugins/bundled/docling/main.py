"""Office and native PDF conversion with local Docling models. No implicit OCR downloads."""

import os
from pathlib import Path

from offline_runtime import Unavailable, markdown, message, serve, setting


def worker(tool, payload):
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    formats = [InputFormat.DOCX, InputFormat.PPTX, InputFormat.XLSX]
    options = {}
    if os.environ.get("ARTIFACTS_DIR"):
        root = setting("ARTIFACTS_DIR", directory=True)
        pipeline = PdfPipelineOptions(
            artifacts_path=root, enable_remote_services=False, allow_external_plugins=False, do_ocr=False
        )
        options[InputFormat.PDF] = PdfFormatOption(pipeline_options=pipeline)
        formats.append(InputFormat.PDF)
    converter = DocumentConverter(allowed_formats=formats, format_options=options)
    if tool == "check_environment":
        if options:
            try:
                converter.initialize_pipeline(InputFormat.PDF)
            except (FileNotFoundError, RuntimeError, ValueError) as exc:
                raise Unavailable(
                    message(
                        "ARTIFACTS_DIR 中的模型缺失或与 Docling 版本不匹配，请检查版面和表格模型。",
                        "Missing or incompatible layout or table models in ARTIFACTS_DIR. Check the Docling version.",
                    )
                ) from exc
        return {"ready": True, "formats": [item.value for item in formats]}
    source = Path(payload["file"])
    if source.suffix.lower() == ".pdf" and not options:
        raise Unavailable(
            message("PDF 需要配置 ARTIFACTS_DIR 模型目录。", "For PDF, set ARTIFACTS_DIR to the model directory.")
        )
    if source.suffix.lower().lstrip(".") not in {item.value for item in formats}:
        raise Unavailable(message("仅支持 DOCX、PPTX、XLSX 或文字 PDF。", "Expected DOCX, PPTX, XLSX or a text PDF."))
    result = converter.convert(source, max_num_pages=200, max_file_size=200 * 1024 * 1024)
    document = result.document
    if result.input.format == InputFormat.PDF and document.pages:
        return markdown(document.export_to_markdown(page_no=n) for n in sorted(document.pages))
    return markdown([document.export_to_markdown()])


if __name__ == "__main__":
    serve("document_parse")
