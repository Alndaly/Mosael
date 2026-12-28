import AVFoundation
import CoreGraphics
import Foundation
import ImageIO
import Vision

struct Request: Decodable {
    let mode: String
    let path: String?
    let times: [Double]?
}

enum Failure: Error { case invalidFile, invalidRequest }

func image(_ url: URL) throws -> CGImage {
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: 3072
    ]
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
          let picture = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
    else { throw Failure.invalidFile }
    return picture
}

func ocr(_ image: CGImage) throws -> String {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US"]
    try VNImageRequestHandler(cgImage: image).perform([request])
    return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
}

func pages(_ url: URL) throws -> [String] {
    guard url.pathExtension.lowercased() == "pdf" else { return [try ocr(image(url))] }
    guard let document = CGPDFDocument(url as CFURL), !document.isEncrypted, (1...200).contains(document.numberOfPages)
    else { throw Failure.invalidFile }
    return try (1...document.numberOfPages).map { index in
        try autoreleasepool {
            guard let page = document.page(at: index) else { throw Failure.invalidFile }
            let bounds = page.getBoxRect(.cropBox)
            guard bounds.width > 0, bounds.height > 0 else { throw Failure.invalidFile }
            let scale = min(3.0, 3072 / max(bounds.width, bounds.height))
            let swap = page.rotationAngle % 180 != 0
            let rect = CGRect(x: 0, y: 0, width: (swap ? bounds.height : bounds.width) * scale,
                              height: (swap ? bounds.width : bounds.height) * scale).integral
            guard let ctx = CGContext(data: nil, width: Int(rect.width), height: Int(rect.height), bitsPerComponent: 8,
                                      bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                      bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
            else { throw Failure.invalidFile }
            ctx.setFillColor(gray: 1, alpha: 1)
            ctx.fill(rect)
            ctx.concatenate(page.getDrawingTransform(.cropBox, rect: rect, rotate: 0, preserveAspectRatio: true))
            ctx.drawPDFPage(page)
            guard let frame = ctx.makeImage() else { throw Failure.invalidFile }
            return try ocr(frame)
        }
    }
}

func detect(_ picture: CGImage, faces: Bool) throws -> [[Double]] {
    let handler = VNImageRequestHandler(cgImage: picture)
    let observations: [VNDetectedObjectObservation]
    if faces {
        let request = VNDetectFaceRectanglesRequest()
        try handler.perform([request])
        observations = request.results ?? []
    } else {
        let request = VNGenerateObjectnessBasedSaliencyImageRequest()
        try handler.perform([request])
        observations = request.results?.first?.salientObjects ?? []
    }
    return observations.sorted { $0.confidence > $1.confidence }.prefix(6).map {
        let rect = $0.boundingBox
        return [rect.minX, rect.minY, rect.width, rect.height, Double($0.confidence)]
    }
}

func run(_ request: Request) async throws -> [String: Any] {
    if request.mode == "check" { return ["ready": true] }
    guard let path = request.path else { throw Failure.invalidRequest }
    let url = URL(fileURLWithPath: path)
    if request.mode == "ocr" { return ["pages": try pages(url)] }
    let faces = request.mode == "face"
    if request.mode != "duration" && (request.times ?? []).isEmpty {
        return ["frames": [try detect(image(url), faces: faces)]]
    }
    let asset = AVURLAsset(url: url, options: [
        AVURLAssetReferenceRestrictionsKey: AVAssetReferenceRestrictions.forbidAll.rawValue
    ])
    if request.mode == "duration" { return ["duration": try await asset.load(.duration).seconds] }
    let generator = AVAssetImageGenerator(asset: asset)
    generator.appliesPreferredTrackTransform = true
    generator.maximumSize = CGSize(width: 1920, height: 1920)
    generator.requestedTimeToleranceBefore = .zero
    generator.requestedTimeToleranceAfter = .zero
    var frames: [[[Double]]] = []
    for time in request.times ?? [] {
        let result = try await generator.image(at: CMTime(seconds: time, preferredTimescale: 600))
        frames.append(try detect(result.image, faces: faces))
    }
    return ["frames": frames]
}

do {
    let request = try JSONDecoder().decode(Request.self, from: FileHandle.standardInput.readDataToEndOfFile())
    let response = try await run(request)
    FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: response))
} catch {
    exit(1)
}
