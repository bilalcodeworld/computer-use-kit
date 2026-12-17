import AppKit
import Vision
import CoreVideo

enum Capture {
    static var displays: [CGDirectDisplayID] { CGGetActiveDisplayList(32, nil, nil) == .success ? activeDisplays() : [CGMainDisplayID()] }
    private static func activeDisplays() -> [CGDirectDisplayID] {
        var count: UInt32 = 0
        CGGetActiveDisplayList(32, nil, &count)
        var ids = [CGDirectDisplayID](repeating: 0, count: Int(count))
        CGGetActiveDisplayList(count, &ids, &count)
        return Array(ids.prefix(Int(count)))
    }
    static var bounds: CGRect {
        displays.map(CGDisplayBounds).reduce(CGRect.null) { $0.union($1) }
    }
    static var screenSize: CGSize { bounds.size }
    static func display(at p: CGPoint) -> CGDirectDisplayID {
        displays.first { CGDisplayBounds($0).contains(p) } ?? CGMainDisplayID()
    }

    /// Capture every display and stitch a scaled screenshot mosaic. Region is in macOS screen coordinates.
    static func image(crop: CGRect? = nil, maxWidth: Int) -> CGImage? {
        let r = (crop ?? bounds).intersection(bounds)
        guard !r.isNull, !r.isEmpty else { return nil }
        // Capture each physical display explicitly. Plain screencapture -x only captured one
        // display on this macOS version, despite the virtual-desktop bounds spanning both.
        let scale = min(1, CGFloat(maxWidth) / r.width)
        let width = max(1, Int(r.width * scale)), height = max(1, Int(r.height * scale))
        guard let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                                  bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        for (index, id) in displays.enumerated() {
            let cgFrame = CGDisplayBounds(id)
            let visible = cgFrame.intersection(r)
            guard !visible.isEmpty else { continue }
            let url = FileManager.default.temporaryDirectory.appendingPathComponent("maccontrol-\(UUID().uuidString).png")
            defer { try? FileManager.default.removeItem(at: url) }
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
            process.arguments = ["-x", "-D", "\(index + 1)", url.path]
            do { try process.run() } catch { continue }
            process.waitUntilExit()
            guard process.terminationStatus == 0,
                  let source = NSImage(contentsOf: url)?.cgImage(forProposedRect: nil, context: nil, hints: nil) else { continue }
            let sx = CGFloat(source.width) / cgFrame.width
            let sy = CGFloat(source.height) / cgFrame.height
            let sourceX = (visible.minX - cgFrame.minX) * sx
            let sourceY = (visible.minY - cgFrame.minY) * sy
            let crop = CGRect(x: sourceX, y: sourceY, width: visible.width * sx, height: visible.height * sy)
            guard let tile = source.cropping(to: crop.integral) else { continue }
            // CGBitmapContext is bottom-up, while Quartz display bounds and our
            // screenshot-pixel coordinates are top-left. Convert the destination
            // tile's top edge into the bitmap context's bottom-up space so tiles
            // on vertically offset displays (e.g. a secondary screen positioned
            // below or beside the main one) land at the same coordinates AX frames use.
            let tileW = visible.width * scale
            let tileH = visible.height * scale
            let dstTop = (visible.minY - r.minY) * scale
            let dst = CGRect(x: (visible.minX - r.minX) * scale,
                             y: CGFloat(height) - dstTop - tileH,
                             width: tileW, height: tileH)
            ctx.draw(tile, in: dst)
        }
        return ctx.makeImage()
    }

    static func jpeg(_ img: CGImage, quality: Double = 0.7) -> String {
        let rep = NSBitmapImageRep(cgImage: img)
        return (rep.representation(using: .jpeg, properties: [.compressionFactor: quality]) ?? Data()).base64EncodedString()
    }

    /// On-device OCR makes screenshots actionable even for text-only models; boxes use screenshot pixels.
    static func recognizeText(_ image: CGImage, limit: Int = 120) -> [[String: Any]] {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false
        request.automaticallyDetectsLanguage = true
        guard (try? VNImageRequestHandler(cgImage: image).perform([request])) != nil,
              let observations = request.results else { return [] }
        let w = CGFloat(image.width), h = CGFloat(image.height)
        return observations.prefix(limit).compactMap { item in
            guard let candidate = item.topCandidates(1).first else { return nil }
            let box = item.boundingBox
            return ["text": candidate.string,
                    "confidence": round(candidate.confidence * 100) / 100,
                    "frame": [Int(box.minX * w), Int((1 - box.maxY) * h), Int(box.width * w), Int(box.height * h)]]
        }
    }

    static func fingerprint(_ rect: CGRect) -> [UInt8] {
        guard let img = image(crop: rect, maxWidth: 48) else { return [] }
        let w = 24, h = 24
        var buf = [UInt8](repeating: 0, count: w * h)
        guard let ctx = CGContext(data: &buf, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w,
                                  space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue)
        else { return [] }
        ctx.draw(img, in: CGRect(x: 0, y: 0, width: w, height: h))
        return buf
    }

    static func differs(_ a: [UInt8], _ b: [UInt8]) -> Bool {
        guard !a.isEmpty, a.count == b.count else { return false }
        return zip(a, b).filter { abs(Int($0) - Int($1)) > 12 }.count > a.count / 100
    }
}

private final class ImageBox: @unchecked Sendable {
    private let lock = NSLock()
    private var _image: CGImage?
    private var _error: String?
    var image: CGImage? { get { lock.lock(); defer { lock.unlock() }; return _image } set { lock.lock(); _image = newValue; lock.unlock() } }
    var error: String? { get { lock.lock(); defer { lock.unlock() }; return _error } set { lock.lock(); _error = newValue; lock.unlock() } }
}

enum Permissions {
    static var accessibility: Bool { AXIsProcessTrusted() }
    static var screen: Bool { CGPreflightScreenCaptureAccess() }
    static func request() {
        _ = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary)
        if !screen { CGRequestScreenCaptureAccess() }
    }
    static func missing() -> String? {
        var m: [String] = []
        if !accessibility { m.append("Accessibility") }
        if !screen { m.append("Screen Recording") }
        guard !m.isEmpty else { return nil }
        return "Missing permission: \(m.joined(separator: " + ")). Open System Settings > Privacy & Security > \(m.joined(separator: " and ")) and enable the app launching maccontrol, then restart it. Run `maccontrol setup` to trigger prompts."
    }
}
