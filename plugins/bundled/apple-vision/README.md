# Apple Vision offline recognition

Use macOS Vision for OCR on scanned PDF pages and images, or locate faces and salient objects in images and videos.

1. Use macOS 13 or later and a matching Xcode Command Line Tools installation. Verify `xcode-select -p` and `swift --version` locally.
2. In Plugins create a connection, grant process launch, enable and run **Check local environment**. The plugin invokes the installed Swift toolchain with the bundled source. No API key or separate model download is needed.
3. Select this connection for document parsing or subject detection. Automatic detection uses object saliency. Select the face method for face rectangles.

OCR prioritizes Simplified Chinese, Traditional Chinese and English. Unencrypted PDFs up to 200 MB and 200 pages are supported. Video uses AVFoundation codecs and up to 12 samples. The first invocation can take longer while Swift caches its modules.
