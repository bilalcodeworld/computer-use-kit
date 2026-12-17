import AppKit
import QuartzCore

/// Transparent, click-through, always-on-top window that draws the agent's cursor.
/// It never takes focus and ignores all mouse events, so real input passes straight through.
/// Once the agent has acted once, the cursor stays visible until it is toggled off.
///
/// Motion is subtle and simple, in the style of clean cursor-animation packs: a
/// critically damped spring glide with a faint tilt and velocity stretch, a small
/// squash pulse plus one soft ring on click, a gentle breathing aura halo, and a
/// small physical gesture per action (press-dip on clicks, typing wobble, scroll
/// nudge, grab-swell on drag).
///
/// Artwork is a code-drawn cyan-to-blue rounded arrow by default, so the binary
/// ships with no third-party image. A custom PNG can be supplied with the
/// `MACCONTROL_CURSOR_ART` environment variable or a `cursor.png` file placed
/// next to the binary; its tip is detected automatically.
final class Overlay {
    static let shared = Overlay()
    private var window: NSWindow?
    private var screenObserver: NSObjectProtocol?
    private let cursor = CALayer()   // positioned at the pointer tip
    private let pointer = CALayer()  // tilts with velocity
    private let art = CALayer()      // artwork; stretched/squashed around the tip
    private let motion = CALayer()   // per-action flourish transforms; never touched by the spring
    private let aura = CALayer()     // soft radial halo, breathing
    private let pill = CALayer()
    private let text = CATextLayer()
    private var last: CGPoint?
    private var labelGeneration = 0
    private var idleTimer: Timer?
    private(set) var enabled = ProcessInfo.processInfo.environment["MACCONTROL_CURSOR"] != "0"
    private let accent = NSColor(calibratedRed: 0.34, green: 0.25, blue: 0.98, alpha: 1)
    private let accent2 = NSColor(calibratedRed: 0.00, green: 0.72, blue: 0.98, alpha: 1)
    private let font = NSFont.systemFont(ofSize: 11, weight: .medium)

    // Spring physics state (main-thread only).
    private var timer: Timer?
    private var pos = CGPoint.zero
    private var vel = CGPoint.zero
    private var target = CGPoint.zero
    private var squash: CGFloat = 0
    private var auraPosition = CGPoint(x: 10.7, y: -13.5)

    static func install() {
        Hooks.glide = { p, label in shared.glide(to: p, label: label) }
        Hooks.ripple = { p in DispatchQueue.main.async { shared.ripple(at: p) } }
        Hooks.flourish = { a, d in shared.flourish(a, detail: d) }
        overlayToggle = { on in DispatchQueue.main.sync { shared.setEnabled(on) } }
        shared.screenObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { _ in
                shared.rebuild()
        }
    }

    /// Hide the overlay window while `body` runs so screen captures (verification
    /// fingerprints, screenshots) never include the agent cursor, its ripple or its
    /// label pill. Without this the overlay's own pixels look like a UI change and
    /// every action "verifies" as successful.
    func withHiddenOverlay<T>(_ body: () -> T) -> T {
        guard enabled, window != nil else { return body() }
        DispatchQueue.main.sync { window?.orderOut(nil) }
        defer { DispatchQueue.main.sync { window?.orderFrontRegardless() } }
        return body()
    }

    /// Fade the cursor out after a period of inactivity so a cursor left over from
    /// an earlier session (or another chat's process) does not linger on screen.
    /// The next action brings it back at full opacity.
    private func resetIdleFade() {
        idleTimer?.invalidate()
        idleTimer = Timer.scheduledTimer(withTimeInterval: 8.0, repeats: false) { [weak self] _ in
            guard let self, self.enabled else { return }
            CATransaction.begin()
            CATransaction.setAnimationDuration(0.6)
            self.cursor.opacity = 0
            CATransaction.commit()
        }
    }

    private func setEnabled(_ on: Bool) {
        enabled = on
        if !on {
            window?.orderOut(nil)
        } else if let last {
            DispatchQueue.main.async { [weak self] in
                guard let self, let w = self.ensureWindow(at: last) else { return }
                w.orderFrontRegardless()
                self.cursor.opacity = 1
                self.resetIdleFade()
            }
        }
    }

    /// Screen layout changed: recreate the overlay on the right display and keep the
    /// cursor visible at its last position.
    private func rebuild() {
        guard enabled else { return }
        window?.orderOut(nil)
        window = nil
        guard let last, let w = ensureWindow(at: last) else { return }
        w.orderFrontRegardless()
        cursor.opacity = 1
    }

    private func ensureWindow(at point: CGPoint? = nil) -> NSWindow? {
        let target = (point ?? last).map(Coord.quartzToAppKit)
        let exact = target.flatMap { p in NSScreen.screens.first(where: { $0.frame.contains(p) }) }
        let nearest = target.flatMap { p in
            NSScreen.screens.min { a, b in
                let da = hypot(max(a.frame.minX - p.x, 0, p.x - a.frame.maxX),
                               max(a.frame.minY - p.y, 0, p.y - a.frame.maxY))
                let db = hypot(max(b.frame.minX - p.x, 0, p.x - b.frame.maxX),
                               max(b.frame.minY - p.y, 0, p.y - b.frame.maxY))
                return da < db
            }
        }
        let screen = exact ?? nearest ?? NSScreen.main ?? NSScreen.screens.first
        guard let screen else { return nil }
        if let w = window, w.screen === screen { return w }
        window?.orderOut(nil)
        window = nil
        let w = NSWindow(contentRect: screen.frame, styleMask: .borderless, backing: .buffered, defer: false)
        w.isOpaque = false
        w.backgroundColor = .clear
        w.hasShadow = false
        w.ignoresMouseEvents = true
        w.level = .screenSaver
        w.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenAuxiliary]
        w.isReleasedWhenClosed = false
        w.setFrame(screen.frame, display: false)
        let view = NSView(frame: CGRect(origin: .zero, size: screen.frame.size))
        view.wantsLayer = true
        w.contentView = view
        let scale = screen.backingScaleFactor

        // Rebuild the cursor hierarchy. The cursor layer's anchor is the pointer tip;
        // `pointer` tilts with velocity, `art` stretches around the tip, `aura` breathes.
        cursor.sublayers?.forEach { $0.removeFromSuperlayer() }
        pointer.sublayers?.forEach { $0.removeFromSuperlayer() }
        motion.sublayers?.forEach { $0.removeFromSuperlayer() }
        pointer.bounds = .zero
        pointer.position = .zero
        pointer.transform = CATransform3DIdentity

        if let img = CursorArt.image {
            let side: CGFloat = 36
            art.contents = img
            art.contentsGravity = .resize
            art.contentsScale = scale
            // Anchor the artwork so its tip lands exactly on the pointer position.
            art.anchorPoint = CGPoint(x: CursorArt.tip.x, y: 1 - CursorArt.tip.y)
            art.bounds = CGRect(origin: .zero, size: CGSize(width: side, height: side))
            art.position = .zero
            auraPosition = CGPoint(x: 10.7, y: -13.5)
        } else {
            // Built-in artwork: a cyan-to-blue rounded arrow drawn in code, so the
            // binary ships with no third-party image. The tip sits at (2, 26).
            let side: CGFloat = 28
            let tip = CGPoint(x: 2, y: 26)
            let path = roundedPolygon([
                CGPoint(x: 2, y: 26), CGPoint(x: 2, y: 9.5), CGPoint(x: 6.6, y: 13.1),
                CGPoint(x: 9.4, y: 6.8), CGPoint(x: 11.8, y: 7.9), CGPoint(x: 9, y: 14.1),
                CGPoint(x: 14.6, y: 14.1),
            ], radius: 1.8)
            let fill = CAGradientLayer()
            fill.frame = CGRect(origin: .zero, size: CGSize(width: side, height: side))
            fill.colors = [
                NSColor(calibratedRed: 0.0, green: 0.85, blue: 1.0, alpha: 1).cgColor,
                NSColor(calibratedRed: 0.10, green: 0.50, blue: 1.0, alpha: 1).cgColor,
            ]
            fill.startPoint = CGPoint(x: 0, y: 1)
            fill.endPoint = CGPoint(x: 1, y: 0)
            fill.contentsScale = scale
            let mask = CAShapeLayer()
            mask.frame = fill.frame
            mask.path = path
            mask.fillColor = NSColor.black.cgColor
            mask.contentsScale = scale
            fill.mask = mask
            let rim = CAShapeLayer()
            rim.path = path
            rim.frame = fill.frame
            rim.fillColor = NSColor.clear.cgColor
            rim.strokeColor = NSColor.white.withAlphaComponent(0.85).cgColor
            rim.lineWidth = 1.2
            rim.lineJoin = .round
            rim.contentsScale = scale
            art.sublayers?.forEach { $0.removeFromSuperlayer() }
            art.anchorPoint = CGPoint(x: tip.x / side, y: 1 - tip.y / side)
            art.bounds = CGRect(origin: .zero, size: CGSize(width: side, height: side))
            art.position = .zero
            art.addSublayer(fill)
            art.addSublayer(rim)
            auraPosition = CGPoint(x: 6, y: -11)
        }
        art.shadowOpacity = 0.35
        art.shadowRadius = 3
        art.shadowOffset = CGSize(width: 0, height: -1.5)
        art.shadowColor = NSColor.black.cgColor

        if let halo = CursorArt.aura {
            let size: CGFloat = 120
            aura.contents = halo
            aura.contentsGravity = .resize
            aura.contentsScale = scale
            aura.bounds = CGRect(origin: .zero, size: CGSize(width: size, height: size))
            // Center the halo on the arrow's visual body, slightly behind the tip.
            aura.position = auraPosition
            aura.opacity = 0.3
            let breatheOpacity = CAKeyframeAnimation(keyPath: "opacity")
            breatheOpacity.values = [0.16, 0.28, 0.16]
            breatheOpacity.keyTimes = [0, 0.5, 1]
            breatheOpacity.duration = 3.2
            breatheOpacity.repeatCount = .infinity
            aura.add(breatheOpacity, forKey: "breathe")
            let breatheScale = CAKeyframeAnimation(keyPath: "transform.scale")
            breatheScale.values = [0.96, 1.04, 0.96]
            breatheScale.keyTimes = [0, 0.5, 1]
            breatheScale.duration = 3.2
            breatheScale.repeatCount = .infinity
            aura.add(breatheScale, forKey: "breatheScale")
        }

        pointer.addSublayer(aura)
        pointer.addSublayer(motion)
        motion.addSublayer(art)
        cursor.addSublayer(pointer)

        pill.backgroundColor = accent.cgColor
        pill.borderColor = NSColor.white.withAlphaComponent(0.28).cgColor
        pill.borderWidth = 1
        pill.cornerRadius = 9
        pill.shadowOpacity = 0.25
        pill.shadowRadius = 3
        pill.shadowOffset = CGSize(width: 0, height: -1)
        text.font = font
        text.fontSize = font.pointSize
        text.foregroundColor = NSColor.white.cgColor
        text.contentsScale = scale
        text.truncationMode = .end
        pill.addSublayer(text)
        cursor.addSublayer(pill)
        cursor.opacity = 0
        view.layer?.addSublayer(cursor)
        window = w
        return w
    }

    /// Polygon with rounded corners: each vertex is cut back by `radius` along both
    /// of its edges and joined with a quadratic curve through the vertex.
    private func roundedPolygon(_ pts: [CGPoint], radius: CGFloat) -> CGPath {
        let path = CGMutablePath()
        let n = pts.count
        func unit(_ from: CGPoint, _ to: CGPoint) -> CGPoint {
            let dx = to.x - from.x, dy = to.y - from.y
            let len = max(hypot(dx, dy), 0.0001)
            return CGPoint(x: dx / len, y: dy / len)
        }
        for i in 0..<n {
            let prev = pts[(i + n - 1) % n], cur = pts[i], next = pts[(i + 1) % n]
            let u1 = unit(cur, prev), u2 = unit(cur, next)
            let p1 = CGPoint(x: cur.x + u1.x * radius, y: cur.y + u1.y * radius)
            let p2 = CGPoint(x: cur.x + u2.x * radius, y: cur.y + u2.y * radius)
            if i == 0 { path.move(to: p1) } else { path.addLine(to: p1) }
            path.addQuadCurve(to: p2, control: cur)
        }
        path.closeSubpath()
        return path
    }

    private func local(_ p: CGPoint) -> CGPoint {
        guard let w = window else { return p }
        let appKit = Coord.quartzToAppKit(p)
        return CGPoint(x: appKit.x - w.frame.minX, y: appKit.y - w.frame.minY)
    }

    private func setLabel(_ s: String) {
        pill.isHidden = s.isEmpty
        if s.isEmpty { return }
        let w = min(220, ceil((s as NSString).size(withAttributes: [.font: font]).width) + 2)
        text.string = s
        pill.frame = CGRect(x: 14, y: -50, width: w + 16, height: 20)
        text.frame = CGRect(x: 8, y: 2.5, width: w, height: 14)
        // Show the label for the current action, then fade it out; the cursor arrow
        // itself stays visible. A newer action cancels the pending fade.
        pill.opacity = 1
        labelGeneration += 1
        let gen = labelGeneration
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.0) { [weak self] in
            guard let self, self.labelGeneration == gen else { return }
            CATransaction.begin()
            CATransaction.setAnimationDuration(0.35)
            self.pill.opacity = 0
            CATransaction.commit()
        }
    }

    /// Spring-damped glide toward `p`, Codex-style: arced spring path, tilt with
    /// velocity, stretch while moving, squash on click, idle sway after arriving.
    func glide(to p: CGPoint, label: String) {
        var block = 0.0
        DispatchQueue.main.sync {
            guard enabled, let w = ensureWindow(at: p) else { return }
            stopIdlePulse()
            motion.removeAnimation(forKey: "flourish")
            w.orderFrontRegardless()
            setLabel(label)
            let end = local(p)
            if last == nil {
                let sys = Coord.appKitToQuartz(CGEvent(source: nil)?.location ?? Coord.quartzToAppKit(p))
                pos = local(sys)
            }
            target = end
            vel = .zero
            let dist = hypot(end.x - pos.x, end.y - pos.y)
            block = dist < 2 ? 0 : min(0.6, 0.18 + Double(dist) / 2400)
            cursor.opacity = 1
            resetIdleFade()
            if timer == nil {
                let t = Timer(timeInterval: 1.0 / 120, target: self, selector: #selector(tick), userInfo: nil, repeats: true)
                RunLoop.main.add(t, forMode: .common)
                timer = t
            }
            last = p
        }
        if block > 0 { Thread.sleep(forTimeInterval: block) }
    }

    /// 120 Hz velocity-verlet spring integration (critically damped, no overshoot);
    /// applies a subtle tilt and velocity stretch plus the click squash, then stops
    /// itself once settled.
    @objc private func tick(_ t: Timer) {
        let dt: CGFloat = 1.0 / 120
        let k: CGFloat = 140
        let c: CGFloat = 2 * sqrt(140)
        let ax = k * (target.x - pos.x) - c * vel.x
        let ay = k * (target.y - pos.y) - c * vel.y
        vel.x += ax * dt
        vel.y += ay * dt
        pos.x += vel.x * dt
        pos.y += vel.y * dt
        let speed = hypot(vel.x, vel.y)
        let dist = hypot(target.x - pos.x, target.y - pos.y)

        var sx = min(0.045, speed * 0.0002)
        var sy = sx * 0.7
        squash *= exp(-dt * 9)
        sx *= 1 + 0.06 * squash
        sy *= 1 - 0.12 * squash
        let tilt = max(-6, min(6, vel.x * 0.008))

        CATransaction.begin()
        CATransaction.setDisableActions(true)
        cursor.position = pos
        pointer.transform = CATransform3DMakeRotation(tilt * .pi / 180, 0, 0, 1)
        art.transform = CATransform3DMakeScale(1 + sx, 1 - sy, 1)
        CATransaction.commit()

        if dist < 0.8 && speed < 4 {
            t.invalidate()
            timer = nil
            startIdlePulse()
        }
    }

    private func ripple(at p: CGPoint) {
        guard enabled, let root = window?.contentView?.layer else { return }
        resetIdleFade()
        squash = 1
        let ring = CAShapeLayer()
        let r: CGFloat = 20
        ring.path = CGPath(ellipseIn: CGRect(x: -r, y: -r, width: 2 * r, height: 2 * r), transform: nil)
        ring.position = local(p)
        ring.fillColor = accent2.withAlphaComponent(0.25).cgColor
        ring.strokeColor = accent2.cgColor
        ring.lineWidth = 2
        ring.opacity = 0
        root.insertSublayer(ring, below: cursor)

        let grow = CABasicAnimation(keyPath: "transform.scale")
        grow.fromValue = 0.25
        grow.toValue = 1.3
        let fade = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = 0.9
        fade.toValue = 0
        let group = CAAnimationGroup()
        group.animations = [grow, fade]
        group.duration = 0.45
        group.timingFunction = CAMediaTimingFunction(name: .easeOut)
        CATransaction.begin()
        CATransaction.setCompletionBlock { ring.removeFromSuperlayer() }
        ring.add(group, forKey: "ripple")
        CATransaction.commit()

    }

    /// Gentle idle "breathing" pulse on the arrowhead so the cursor feels alive
    /// while the agent is thinking. It scales around the tip (the layer's anchor
    /// point), so the click point never moves. Removed as soon as a new action
    /// starts, so it never fights the spring-glide transforms.
    private func startIdlePulse() {
        guard enabled, art.superlayer != nil else { return }
        if art.animationKeys()?.contains("idlePulse") == true { return }
        let pulse = CAKeyframeAnimation(keyPath: "transform")
        pulse.values = [
            CATransform3DMakeScale(1.0, 1.0, 1),
            CATransform3DMakeScale(1.025, 1.025, 1),
            CATransform3DMakeScale(1.0, 1.0, 1),
        ]
        pulse.keyTimes = [0, 0.5, 1]
        pulse.duration = 3.5
        pulse.repeatCount = .infinity
        pulse.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
        art.add(pulse, forKey: "idlePulse")
    }

    private func stopIdlePulse() {
        art.removeAnimation(forKey: "idlePulse")
    }

    /// Subtle per-action micro-motion, played on the dedicated `motion` layer so it
    /// never fights the spring-glide transforms on `pointer`/`art`. Each action gets
    /// a small physical gesture: a press-dip on clicks, a typing wobble, a nudge in
    /// the scroll direction, a grab-swell on drag. All are a few points at most and
    /// always settle back to identity, so the tip never drifts from the click point.
    func flourish(_ action: String, detail: String) {
        guard enabled, motion.superlayer != nil else { return }
        motion.removeAnimation(forKey: "flourish")
        let id = CATransform3DIdentity
        func t(_ x: CGFloat, _ y: CGFloat) -> CATransform3D { CATransform3DMakeTranslation(x, y, 0) }
        func s(_ v: CGFloat) -> CATransform3D { CATransform3DMakeScale(v, v, 1) }
        func dip(_ depth: CGFloat, _ dur: CFTimeInterval) -> CAKeyframeAnimation {
            let k = CAKeyframeAnimation(keyPath: "transform")
            k.values = [id, t(0, -depth), id]
            k.keyTimes = [0, 0.4, 1]
            k.duration = dur
            k.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            return k
        }
        let anim: CAKeyframeAnimation
        switch action {
        case "click":
            anim = dip(1.1, 0.3)                       // small press-dip under the squash + ripple
        case "double_click":
            let k = CAKeyframeAnimation(keyPath: "transform")
            k.values = [id, t(0, -1.3), id, t(0, -1.3), id]
            k.keyTimes = [0, 0.22, 0.5, 0.72, 1]
            k.duration = 0.5
            k.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            anim = k
        case "right_click":
            anim = dip(1.4, 0.32)
        case "type":
            // Rapid, tiny horizontal wobble — like the arrow is typing.
            let k = CAKeyframeAnimation(keyPath: "transform")
            k.values = [id, t(1.4, 0), t(-1.4, 0), t(0.9, 0), t(-0.9, 0), id]
            k.keyTimes = [0, 0.2, 0.4, 0.6, 0.8, 1]
            k.duration = 0.55
            k.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            anim = k
        case "key":
            anim = dip(1.6, 0.28)                      // single key-strike dip
        case "scroll":
            // Nudge a few points in the scroll direction, then settle back.
            let d: CGFloat = 3
            let k = CAKeyframeAnimation(keyPath: "transform")
            switch detail {
            case "up":    k.values = [id, t(0, d), id]
            case "left":  k.values = [id, t(-d, 0), id]
            case "right": k.values = [id, t(d, 0), id]
            default:      k.values = [id, t(0, -d), id]
            }
            k.keyTimes = [0, 0.45, 1]
            k.duration = 0.45
            k.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            anim = k
        case "drag":
            // Small "grab" swell while the drag is held.
            let k = CAKeyframeAnimation(keyPath: "transform")
            k.values = [id, s(1.07), id]
            k.keyTimes = [0, 0.4, 1]
            k.duration = 0.4
            k.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            anim = k
        default:
            return                                      // move/observe: the glide is the motion
        }
        motion.add(anim, forKey: "flourish")
    }
}