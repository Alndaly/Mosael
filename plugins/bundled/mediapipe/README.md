# MediaPipe local subject detection

Find objects in images and sampled video frames. Returns labels, confidence, normalized boxes and a focus point for the timeline.

1. In a trusted Python 3.11 environment install MediaPipe. Tested with `uv venv --python 3.11 .detect` and `uv pip install --python .detect/bin/python mediapipe==0.10.35`. On Windows use `.detect\Scripts\python.exe`. This release includes OpenCV as a dependency.
2. Download a compatible [Object Detector model](https://developers.google.com/edge/mediapipe/solutions/vision/object_detector). Tested with EfficientDet-Lite0 float32. Use a local `.tflite` file with labels.
3. In Plugins create a connection, enter absolute paths to the interpreter and model, grant process launch, enable and run **Check local environment**. Choose this provider for subject detection.

The detector accepts at most 12 samples, with up to six boxes per sample above the 0.35 threshold. Video sampling uses average FPS and can be approximate for variable frame rates. Detection classes depend on the chosen model. It cannot track identities. No models are fetched at runtime.
