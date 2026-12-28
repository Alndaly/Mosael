# Docling local document parsing

Convert DOCX, PPTX and XLSX into Markdown. For text PDFs, local layout and table models preserve page boundaries and tables. For image-only scans choose PaddleOCR or Apple Vision.

1. Use a trusted environment. Tested with `uv venv --python 3.11 .docs` and `uv pip install --python .docs/bin/python docling==2.159.2`. On Windows use `.docs\Scripts\python.exe`.
2. Office only needs the Python packages. For PDF support, use [Docling's model preparation guide](https://docling-project.github.io/docling/usage/advanced_options/) and download the layout and table models before going offline. Keep the subfolders from `docling-tools models download` intact. Use weights and configuration from the same release. Old model caches may have incompatible label names.
3. In Plugins create a connection. Enter the absolute interpreter path and, for PDF, the model folder in `ARTIFACTS_DIR`. Grant process launch, enable and run **Check local environment**. Verify that the format list includes PDF before selecting this connection for PDFs.

No hosted model calls, automatic model downloads or OCR. Limits are 200 MB and 200 pages. A text PDF is split by page. An Office document is delivered as one Markdown document.
