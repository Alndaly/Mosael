# PaddleOCR offline text recognition

Recognizes text on scanned PDFs and still images. Each page becomes a numbered Markdown section. For structured Office files and tables in text PDFs, use Docling.

1. Prepare a dedicated Python 3.11 environment, e.g. `uv venv --python 3.11 .ocr`, then `uv pip install --python .ocr/bin/python paddleocr==3.8.0 paddlepaddle==3.3.1`. On Windows use `.ocr\Scripts\python.exe`. Check [PaddlePaddle platform support](https://www.paddlepaddle.org.cn/install/quick) before installing.
2. Obtain matching detection and recognition inference models from the [official OCR guide](https://www.paddleocr.ai/main/en/version3.x/pipeline_usage/OCR.html). Tested with PP-OCRv5_mobile_det and PP-OCRv5_mobile_rec. Extract each to a separate folder containing `inference.yml`, `inference.json` and `inference.pdiparams`.
3. In Plugins create a connection, specify the trusted interpreter and both model folders as absolute paths, grant process launch, enable the connection and run **Check local environment**. Choose it for document parsing.

Processing uses CPU. The plugin does not install or fetch models. It skips orientation correction, unwarping and layout analysis. Use upright pages and a model pair for the document language. Document limits are 200 MB and 200 pages.
