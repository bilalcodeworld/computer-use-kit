import AppKit

/// Which app the agent is driving. Kept separate from the user's frontmost app
/// so the agent can keep working while the user uses another app.
enum Targeting {
    private static let lock = NSLock()
    private static var _pid: pid_t?
    static let ownPID = ProcessInfo.processInfo.processIdentifier

    static func select(_ pid: pid_t?) {
        guard let pid, pid > 0, pid != ownPID else { return }
        lock.lock()
        _pid = pid
        lock.unlock()
    }

    static func current() -> pid_t? {
        lock.lock()
        let p = _pid
        lock.unlock()
        guard let p, NSRunningApplication(processIdentifier: p) != nil else { return nil }
        return p
    }

    /// Frontmost non-agent app whose window is under a global Quartz point.
    static func pid(at p: CGPoint) -> pid_t? {
        guard let infos = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }
        for info in infos {
            let pid = (info[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value ?? 0
            if pid == 0 || pid == ownPID { continue }
            if let alpha = (info[kCGWindowAlpha as String] as? NSNumber)?.doubleValue, alpha <= 0 { continue }
            guard let b = info[kCGWindowBounds as String] as? [String: Any],
                  let x = (b["X"] as? NSNumber)?.doubleValue,
                  let y = (b["Y"] as? NSNumber)?.doubleValue,
                  let w = (b["Width"] as? NSNumber)?.doubleValue,
                  let h = (b["Height"] as? NSNumber)?.doubleValue else { continue }
            let r = CGRect(x: x, y: y, width: w, height: h)
            if r.contains(p), NSRunningApplication(processIdentifier: pid) != nil { return pid }
        }
        return nil
    }

    static func frontmostPID() -> pid_t? {
        NSWorkspace.shared.frontmostApplication?.processIdentifier
    }

    static func resolve(_ name: String) -> NSRunningApplication? {
        let raw = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty else { return nil }
        let want = raw.lowercased().replacingOccurrences(of: ".app", with: "")
        let running = NSWorkspace.shared.runningApplications.filter {
            $0.activationPolicy == .regular && $0.processIdentifier != ownPID
        }
        if let exact = running.first(where: {
            ($0.localizedName ?? "").lowercased().replacingOccurrences(of: ".app", with: "") == want
                || ($0.bundleIdentifier ?? "").lowercased() == raw.lowercased()
        }) { return exact }
        return running.first(where: {
            ($0.localizedName ?? "").lowercased().contains(want)
                || ($0.bundleIdentifier ?? "").lowercased().contains(want)
        })
    }

    /// Resolve a running app, or launch it without stealing the user's focus
    /// unless `activate` is explicitly requested.
    static func resolveOrLaunch(_ name: String, activate: Bool = false) throws -> pid_t {
        if let app = resolve(name) {
            if activate {
                _ = app.activate(options: [.activateAllWindows])
                Thread.sleep(forTimeInterval: 0.2)
            }
            return app.processIdentifier
        }
        guard let url = Actions.findApp(name) else { throw Fail(msg: "app '\(name)' not found") }
        let cfg = NSWorkspace.OpenConfiguration()
        cfg.activates = activate
        let sem = DispatchSemaphore(value: 0)
        var launchedPID: pid_t = 0
        NSWorkspace.shared.openApplication(at: url, configuration: cfg) { app, _ in
            launchedPID = app?.processIdentifier ?? 0
            sem.signal()
        }
        _ = sem.wait(timeout: .now() + 10)
        if launchedPID == 0, let running = NSWorkspace.shared.runningApplications.first(where: {
            $0.bundleURL?.standardizedFileURL == url.standardizedFileURL
        }) {
            launchedPID = running.processIdentifier
        }
        guard launchedPID != 0 else { throw Fail(msg: "could not launch '\(name)'") }
        if activate {
            let deadline = Date().addingTimeInterval(5)
            while Date() < deadline {
                if NSWorkspace.shared.frontmostApplication?.processIdentifier == launchedPID { break }
                Thread.sleep(forTimeInterval: 0.1)
            }
        }
        return launchedPID
    }
}

