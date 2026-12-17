import AppKit

extension Actions {
    static func elem(_ a: Args, _ k: String = "id") throws -> Elem? {
        guard let n = num(a, k) else { return nil }
        guard let e = AX.store[Int(n)], AX.generations[Int(n)] == AX.generation else {
            throw Fail(msg: "element \(Int(n)) is stale; call observe immediately before acting")
        }
        // Refresh the frame: the element may have moved since it was observed.
        guard let f = AX.frame(e.ax) else { throw Fail(msg: "element \(Int(n)) is gone; call observe for fresh ids") }
        return Elem(id: e.id, pid: e.pid, role: e.role, label: e.label, value: e.value, frame: f, ax: e.ax, identity: e.identity)
    }

    static func point(_ a: Args, _ kx: String = "x", _ ky: String = "y") -> CGPoint? {
        guard let x = num(a, kx), let y = num(a, ky) else { return nil }
        return Coord.toPoints(x, y)
    }

    static func hit(_ p: CGPoint) -> AXUIElement? {
        var e: AXUIElement?
        AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(p.x), Float(p.y), &e)
        return e
    }

    static func supports(_ e: AXUIElement, _ action: String) -> Bool {
        var names: CFArray?
        AXUIElementCopyActionNames(e, &names)
        return (names as? [String] ?? []).contains(action)
    }

    static func perform(_ e: AXUIElement, _ action: String) -> Bool {
        supports(e, action) && AXUIElementPerformAction(e, action as CFString) == .success
    }

    typealias Strategy = (name: String, run: () -> Bool)

    static func act(_ name: String, _ a: Args) throws -> Args {
        let el = try elem(a)
        let pt = el?.center ?? point(a)
        let confirmed = flag(a, "confirm")
        var strategies: [Strategy] = []
        var risk: String?
        var caption = name.replacingOccurrences(of: "_", with: " ")
        if let l = el?.label, !l.isEmpty { caption += " \(l.prefix(24))" }

        // The agent has its own target app. Prefer the observed element's app,
        // then the app already selected for this session; only fall back to
        // whatever is under the point / frontmost if nothing has been selected.
        func resolvedPID(_ p: CGPoint?) -> pid_t? {
            if let el { return el.pid }
            if let t = Targeting.current() { return t }
            if let p, let owner = Targeting.pid(at: p) { return owner }
            return Targeting.frontmostPID()
        }

        switch name {
        case "click":
            guard let p = pt else { throw Fail(msg: "click needs id or x,y") }
            guard let pid = resolvedPID(p) else { throw Fail(msg: "no target app at click point") }
            Targeting.select(pid)
            let target = el?.ax ?? hit(p)
            let label = el?.label ?? target.map { AX.label($0, AX.str($0, "AXRole")) }
            risk = Safety.check(label: label, key: nil)
            // AXPress works without moving the real pointer or activating the app.
            let press: Strategy = ("ax_press", { target.map { perform($0, "AXPress") } ?? false })
            let mouse: Strategy = ("mouse_click", { Input.click(p, to: pid); return true })
            let focus: Strategy = ("ax_focus", {
                guard let target else { return false }
                return AXUIElementSetAttributeValue(target, "AXFocused" as CFString, kCFBooleanTrue) == .success
            })
            let role = el.map { $0.role } ?? target.map { AX.str($0, "AXRole") } ?? ""
            let isText = AX.textRoles.contains(role)
            // Prefer the AX action whenever the target supports it (works in the
            // background); text fields get focus first; raw mouse events are the
            // last resort for targets with no AX action.
            if isText { strategies = [focus, mouse] }
            else if let target, supports(target, "AXPress") { strategies = [press, mouse] }
            else { strategies = [mouse, press] }
        case "double_click":
            guard let p = pt else { throw Fail(msg: "double_click needs id or x,y") }
            guard let pid = resolvedPID(p) else { throw Fail(msg: "no target app at click point") }
            Targeting.select(pid)
            risk = Safety.check(label: el?.label, key: nil)
            strategies = [("mouse_double_click", { Input.click(p, to: pid, count: 2); return true }),
                          ("ax_open", { guard let e = el else { return false }; return perform(e.ax, "AXOpen") })]
        case "right_click":
            guard let p = pt else { throw Fail(msg: "right_click needs id or x,y") }
            guard let pid = resolvedPID(p) else { throw Fail(msg: "no target app at click point") }
            Targeting.select(pid)
            strategies = [("mouse_right_click", { Input.click(p, to: pid, right: true); return true }),
                          ("ax_show_menu", { guard let e = el else { return false }; return perform(e.ax, "AXShowMenu") })]
        case "move":
            guard let p = pt else { throw Fail(msg: "move needs id or x,y") }
            guard let pid = resolvedPID(p) else { throw Fail(msg: "no target app at move point") }
            Targeting.select(pid)
            Hooks.glide(p, caption)
            Input.move(p, to: pid)
            return ["ok": true]
        case "type":
            guard let text = a["text"] as? String else { throw Fail(msg: "type needs text") }
            guard let pid = resolvedPID(pt) else { throw Fail(msg: "no target app for type") }
            Targeting.select(pid)
            let submit = flag(a, "submit"), replace = flag(a, "replace")
            if submit { risk = Safety.check(label: nil, key: "return") }
            caption = "type \(text.prefix(20))"
            let focus = {
                guard let e = el else { return }
                if AXUIElementSetAttributeValue(e.ax, "AXFocused" as CFString, kCFBooleanTrue) != .success
                    || (AX.attr(e.ax, "AXFocused") as? Bool) != true {
                    Input.click(e.center, to: pid)
                    usleep(80_000)
                }
                usleep(40_000)
            }
            let axSet: Strategy = ("ax_set_value", {
                guard let e = el else { return false }
                focus()
                let before = AX.attr(e.ax, "AXValue") as? String ?? ""
                if replace {
                    guard AXUIElementSetAttributeValue(e.ax, "AXValue" as CFString, text as CFString) == .success else { return false }
                    usleep(60_000)
                    let after = AX.attr(e.ax, "AXValue") as? String
                    return after == nil || after == text || after == before
                }
                if AXUIElementSetAttributeValue(e.ax, "AXSelectedText" as CFString, text as CFString) == .success {
                    usleep(60_000)
                    if let after = AX.attr(e.ax, "AXValue") as? String, after != before { return true }
                    if AX.str(e.ax, "AXRole") == "AXSecureTextField" { return true }
                }
                guard AXUIElementSetAttributeValue(e.ax, "AXValue" as CFString, (before + text) as CFString) == .success else { return false }
                usleep(60_000)
                let after = AX.attr(e.ax, "AXValue") as? String
                return after == nil || after != before
            })
            let keyboard: Strategy = ("keyboard", {
                focus()
                if replace { _ = Input.key("cmd+a", to: pid); usleep(60_000) }
                Input.type(text, to: pid)
                return true
            })
            strategies = el != nil ? [axSet, keyboard] : [keyboard]
            if submit {
                strategies = strategies.map { s in (s.name, { let ok = s.run(); if ok { usleep(150_000); _ = Input.key("return", to: pid) }; return ok }) }
            }
        case "key":
            guard let k = (a["key"] ?? a["combo"]) as? String else { throw Fail(msg: "key needs key, e.g. cmd+shift+t") }
            guard let pid = resolvedPID(pt) else { throw Fail(msg: "no target app for key") }
            Targeting.select(pid)
            risk = Safety.check(label: nil, key: k)
            caption = k
            strategies = [("key_event", { Input.key(k, to: pid) })]
        case "scroll":
            let dir = (a["direction"] as? String ?? "down").lowercased()
            let n = Int32(num(a, "amount") ?? 5)
            let p = pt ?? CGPoint(x: Capture.screenSize.width / 2, y: Capture.screenSize.height / 2)
            guard let pid = resolvedPID(p) else { throw Fail(msg: "no target app for scroll") }
            Targeting.select(pid)
            let (dx, dy): (Int32, Int32) = dir == "up" ? (0, n) : dir == "left" ? (n, 0) : dir == "right" ? (-n, 0) : (0, -n)
            caption = "scroll \(dir)"
            return try execute(name, caption, p, [("scroll_wheel", { Input.scroll(p, to: pid, dx: dx, dy: dy); return true })], retry: false)
        case "drag":
            let fromEl = try elem(a, "from_id")
            let toEl = try elem(a, "to_id")
            let from = fromEl?.center ?? point(a, "from_x", "from_y")
            let to = toEl?.center ?? point(a, "to_x", "to_y")
            guard let f = from, let t = to else { throw Fail(msg: "drag needs from_x,from_y,to_x,to_y (or from_id,to_id)") }
            guard let pid = fromEl?.pid ?? toEl?.pid ?? resolvedPID(f) else { throw Fail(msg: "no target app for drag") }
            Targeting.select(pid)
            Hooks.glide(f, "drag")
            return try execute(name, "drag", t, [("mouse_drag", { Input.drag(f, t, to: pid, duration: num(a, "duration") ?? 0.5); return true })], retry: false)
        default:
            throw Fail(msg: "unknown action \(name)")
        }

        if let r = risk, !confirmed {
            return ["ok": false, "needs_confirmation": true,
                    "error": "Blocked: \(r). Ask the user for explicit approval, then repeat the call with confirm=true."]
        }
        // Never auto-retry an action the user had to approve: a repeat could send or delete twice.
        // Destructive confirmations still verify, but are never automatically retried.
        return try execute(name, caption, pt, strategies, retry: risk == nil && !confirmed)
    }

    static func execute(_ name: String, _ caption: String, _ pt: CGPoint?, _ strategies: [Strategy], retry: Bool) throws -> Args {
        Verify.retryOnNoChange = retry
        let before = Verify.capture(near: pt)
        if let p = pt { Hooks.glide(p, caption) }
        var tried: [String] = []
        for (i, s) in strategies.enumerated() {
            if i > 0 && !retry { break }
            if KillSwitch.aborted { throw Fail(msg: "Stopped by the user's kill switch.") }
            if let p = pt, name.contains("click") { Hooks.ripple(p) }
            Hooks.flourish(name, caption.hasPrefix("scroll ") ? String(caption.dropFirst(7)) : "")
            if !s.run() {
                if tried.isEmpty && i == strategies.count - 1 { throw Fail(msg: "\(s.name) failed (unsupported action or key name)") }
                continue
            }
            tried.append(s.name)
            let d = Verify.settle(before, near: pt)
            if !d.isEmpty {
                if d["pixels"] as? String == "unchanged" { break }
                let r: Args = ["ok": true, "changed": true, "strategy": s.name, "diff": d]
                Verify.retryOnNoChange = true
                return r
            }
            // A dispatched input may already have taken effect outside the observed region.
            // Never fire another mechanism solely because the UI did not visibly change:
            // a repeat could act twice. The agent observes and decides instead.
            break
        }
        if tried.isEmpty { throw Fail(msg: "no strategy could run for \(name)") }
        Verify.retryOnNoChange = true
        return ["ok": true, "changed": false, "dispatched": true, "tried": tried,
                "hint": "Input was dispatched but no change was verified yet. Do not repeat it blindly; call observe (and inspect the screenshot/OCR) before deciding what to do next."]
    }
}
