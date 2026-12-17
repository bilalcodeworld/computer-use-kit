import AppKit

/// Set by the overlay; no-ops when the cursor is disabled.
enum Hooks {
    static var glide: (CGPoint, String) -> Void = { _, _ in }
    static var ripple: (CGPoint) -> Void = { _ in }
    static var flourish: (String, String) -> Void = { _, _ in }
}

struct UIState {
    let snap: Snapshot
    let fp: [UInt8]
    let region: CGRect
}

enum Verify {
    static var menubar = false
    static var retryOnNoChange = true

    static func brief(_ e: Elem) -> [String: Any] {
        var d: [String: Any] = ["id": e.id, "role": e.role]
        if !e.label.isEmpty { d["label"] = e.label }
        if !e.value.isEmpty { d["value"] = e.value }
        return d
    }

    static func capture(near p: CGPoint?) -> UIState {
        let full = Capture.bounds
        let region = p.map { CGRect(x: $0.x - 200, y: $0.y - 150, width: 400, height: 300).intersection(full) } ?? full
        // The overlay cursor lives inside this region; hide it while capturing so the
        // fingerprint reflects the app's real state, not our own cursor animation.
        let fp = Permissions.screen ? Overlay.shared.withHiddenOverlay { Capture.fingerprint(region) } : []
        return UIState(snap: AX.snapshot(pid: Targeting.current(), menubar: menubar), fp: fp, region: region)
    }

    static func diff(_ a: UIState, _ b: UIState) -> [String: Any] {
        var d: [String: Any] = [:]
        let sa = a.snap, sb = b.snap
        if sa.pid != sb.pid { d["app"] = sb.app }
        if sa.window != sb.window { d["window"] = sb.window }
        let ia = Dictionary(sa.elems.map { ($0.id, $0) }, uniquingKeysWith: { x, _ in x })
        let ib = Dictionary(sb.elems.map { ($0.id, $0) }, uniquingKeysWith: { x, _ in x })
        if sa.focus != sb.focus, let f = ib[sb.focus] { d["focus"] = brief(f) }
        if sa.textSig != sb.textSig { d["text"] = String(sb.textSig.prefix(160)) }

        func sig(_ e: Elem) -> String { "\(e.role)|\(e.label)|\(e.value)|\(Int(e.frame.minX)),\(Int(e.frame.minY))" }
        var added = sb.elems.filter { ia[$0.id] == nil }
        var removed = sa.elems.filter { ib[$0.id] == nil }
        // Apps that rebuild AX nodes produce identical remove/add pairs; cancel them out.
        var gone = Dictionary(grouping: removed, by: sig).mapValues { $0.count }
        added = added.filter { e in
            if let n = gone[sig(e)], n > 0 { gone[sig(e)] = n - 1; return false }
            return true
        }
        var back = Dictionary(grouping: sb.elems.filter { ia[$0.id] == nil }, by: sig).mapValues { $0.count }
        removed = removed.filter { e in
            if let n = back[sig(e)], n > 0 { back[sig(e)] = n - 1; return false }
            return true
        }
        let changed = sb.elems.filter { e in
            guard let o = ia[e.id] else { return false }
            return o.value != e.value || o.label != e.label
        }
        if d["app"] != nil {
            d["elements"] = sb.elems.count
            return d
        }
        if !added.isEmpty {
            d["added"] = added.prefix(8).map(brief)
            if added.count > 8 { d["added_total"] = added.count }
        }
        if !removed.isEmpty {
            d["removed"] = removed.prefix(5).map { $0.label.isEmpty ? "\($0.id) \($0.role)" : "\($0.id) \($0.label)" }
            if removed.count > 5 { d["removed_total"] = removed.count }
        }
        if !changed.isEmpty { d["changed"] = changed.prefix(8).map(brief) }
        if d.isEmpty, Capture.differs(a.fp, b.fp) { d["pixels"] = "changed" }
        return d
    }

    /// Poll for a change for about a second, then let the UI settle and return the final diff.
    static func settle(_ before: UIState, near p: CGPoint?) -> [String: Any] {
        let delays: [Double] = retryOnNoChange ? [0.15, 0.3, 0.5] : [0.15, 0.35, 0.55, 0.8]
        for delay in delays {
            Thread.sleep(forTimeInterval: delay)
            if !diff(before, capture(near: p)).isEmpty {
                Thread.sleep(forTimeInterval: 0.25)
                var d = diff(before, capture(near: p))
                if d.count == 1, d["pixels"] != nil {  // animation still running; AX usually catches up
                    Thread.sleep(forTimeInterval: 0.5)
                    d = diff(before, capture(near: p))
                }
                return d.isEmpty ? ["pixels": "changed"] : d
            }
        }
        return retryOnNoChange ? [:] : ["pixels": "unchanged"]
    }
}

enum Safety {
    static let words = [
        "delete", "send", "buy", "purchase", "pay", "erase", "remove", "trash", "discard", "uninstall",
        "reset", "sign out", "log out", "place order", "empty", "format", "move to bin",
    ]
    static let combos: Set<String> = ["cmd+delete", "cmd+backspace", "cmd+shift+delete", "cmd+shift+backspace",
                                      "cmd+alt+shift+delete", "cmd+shift+d"]

    static func risky(_ text: String) -> String? {
        let t = text.lowercased()
        for w in words where t.range(of: "\\b\(w)\\b", options: .regularExpression) != nil { return w }
        return nil
    }

    /// Returns a reason when the action needs explicit confirmation.
    static func check(label: String?, key: String?) -> String? {
        if let l = label, let w = risky(l) { return "target '\(l)' looks destructive (\(w))" }
        guard let k = key?.lowercased().replacingOccurrences(of: " ", with: "+") else { return nil }
        let norm = k.replacingOccurrences(of: "command", with: "cmd").replacingOccurrences(of: "option", with: "alt")
            .replacingOccurrences(of: "opt", with: "alt")
        if combos.contains(norm) { return "key '\(k)' is destructive in many apps" }
        if norm == "return" || norm == "enter" || norm == "cmd+return" {
            // Return triggers the window's default button; check what that is.
            if let app = Targeting.current().flatMap({ NSRunningApplication(processIdentifier: $0) })
                ?? NSWorkspace.shared.frontmostApplication {
                let root = AXUIElementCreateApplication(app.processIdentifier)
                if let w = AX.attr(root, "AXFocusedWindow"), CFGetTypeID(w) == AXUIElementGetTypeID(),
                   let b = AX.attr(w as! AXUIElement, "AXDefaultButton"), CFGetTypeID(b) == AXUIElementGetTypeID() {
                    let l = AX.label(b as! AXUIElement, "AXButton")
                    if let word = risky(l) { return "Return would press default button '\(l)' (\(word))" }
                }
            }
        }
        return nil
    }
}
