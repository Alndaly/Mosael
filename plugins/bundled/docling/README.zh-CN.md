# Docling 本地文档解析

将 DOCX、PPTX、XLSX 转为 Markdown。准备本地版面和表格模型后，可按页解析带文字层的 PDF。图片版扫描件建议用 PaddleOCR 或 Apple Vision。

1. 建议用可信的独立环境。实测命令为 `uv venv --python 3.11 .docs` 和 `uv pip install --python .docs/bin/python docling==2.159.2`。Windows 解释器路径用 `.docs\Scripts\python.exe`。
2. 只处理 Office 文档无需权重。解析 PDF 时，请按 [Docling 官方指南](https://docling-project.github.io/docling/usage/advanced_options/) 提前下载版面和表格模型，保留 `docling-tools models download` 生成的子目录。权重和配置应来自同一版本，旧缓存中的标签名可能不兼容。
3. 在插件页新建连接，填写解释器绝对路径，解析 PDF 时另填模型根目录 `ARTIFACTS_DIR`。允许启动进程，启用后运行“检查本机环境”。确认支持格式中包含 PDF，再选为 PDF 解析提供方。

禁用远程服务、自动下载和 OCR。单份文档最多 200 MB、200 页。文字 PDF 逐页输出，Office 作为一份完整的 Markdown 交付。
