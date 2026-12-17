import AppKit

struct Fail: Error { let msg: String }

enum Coord {
    /// One normalized screenshot canvas spanning all active displays.
    static var scale: CGFloat { min(1.0, 1280.0 / Capture.bounds.width) }
    static func toImage(_ p: CGPoint) -> CGPoint {
        // AX and CGEvent positions both use Quartz's top-left virtual-desktop coordinates.
        CGPoint(x: (p.x - Capture.bounds.minX) * scale, y: (p.y - Capture.bounds.minY) * scale)
    }
    static func toPoints(_ x: Double, _ y: Double) -> CGPoint {
        CGPoint(x: CGFloat(x) / scale + Capture.bounds.minX, y: CGFloat(y) / scale + Capture.bounds.minY)
    }
    static func jsonFrame(_ f: CGRect) -> [Int] {
        let p = toImage(f.origin)
        return [Int(p.x), Int(p.y), Int(f.width * scale), Int(f.height * scale)]
    }

    /// Convert Quartz top-left virtual-desktop points to AppKit's bottom-left global points.
    static func quartzToAppKit(_ p: CGPoint) -> CGPoint {
        guard let id = Capture.displays.first(where: { CGDisplayBounds($0).contains(p) }),
              let screen = NSScreen.screens.first(where: {
                  ($0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value == id
              }) else { return p }
        let q = CGDisplayBounds(id)
        return CGPoint(x: screen.frame.minX + (p.x - q.minX),
                       y: screen.frame.maxY - (p.y - q.minY))
    }

    static func appKitToQuartz(_ p: CGPoint) -> CGPoint {
        guard let screen = NSScreen.screens.first(where: { $0.frame.contains(p) }),
              let idNumber = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber else { return p }
        let q = CGDisplayBounds(CGDirectDisplayID(idNumber.uint32Value))
        return CGPoint(x: q.minX + (p.x - screen.frame.minX),
                       y: q.minY + (screen.frame.maxY - p.y))
    }
}

enum Actions {
    typealias Args = [String: Any]
    static func num(_ a: Args, _ k: String) -> Double? { (a[k] as? NSNumber)?.doubleValue ?? (a[k] as? String).flatMap(Double.init) }
    static func flag(_ a: Args, _ k: String) -> Bool { (a[k] as? Bool) ?? ((a[k] as? String) == "true") }

    static func run(_ name: String, _ a: Args) -> (Args, String?) {
        do {
            if name == "status" { return (status(), nil) }
            if name == "resume" { KillSwitch.aborted = false; return (["ok": true], nil) }
            if KillSwitch.aborted {
                throw Fail(msg: "Stopped by the user's kill switch. Do nothing further until the user says to continue, then call resume.")
            }
            if !Permissions.accessibility { throw Fail(msg: Permissions.missing() ?? "Accessibility permission missing") }
            switch name {
            case "observe": return try observe(a)
            case "open_app": return try openApp(a)
            case "focus_window": return try focusWindow(a)
            case "wait": return try wait(a)
            case "click", "double_click", "right_click", "move", "type", "key", "scroll", "drag":
                return (try act(name, a), nil)
            default: throw Fail(msg: "unknown command '\(name)'")
            }
        } catch let f as Fail {
            return (["ok": false, "error": f.msg], nil)
        } catch {
            return (["ok": false, "error": "\(error)"], nil)
        }
    }

    static func status() -> Args {
        let pointer = Coord.toImage(CGEvent(source: nil)?.location ?? .zero)
        var d: Args = ["accessibility": Permissions.accessibility, "screen_recording": Permissions.screen,
                       "aborted": KillSwitch.aborted, "image_scale": Double(Coord.scale),
                       "pointer": [Int(pointer.x), Int(pointer.y)],
                       "input": "process-targeted (virtual agent input; real pointer/keyboard untouched)",
                       "displays": Capture.displays.map { id in
                           let f = CGDisplayBounds(id)
                           return ["id": Int(id), "frame": [Int(f.minX - Capture.bounds.minX), Int(f.minY - Capture.bounds.minY), Int(f.width), Int(f.height)]] as [String: Any]
                       },
                       "frontmost": NSWorkspace.shared.frontmostApplication?.localizedName ?? ""]
        if let target = Targeting.current() {
            d["target_pid"] = Int(target)
            d["target_app"] = NSRunningApplication(processIdentifier: target)?.localizedName ?? ""
        }
        if let m = Permissions.missing() { d["message"] = m }
        return d
    }

    // MARK: perceive

    static func observe(_ a: Args) throws -> (Args, String?) {
        Verify.menubar = flag(a, "menubar")
        var pid = Targeting.current()
        if let app = a["app"] as? String, !app.isEmpty {
            pid = try Targeting.resolveOrLaunch(app, activate: false)
            Targeting.select(pid)
        }
        var snap = AX.snapshot(pid: pid, menubar: Verify.menubar, max: Int(num(a, "max") ?? 150))
        if pid != nil && snap.elems.isEmpty {
            // A background-launched app may still be creating its window; give it a short settle.
            for _ in 0..<10 {
                usleep(150_000)
                let next = AX.snapshot(pid: pid, menubar: Verify.menubar, max: Int(num(a, "max") ?? 150))
                if !next.elems.isEmpty { snap = next; break }
            }
        }
        if pid == nil, snap.pid != 0 { Targeting.select(snap.pid) }
        var d: Args = ["ok": true, "app": snap.app, "window": snap.window, "elements": snap.elems.map { $0.json }]
        if snap.focus != 0 { d["focus"] = snap.focus }
        let mode = (a["screenshot"] as? Bool).map { $0 ? "yes" : "no" } ?? (a["screenshot"] as? String ?? "auto")
        var img: String?
        if mode == "yes" || mode == "true" || (mode == "auto" && snap.elems.count < 5) {
            if !Permissions.screen {
                d["screenshot_error"] = Permissions.missing() ?? ""
            } else if let cg = Capture.image(maxWidth: 1280) {
                img = Capture.jpeg(cg)
                d["screenshot"] = "\(cg.width)x\(cg.height), mosaic of active displays; element frames and x,y use screenshot pixels. Local OCR is included."
                let text = Capture.recognizeText(cg, limit: min(120, Int(num(a, "ocr_max") ?? 80)))
                d["visible_text"] = text
                if text.isEmpty { d["screenshot_note"] = "Image captured; local OCR found no readable text. Use AX elements; visual-only controls require a vision-capable model." }
            } else {
                d["screenshot_error"] = "Capture failed; no image returned. Check Screen Recording permission and retry observe once."
            }
            if snap.elems.count < 5 { d["note"] = "AX tree is sparse; use x,y from the screenshot." }
        }
        return (d, img)
    }

    static func findApp(_ name: String) -> URL? {
        if name.contains("."), let u = NSWorkspace.shared.urlForApplication(withBundleIdentifier: name) { return u }
        if ["safari", "notes", "finder", "system settings"].contains(name.lowercased().replacingOccurrences(of: ".app", with: "")),
           let u = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.\(name.lowercased().replacingOccurrences(of: " ", with: ""))") { return u }
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let dirs = ["/Applications", "/System/Applications", "/System/Applications/Utilities", "\(home)/Applications",
                    "/Applications/Utilities", "/System/Library/CoreServices", "/System/Library/CoreServices/Applications"]
        let want = name.lowercased().replacingOccurrences(of: ".app", with: "")
        var partial: URL?
        for d in dirs {
            for f in (try? FileManager.default.contentsOfDirectory(atPath: d)) ?? [] where f.hasSuffix(".app") {
                let base = f.dropLast(4).lowercased()
                if base == want { return URL(fileURLWithPath: "\(d)/\(f)") }
                if partial == nil, base.contains(want) { partial = URL(fileURLWithPath: "\(d)/\(f)") }
            }
        }
        return partial
    }

    static func activate(_ name: String) throws {
        let want = name.lowercased()
        if let front = NSWorkspace.shared.frontmostApplication,
           front.localizedName?.lowercased() == want || front.bundleIdentifier?.lowercased() == want { return }
        let running = NSWorkspace.shared.runningApplications.first {
            $0.activationPolicy == .regular && ($0.localizedName?.lowercased() == want || $0.bundleIdentifier?.lowercased() == want)
        }
        guard let url = running?.bundleURL ?? findApp(name) else { throw Fail(msg: "app '\(name)' not found") }
        let cfg = NSWorkspace.OpenConfiguration()
        cfg.activates = true
        let sem = DispatchSemaphore(value: 0)
        var pid: pid_t = 0
        NSWorkspace.shared.openApplication(at: url, configuration: cfg) { app, _ in
            pid = app?.processIdentifier ?? 0
            sem.signal()
        }
        _ = sem.wait(timeout: .now() + 10)
        if pid == 0 { throw Fail(msg: "could not launch '\(name)'") }
        for _ in 0..<40 {
            if NSWorkspace.shared.frontmostApplication?.processIdentifier == pid {
                let root = AXUIElementCreateApplication(pid)
                if !((AX.attr(root, "AXWindows") as? [AXUIElement]) ?? []).isEmpty { break }
            }
            Thread.sleep(forTimeInterval: 0.15)
        }
        Thread.sleep(forTimeInterval: 0.3)
    }

    static func openApp(_ a: Args) throws -> (Args, String?) {
        guard let name = (a["name"] ?? a["app"]) as? String else { throw Fail(msg: "name required") }
        // Background by default: launch without stealing the user's focus.
        // Pass activate=true only when the caller explicitly wants it frontmost.
        let activate = flag(a, "activate")
        let pid = try Targeting.resolveOrLaunch(name, activate: activate)
        Targeting.select(pid)
        var b = a
        b["app"] = nil
        b["activate"] = nil
        return try observe(b)
    }

    static func focusWindow(_ a: Args) throws -> (Args, String?) {
        if let app = a["app"] as? String, !app.isEmpty {
            let pid = try Targeting.resolveOrLaunch(app, activate: false)
            Targeting.select(pid)
        }
        guard let pid = Targeting.current() ?? Targeting.frontmostPID() else { throw Fail(msg: "no target app") }
        let front = NSRunningApplication(processIdentifier: pid)
        guard let front else { throw Fail(msg: "target app is not running") }
        let wins = AX.attr(AXUIElementCreateApplication(front.processIdentifier), "AXWindows") as? [AXUIElement] ?? []
        let titles = wins.map { AX.str($0, "AXTitle") }
        var target: AXUIElement?
        if let t = a["title"] as? String {
            target = wins.first { AX.str($0, "AXTitle").localizedCaseInsensitiveContains(t) }
        } else if let i = num(a, "index").map(Int.init), wins.indices.contains(i) {
            target = wins[i]
        } else {
            return (["ok": true, "app": front.localizedName ?? "", "windows": titles], nil)
        }
        guard let w = target else { throw Fail(msg: "window not found; windows: \(titles)") }
        AXUIElementPerformAction(w, "AXRaise" as CFString)
        AXUIElementSetAttributeValue(w, "AXMain" as CFString, kCFBooleanTrue)
        Thread.sleep(forTimeInterval: 0.3)
        return try observe([:])
    }

    static func wait(_ a: Args) throws -> (Args, String?) {
        let timeout = min(num(a, "seconds") ?? num(a, "timeout") ?? 1, 30)
        guard let text = (a["text"] as? String)?.lowercased(), !text.isEmpty else {
            Thread.sleep(forTimeInterval: timeout)
            return (["ok": true, "waited": timeout], nil)
        }
        let end = Date().addingTimeInterval(timeout)
        repeat {
            let s = AX.snapshot(pid: Targeting.current(), menubar: Verify.menubar)
            if let e = s.elems.first(where: { $0.label.lowercased().contains(text) || $0.value.lowercased().contains(text) }) {
                return (["ok": true, "found": Verify.brief(e), "window": s.window], nil)
            }
            if s.window.lowercased().contains(text) { return (["ok": true, "window": s.window], nil) }
            Thread.sleep(forTimeInterval: 0.3)
        } while Date() < end && !KillSwitch.aborted
        return (["ok": false, "error": "'\(text)' did not appear within \(timeout)s"], nil)
    }
}
