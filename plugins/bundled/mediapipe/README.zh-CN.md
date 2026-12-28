# MediaPipe 本地主体定位

识别图片与视频取样帧中的物体，返回类别、置信度、归一化检测框和时间线焦点。

1. 建议使用可信的独立 Python 3.11 环境。实测命令为 `uv venv --python 3.11 .detect` 和 `uv pip install --python .detect/bin/python mediapipe==0.10.35`。Windows 解释器路径用 `.detect\Scripts\python.exe`。该版本已依赖 OpenCV。
2. 从 [官方模型库](https://developers.google.com/edge/mediapipe/solutions/vision/object_detector) 下载带标签、兼容目标检测的本地 `.tflite` 模型。实测使用 EfficientDet-Lite0 float32。
3. 在插件页新建连接，填写解释器与模型文件的绝对路径，允许启动进程，启用后运行“检查本机环境”。通过后即可选为主体定位提供方。

单次最多取 12 帧，每帧最多返回 6 个置信度达到 0.35 的检测框。按平均帧率取样，变帧率视频定位时间会有误差。识别类别取决于模型，不做跨帧身份跟踪。运行时不下载模型。
