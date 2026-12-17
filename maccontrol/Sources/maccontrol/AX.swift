import AppKit
import ApplicationServices

struct Elem {
    let id: Int
    let pid: pid_t
    let role: String
    let label: String
    let value: String
    let frame: CGRect  // Quartz virtual-desktop points, top-left origin
    let ax: AXUIElement
    let identity: String
    var center: CGPoint { CGPoint(x: frame.midX, y: frame.midY) }
    var json: [String: Any] {
        var d: [String: Any] = [
            "id": id, "role": role,
            "frame": Coord.jsonFrame(frame),
        ]
        if !label.isEmpty { d["label"] = label }
        if !value.isEmpty { d["value"] = value }
        return d
    }
}

struct Snapshot {
    var app = ""
    var pid: pid_t = 0
    var window = ""
    var focus = 0
    var coordinateOffset = CGPoint.zero
    var elems: [Elem] = []
    /// Concatenated AXStaticText values of the focused window. Small text changes
    /// (calculator digits, status labels) are invisible to the coarse pixel
    /// fingerprint, so verification compares this signature too.
    var textSig = ""
}

enum AX {
    static var store: [Int: Elem] = [:]
    static var generations: [Int: Int] = [:]
    static var generation = 0
    static var nextId = 1

    static let interactive: Set<String> = [
        "AXButton", "AXTextField", "AXTextArea", "AXCheckBox", "AXRadioButton", "AXPopUpButton",
        "AXMenuButton", "AXLink", "AXSlider", "AXComboBox", "AXSearchField", "AXMenuItem",
        "AXMenuBarItem", "AXRow", "AXSwitch", "AXDisclosureTriangle", "AXIncrementor",
        "AXTab", "AXColorWell", "AXSecureTextField",
    ]
    static let textRoles: Set<String> = ["TextField", "TextArea", "SearchField", "ComboBox", "SecureTextField"]

    static func attr(_ e: AXUIElement, _ name: String) -> AnyObject? {
        var v: AnyObject?
        return AXUIElementCopyAttributeValue(e, name as CFString, &v) == .success ? v : nil
    }

    static func str(_ e: AXUIElement, _ name: String) -> String {
        guard let v = attr(e, name) else { return "" }
        if let s = v as? String { return s }
        if let n = v as? NSNumber { return n.stringValue }
        return ""
    }

    static func frame(_ e: AXUIElement) -> CGRect? {
        guard let p = attr(e, "AXPosition"), let s = attr(e, "AXSize"),
              CFGetTypeID(p) == AXValueGetTypeID(), CFGetTypeID(s) == AXValueGetTypeID() else { return nil }
        var pt = CGPoint.zero
        var sz = CGSize.zero
        AXValueGetValue(p as! AXValue, .cgPoint, &pt)
        AXValueGetValue(s as! AXValue, .cgSize, &sz)
        return CGRect(origin: pt, size: sz)
    }

    static func children(_ e: AXUIElement, _ role: String) -> [AXUIElement] {
        if role == "AXTable" || role == "AXOutline", let r = attr(e, "AXVisibleRows") as? [AXUIElement] { return r }
        return attr(e, "AXChildren") as? [AXUIElement] ?? []
    }

    static func label(_ e: AXUIElement, _ role: String) -> String {
        for a in ["AXTitle", "AXDescription", "AXPlaceholderValue", "AXHelp"] {
            let s = str(e, a)
            if !s.isEmpty { return String(s.prefix(60)) }
        }
        if let t = attr(e, "AXTitleUIElement"), CFGetTypeID(t) == AXUIElementGetTypeID() {
            let s = str(t as! AXUIElement, "AXValue")
            if !s.isEmpty { return String(s.prefix(60)) }
        }
        let sub = str(e, "AXSubrole")
        if sub.hasSuffix("Button"), sub != "AXButton" { return String(sub.dropFirst(2)) }
        if role == "AXRow" || role == "AXCell" || role == "AXLink" || role == "AXButton" { return firstText(e, 3) }
        return ""
    }

    static func firstText(_ e: AXUIElement, _ depth: Int) -> String {
        if depth == 0 { return "" }
        for c in (attr(e, "AXChildren") as? [AXUIElement] ?? []).prefix(6) {
            let r = str(c, "AXRole")
            if r == "AXStaticText" || r == "AXTextField" {
                let s = str(c, "AXValue")
                if !s.isEmpty { return String(s.prefix(60)) }
            }
            let s = firstText(c, depth - 1)
            if !s.isEmpty { return s }
        }
        return ""
    }

    static func snapshot(pid: pid_t? = nil, menubar: Bool = false, max: Int = 150) -> Snapshot {
        guard let app = pid.flatMap({ NSRunningApplication(processIdentifier: $0) })
            ?? NSWorkspace.shared.frontmostApplication else { return Snapshot() }
        let root = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(root, 1.0)
        AXUIElementSetAttributeValue(root, "AXManualAccessibility" as CFString, kCFBooleanTrue)  // Electron
        var snap = Snapshot(app: app.localizedName ?? "", pid: app.processIdentifier)
        generation += 1
        var prev: [String: Elem] = [:]
        for e in store.values { prev[e.identity] = e }
        var out: [Elem] = []
        var sig: [String] = []
        var clip = CGRect.infinite

        func add(_ e: AXUIElement, _ role: String, _ f: CGRect, path: String) {
            let lab = label(e, role)
            if lab.isEmpty && role == "AXRow" { return }
            if role == "AXButton", lab.isEmpty, f.width <= 12, f.height <= 12 { return }
            if role == "AXButton", lab.isEmpty, f.width <= 20, f.height <= 20 { return }
            let desc = attr(e, "AXIdentifier") as? String ?? ""
            let identity = "\(app.processIdentifier)|\(path)|\(role)|\(desc)|\(lab)"
            let old = prev[identity]
            let id: Int
            if let old { id = old.id }
            else { id = nextId; nextId += 1 }
            let val = role == "AXSecureTextField" ? "" : String(str(e, "AXValue").prefix(80))
            out.append(Elem(id: id, pid: app.processIdentifier, role: String(role.dropFirst(2)), label: lab, value: val, frame: f, ax: e, identity: identity))
        }
        func walk(_ e: AXUIElement, _ depth: Int, _ path: String) {
            if out.count >= max || depth > 40 { return }
            let role = str(e, "AXRole")
            if interactive.contains(role), let f = frame(e), f.width > 1, f.height > 1, f.intersects(clip) {
                add(e, role, f, path: path)
            }
            if role == "AXStaticText", sig.count < 60 {
                let v = str(e, "AXValue")
                if !v.isEmpty { sig.append(String(v.prefix(80))) }
            }
            for (i, c) in children(e, role).enumerated() { walk(c, depth + 1, "\(path).\(i)") }
        }

        if let bar = attr(root, "AXMenuBar"), CFGetTypeID(bar) == AXUIElementGetTypeID() {
            for item in attr(bar as! AXUIElement, "AXChildren") as? [AXUIElement] ?? [] {
                let open = (attr(item, "AXSelected") as? Bool) == true
                if menubar, !open, let f = frame(item) { add(item, "AXMenuBarItem", f, path: "menu.\(str(item, "AXTitle"))") }
                if open { walk(item, 0, "menu.\(str(item, "AXTitle"))") }
            }
        }
        var win = attr(root, "AXFocusedWindow")
        if win == nil, let focused = attr(root, "AXFocusedUIElement"), CFGetTypeID(focused) == AXUIElementGetTypeID() {
            var node = focused as! AXUIElement
            for _ in 0..<20 {
                let role = str(node, "AXRole")
                if role == "AXWindow" { win = node; break }
                guard let parent = attr(node, "AXParent"), CFGetTypeID(parent) == AXUIElementGetTypeID() else { break }
                node = parent as! AXUIElement
            }
        }
        if win == nil { win = (attr(root, "AXWindows") as? [AXUIElement])?.first }
        if win == nil { win = (attr(root, "AXWindows") as? [AXUIElement])?.first { (attr($0, "AXMain") as? Bool) == true } }
        if win == nil { win = (attr(root, "AXWindows") as? [AXUIElement])?.first { (attr($0, "AXMinimized") as? Bool) != true } }
        if let w = win, CFGetTypeID(w) == AXUIElementGetTypeID() {
            let w = w as! AXUIElement
            snap.window = str(w, "AXTitle")
            clip = frame(w) ?? .infinite
            if let point = frame(w)?.origin { snap.coordinateOffset = CGPoint(x: -point.x, y: -point.y) }
            walk(w, 0, "window")
        }
        if let f = attr(root, "AXFocusedUIElement") {
            snap.focus = out.first { CFEqual($0.ax, f) }?.id ?? 0
        }
        generations = Dictionary(uniqueKeysWithValues: out.map { ($0.id, generation) })
        store = Dictionary(out.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        snap.elems = out
        snap.textSig = sig.joined(separator: "\u{1}")
        return snap
    }
}
