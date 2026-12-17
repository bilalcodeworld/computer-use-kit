import AppKit
import CoreGraphics
/// Background input: every event is delivered straight to the target app's
/// process with CGEventPostToPid. The real hardware pointer, the user's
/// keyboard focus and the global HID event stream are never touched.
enum Input {
    static let tag: Int64 = 0x6D6163  // marks our own synthetic events
    static let src: CGEventSource? = {
        let s = CGEventSource(stateID: .privateState)
        s?.userData = tag
        s?.localEventsSuppressionInterval = 0
        return s
    }()

    static let keys: [String: CGKeyCode] = [
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12,
        "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
        "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34,
        "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46,
        ".": 47, "`": 50, "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
        "escape": 53, "esc": 53, "forwarddelete": 117, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
        "left": 123, "right": 124, "down": 125, "up": 126, "f1": 122, "f2": 120, "f3": 99, "f4": 118,
        "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
    ]
    static let mods: [String: CGEventFlags] = [
        "cmd": .maskCommand, "command": .maskCommand, "shift": .maskShift, "alt": .maskAlternate,
        "opt": .maskAlternate, "option": .maskAlternate, "ctrl": .maskControl, "control": .maskControl,
        "fn": .maskSecondaryFn,
    ]

    // Private CGEventField raw values used by WindowServer to route mouse events
    // posted directly to another process. Without the window number AppKit can
    // deliver the event to the wrong place or drop it.
    static let windowUnderPointer = CGEventField(rawValue: 91)!
    static let windowThatCanHandle = CGEventField(rawValue: 92)!

    static func windowID(pid: pid_t, at p: CGPoint) -> CGWindowID? {
        guard let infos = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }
        var fallback: CGWindowID?
        for info in infos {
            let owner = (info[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value ?? 0
            guard owner == pid else { continue }
            if let alpha = (info[kCGWindowAlpha as String] as? NSNumber)?.doubleValue, alpha <= 0 { continue }
            guard let id = (info[kCGWindowNumber as String] as? NSNumber)?.uint32Value,
                  let b = info[kCGWindowBounds as String] as? [String: Any],
                  let x = (b["X"] as? NSNumber)?.doubleValue,
                  let y = (b["Y"] as? NSNumber)?.doubleValue,
                  let w = (b["Width"] as? NSNumber)?.doubleValue,
                  let h = (b["Height"] as? NSNumber)?.doubleValue else { continue }
            let rect = CGRect(x: x, y: y, width: w, height: h)
            let layer = (info[kCGWindowLayer as String] as? NSNumber)?.intValue ?? 0
            if rect.contains(p) {
                if layer == 0 { return id }
                if fallback == nil { fallback = id }
            }
            if fallback == nil && layer == 0 { fallback = id }
        }
        return fallback
    }

    static func deliver(_ e: CGEvent?, to pid: pid_t, wid: CGWindowID? = nil, at p: CGPoint? = nil) {
        guard let e else { return }
        e.setIntegerValueField(.eventSourceUserData, value: tag)
        if let wid {
            e.setIntegerValueField(windowUnderPointer, value: Int64(wid))
            e.setIntegerValueField(windowThatCanHandle, value: Int64(wid))
        }
        if let p { e.location = p }
        e.postToPid(pid)
    }

    /// Move only the visible agent cursor; no mouse event touches the system pointer.
    static func move(_ p: CGPoint, to pid: pid_t) {
        guard !KillSwitch.aborted else { return }
        let wid = windowID(pid: pid, at: p)
        deliver(CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: p, mouseButton: .left), to: pid, wid: wid)
        usleep(15_000)
    }

    static func click(_ p: CGPoint, to pid: pid_t, right: Bool = false, count: Int = 1) {
        guard !KillSwitch.aborted else { return }
        let btn: CGMouseButton = right ? .right : .left
        let down: CGEventType = right ? .rightMouseDown : .leftMouseDown
        let up: CGEventType = right ? .rightMouseUp : .leftMouseUp
        let wid = windowID(pid: pid, at: p)
        for i in 1...max(1, count) {
            if KillSwitch.aborted { break }
            for t in [down, up] {
                let e = CGEvent(mouseEventSource: src, mouseType: t, mouseCursorPosition: p, mouseButton: btn)
                e?.setIntegerValueField(.mouseEventClickState, value: Int64(i))
                deliver(e, to: pid, wid: wid)
                usleep(25_000)
            }
        }
    }

    static func drag(_ a: CGPoint, _ b: CGPoint, to pid: pid_t, duration: Double = 0.4) {
        guard !KillSwitch.aborted else { return }
        let wid = windowID(pid: pid, at: a)
        deliver(CGEvent(mouseEventSource: src, mouseType: .leftMouseDown, mouseCursorPosition: a, mouseButton: .left), to: pid, wid: wid)
        usleep(20_000)
        let steps = 24
        for i in 1...steps {
            if KillSwitch.aborted { break }
            let t = CGFloat(i) / CGFloat(steps)
            let p = CGPoint(x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t)
            deliver(CGEvent(mouseEventSource: src, mouseType: .leftMouseDragged, mouseCursorPosition: p, mouseButton: .left), to: pid, wid: wid)
            usleep(useconds_t(duration * 1_000_000 / Double(steps)))
        }
        deliver(CGEvent(mouseEventSource: src, mouseType: .leftMouseUp, mouseCursorPosition: b, mouseButton: .left), to: pid, wid: wid)
    }

    static func scroll(_ p: CGPoint, to pid: pid_t, dx: Int32, dy: Int32) {
        guard !KillSwitch.aborted else { return }
        let wid = windowID(pid: pid, at: p)
        let steps = 5
        for _ in 0..<steps {
            if KillSwitch.aborted { return }
            let e = CGEvent(scrollWheelEvent2Source: src, units: .line, wheelCount: 2,
                            wheel1: dy / Int32(steps), wheel2: dx / Int32(steps), wheel3: 0)
            deliver(e, to: pid, wid: wid, at: p)
            usleep(15_000)
        }
    }

    static func type(_ text: String, to pid: pid_t) {
        for line in text.split(separator: "\n", omittingEmptySubsequences: false).enumerated() {
            if KillSwitch.aborted { return }
            if line.offset > 0 { _ = key("return", to: pid) }
            var chars = Array(String(line.element).utf16)
            while !chars.isEmpty {
                if KillSwitch.aborted { return }
                let chunk = Array(chars.prefix(16))
                chars.removeFirst(chunk.count)
                for down in [true, false] {
                    let e = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: down)
                    e?.flags = []
                    e?.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: chunk)
                    deliver(e, to: pid)
                }
                usleep(12_000)
            }
        }
    }

    /// "cmd+shift+t", "Return", "cmd+,". Returns false when the key name is unknown.
    static func key(_ combo: String, to pid: pid_t) -> Bool {
        guard !KillSwitch.aborted else { return false }
        var flags: CGEventFlags = []
        var code: CGKeyCode?
        var parts = combo.lowercased().split(whereSeparator: { $0 == "+" || $0 == " " }).map(String.init)
        if combo.hasSuffix("+") { parts.append("=") }
        for p in parts {
            if let m = mods[p] { flags.insert(m) } else if let k = keys[p] { code = k } else { return false }
        }
        guard let code else { return false }
        for down in [true, false] {
            let e = CGEvent(keyboardEventSource: src, virtualKey: code, keyDown: down)
            e?.flags = flags
            deliver(e, to: pid)
            usleep(20_000)
        }
        return true
    }
}

/// Global kill switch: Ctrl+Option+Cmd+. or Esc held for 1s. Listen-only, never blocks real input.
enum KillSwitch {
    static let lock = NSLock()
    private static var _aborted = false
    private static var escIsDown = false
    static var aborted: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _aborted }
        set { lock.lock(); _aborted = newValue; lock.unlock() }
    }
    static var onAbort: () -> Void = {}

    static func install() {
        let mask = (1 << CGEventType.keyDown.rawValue) | (1 << CGEventType.keyUp.rawValue)
        let cb: CGEventTapCallBack = { _, type, event, _ in
            if event.getIntegerValueField(.eventSourceUserData) == Input.tag { return Unmanaged.passUnretained(event) }
            let code = event.getIntegerValueField(.keyboardEventKeycode)
            let f = event.flags
            if type == .keyDown {
                if code == 53 { KillSwitch.escPressed() }
                if code == 47, f.contains(.maskCommand), f.contains(.maskAlternate), f.contains(.maskControl) { KillSwitch.trip() }
            } else if code == 53 { KillSwitch.escReleased() }
            return Unmanaged.passUnretained(event)
        }
        guard let tap = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap, options: .listenOnly,
                                          eventsOfInterest: CGEventMask(mask), callback: cb, userInfo: nil) else { return }
        CFRunLoopAddSource(CFRunLoopGetMain(), CFMachPortCreateRunLoopSource(nil, tap, 0), .commonModes)
        CGEvent.tapEnable(tap: tap, enable: true)
    }

    static func trip() {
        if aborted { return }
        aborted = true
        DispatchQueue.main.async { onAbort() }
    }

    private static func escPressed() {
        lock.lock()
        let shouldSchedule = !escIsDown
        escIsDown = true
        lock.unlock()
        guard shouldSchedule else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
            lock.lock(); let stillDown = escIsDown; lock.unlock()
            if stillDown { trip() }
        }
    }

    private static func escReleased() {
        lock.lock(); escIsDown = false; lock.unlock()
    }
}
