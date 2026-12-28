# PaddleOCR 离线文字识别

提取扫描 PDF 和图片中的文字，每页对应一段带页码的 Markdown。Office 文件和文字 PDF 中的表格可用 Docling。

1. 先查阅 [PaddlePaddle 平台支持](https://www.paddlepaddle.org.cn/install/quick)，用 `uv venv --python 3.11 .ocr` 建独立环境，执行 `uv pip install --python .ocr/bin/python paddleocr==3.8.0 paddlepaddle==3.3.1`。Windows 解释器路径用 `.ocr\Scripts\python.exe`。
2. 在 [官方使用指南](https://www.paddleocr.ai/main/version3.x/pipeline_usage/OCR.html) 选择匹配的检测和识别推理模型。实测组合为 PP-OCRv5_mobile_det 与 PP-OCRv5_mobile_rec。分别解压到两个目录，确保各含 `inference.yml`、`inference.json` 和 `inference.pdiparams`。
3. 在插件页新建连接，填写可信解释器和两个模型目录的绝对路径，允许启动进程，启用后运行“检查本机环境”。通过后即可选作文档解析提供方。

仅用 CPU，运行时不安装依赖或下载模型。请使用摆正的扫描件，按原文语言选择模型。当前不做方向校正、曲面矫正和版面分析。文档上限为 200 MB、200 页。
