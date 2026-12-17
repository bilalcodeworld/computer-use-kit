import AppKit
import CoreGraphics

/// Cursor artwork for the agent overlay.
///
/// Out of the box the overlay draws its own cyan-to-blue rounded arrow in code
/// (see `Overlay.swift`), so the binary ships with no third-party artwork.
/// To use a custom PNG instead, drop it next to the binary as `cursor.png` or
/// point the `MACCONTROL_CURSOR_ART` environment variable at any PNG path.
/// The tip of custom artwork is detected automatically as the topmost opaque
/// pixel (leftmost on ties), so the arrow lands exactly on the target.
enum CursorArt {
    private static let loaded: (image: CGImage, rep: NSBitmapImageRep)? = {
        let env = ProcessInfo.processInfo.environment["MACCONTROL_CURSOR_ART"]
        // cursor.png sitting in the same directory as the executable (not inside it).
        let beside = Bundle.main.executableURL?.deletingLastPathComponent().appendingPathComponent("cursor.png").path
        for path in [env, beside].compactMap({ $0 }) where FileManager.default.fileExists(atPath: path) {
            guard let data = try? Data(contentsOf: URL(fileURLWithPath: path)),
                  let rep = NSBitmapImageRep(data: data),
                  let cg = rep.cgImage else { continue }
            return (cg, rep)
        }
        return nil
    }()

    /// External artwork when provided; `nil` means "draw the built-in arrow".
    static let image: CGImage? = loaded?.image

    /// Tip of `image` as a fraction of its size (top-left origin).
    static let tip: CGPoint = {
        guard let (_, rep) = loaded else { return CGPoint(x: 2 / 28, y: 2 / 28) }
        let w = rep.pixelsWide, h = rep.pixelsHigh
        // The tip is the topmost opaque pixel — the point of the arrowhead. A
        // min-x+y search lands on the upper-left *edge* for rounded arrows (the
        // edge slopes left faster than it drops, so x+y keeps decreasing down
        // it), which offsets the drawn cursor from the click point. Ties on the
        // topmost row go to the leftmost pixel.
        var bx = 0, by = 0
        var found = false
        for y in 0..<h {
            for x in 0..<w {
                guard let a = rep.colorAt(x: x, y: y)?.alphaComponent, a > 0.4 else { continue }
                if !found || y < by || (y == by && x < bx) {
                    bx = x; by = y; found = true
                }
            }
        }
        return CGPoint(x: (CGFloat(bx) + 0.5) / CGFloat(w), y: (CGFloat(by) + 0.5) / CGFloat(h))
    }()

    /// Soft cyan-to-blue radial halo drawn behind the arrow (the Codex-style aura).
    static let aura: CGImage? = {
        let size = 256
        let cs = CGColorSpaceCreateDeviceRGB()
        guard let ctx = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8,
                                  bytesPerRow: 0, space: cs,
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        let colors = [
            NSColor(calibratedRed: 0.0, green: 0.85, blue: 1.0, alpha: 0.55).cgColor,
            NSColor(calibratedRed: 0.10, green: 0.50, blue: 1.0, alpha: 0.22).cgColor,
            NSColor(calibratedRed: 0.20, green: 0.30, blue: 1.0, alpha: 0.0).cgColor,
        ] as CFArray
        guard let grad = CGGradient(colorsSpace: cs, colors: colors, locations: [0, 0.55, 1]) else { return nil }
        let center = CGPoint(x: size / 2, y: size / 2)
        ctx.drawRadialGradient(grad, startCenter: center, startRadius: 0,
                               endCenter: center, endRadius: CGFloat(size) / 2, options: [])
        return ctx.makeImage()
    }()
}
