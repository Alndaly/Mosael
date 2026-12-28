"""Online Google Document AI OCR and layout extraction."""

import base64
from pathlib import Path

from cloud_api import Failure, api, identifier, output_dir, read_file, run, setting


def sections(blocks):
    for block in blocks:
        if text := block.get("textBlock"):
            prefix = (
                "## " if text.get("type") in {"title", "heading-1", "heading-2"} else ""
            )
            if text.get("text"):
                yield prefix + text["text"]
            yield from sections(text.get("blocks", []))
        if table := block.get("tableBlock"):
            rows = table.get("headerRows", []) + table.get("bodyRows", [])
            markdown = []
            for index, row in enumerate(rows):
                cells = [
                    " ".join(sections(cell.get("blocks", []))).replace("|", "&#124;")
                    for cell in row["cells"]
                ]
                markdown.append("| " + " | ".join(cells) + " |")
                if not index:
                    markdown.append("|" + " --- |" * len(cells))
            yield "\n".join(markdown)


def parse(tool, data):
    region = identifier("REGION", "us").lower()
    url = (
        f"https://{region}-documentai.googleapis.com/v1/projects/{identifier('PROJECT_ID')}/"
        f"locations/{region}/processors/{identifier('PROCESSOR')}:process"
    )
    suffix = Path(data.get("filename") or data["file"]).suffix.lower()
    mime = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpeg": "image/jpeg",
        ".jpg": "image/jpeg",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }.get(suffix)
    if not mime:
        raise Failure(
            "Please choose a PDF, image or DOCX supported by the configured processor."
        )
    doc = api(
        url,
        {"Authorization": "Bearer " + setting("ACCESS_TOKEN")},
        {
            "rawDocument": {
                "mimeType": mime,
                "content": base64.b64encode(read_file(data, 30)).decode(),
            },
            "fieldMask": "text,pages.layout,documentLayout",
        },
    )["document"]
    text = doc.get("text", "")
    pages = []
    for n, page in enumerate(doc.get("pages", []), 1):
        spans = page.get("layout", {}).get("textAnchor", {}).get("textSegments", [])
        part = "".join(
            text[int(s.get("startIndex", 0)) : int(s["endIndex"])] for s in spans
        )
        if part.strip():
            pages.append(f"<!-- page: {n} -->\n{part}")
    layout = list(sections(doc.get("documentLayout", {}).get("blocks", [])))
    content = "\n\n".join(layout or pages) or text
    if not content.strip():
        raise Failure("Document processor returned no text.")
    (output_dir() / "document.md").write_text(content, encoding="utf-8")
    return {"markdown": "document.md", "pages": len(doc.get("pages", []))}


if __name__ == "__main__":
    run(parse)
