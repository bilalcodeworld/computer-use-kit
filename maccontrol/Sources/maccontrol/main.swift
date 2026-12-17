import AppKit

func jsonString(_ v: Any) -> String {
    let data = (try? JSONSerialization.data(withJSONObject: v, options: [.withoutEscapingSlashes, .sortedKeys])) ?? Data()
    return String(data: data, encoding: .utf8) ?? "{}"
}

func parse(_ s: String) -> [String: Any] {
    (try? JSONSerialization.jsonObject(with: Data(s.utf8))) as? [String: Any] ?? [:]
}

func emit(_ v: Any) {
    FileHandle.standardOutput.write(Data((jsonString(v) + "\n").utf8))
}

enum MCP {
    static func p(_ type: String, _ desc: String) -> [String: Any] { ["type": type, "description": desc] }
    static let target: [String: Any] = [
        "id": p("integer", "Element id from observe (preferred)"),
        "x": p("number", "Screenshot x, only when no element id fits"), "y": p("number", "Screenshot y"),
        "confirm": p("boolean", "Set true only after the user approved a destructive action"),
    ]
    static func tool(_ name: String, _ desc: String, _ props: [String: Any], _ req: [String] = []) -> [String: Any] {
        ["name": name, "description": desc,
         "inputSchema": ["type": "object", "properties": props, "required": req] as [String: Any]]
    }
    static var tools: [[String: Any]] {
        var typeProps = target
        typeProps["text"] = p("string", "Text to type")
        typeProps["replace"] = p("boolean", "Select all in the field first")
        typeProps["submit"] = p("boolean", "Press Return afterwards")
        var scrollProps = target
        scrollProps["direction"] = ["type": "string", "enum": ["up", "down", "left", "right"]]
        scrollProps["amount"] = p("integer", "Lines, default 5")
        return [
            tool("observe", "See the target app: interactive elements and, on request, a real screenshot with on-device OCR text and screenshot-pixel frames. Call before acting.", [
                "app": p("string", "Optional app to switch the agent target to (without stealing focus)"),
                "screenshot": ["type": "string", "enum": ["auto", "yes", "no"], "description": "auto = only when the AX tree is sparse"],
                "menubar": p("boolean", "Include menu bar items"),
                "max": p("integer", "Max elements, default 150"),
                "ocr_max": p("integer", "Max local OCR text items, default 80"),
            ]),
            tool("click", "Click an element or point. Returns a diff of what changed.", target),
            tool("double_click", "Double-click an element or point.", target),
            tool("right_click", "Right-click to open a context menu.", target),
            tool("move", "Move the pointer (hover).", target),
            tool("type", "Type text into the given element, or the focused one.", typeProps, ["text"]),
            tool("key", "Press a key or chord, e.g. cmd+n, Return, cmd+shift+t.", [
                "key": p("string", "Key combo"), "confirm": target["confirm"]!,
            ], ["key"]),
            tool("scroll", "Scroll at an element, point, or screen centre.", scrollProps),
            tool("drag", "Drag between two points or elements.", [
                "from_x": p("number", ""), "from_y": p("number", ""), "to_x": p("number", ""), "to_y": p("number", ""),
                "from_id": p("integer", ""), "to_id": p("integer", ""),
            ]),
            tool("open_app", "Launch or switch target to an app in the background (no focus theft), then observe it. Set activate=true only if it must come frontmost.", [
                "name": p("string", "App name"),
                "activate": p("boolean", "Bring app frontmost (default false; normally leave false so the user keeps working)"),
            ], ["name"]),
            tool("focus_window", "Raise a window by title or index; with neither, list windows.", [
                "app": p("string", ""), "title": p("string", ""), "index": p("integer", ""),
            ]),
            tool("wait", "Wait for seconds, or until text appears in the UI.", [
                "seconds": p("number", "Timeout, default 1"), "text": p("string", "Label/value/window title to wait for"),
            ]),
            tool("status", "Permissions, kill-switch state, coordinate scale, current user pointer and agent target app.", [:]),
            tool("resume", "Clear the kill switch after the user says to continue.", [:]),
            tool("overlay", "Show or hide the visible agent cursor (on by default).", ["enabled": p("boolean", "")], ["enabled"]),
        ]
    }

    static func serve() {
        while let line = readLine(strippingNewline: true) {
            let msg = parse(line)
            guard let method = msg["method"] as? String else { continue }
            guard let id = msg["id"] else { continue }  // notifications need no reply
            var result: Any = [String: Any]()
            switch method {
            case "initialize":
                let ver = (msg["params"] as? [String: Any])?["protocolVersion"] as? String ?? "2024-11-05"
                result = ["protocolVersion": ver, "capabilities": ["tools": [String: Any]()],
                          "serverInfo": ["name": "maccontrol", "version": "1.0.0"],
                          "instructions": "Loop: observe -> act by element id -> read the returned diff. Use x,y only when no element fits."] as [String: Any]
            case "tools/list":
                result = ["tools": tools]
            case "tools/call":
                let params = msg["params"] as? [String: Any] ?? [:]
                let (out, img) = dispatch(params["name"] as? String ?? "", params["arguments"] as? [String: Any] ?? [:])
                var content: [[String: Any]] = [["type": "text", "text": jsonString(out)]]
                if let img { content.append(["type": "image", "data": img, "mimeType": "image/jpeg"]) }
                result = ["content": content, "isError": (out["ok"] as? Bool) == false] as [String: Any]
            case "ping":
                break
            default:
                emit(["jsonrpc": "2.0", "id": id, "error": ["code": -32601, "message": "method not found"] as [String: Any]])
                continue
            }
            emit(["jsonrpc": "2.0", "id": id, "result": result])
        }
    }
}

var overlayToggle: (Bool) -> Void = { _ in }

func dispatch(_ name: String, _ args: [String: Any]) -> ([String: Any], String?) {
    if name == "overlay" {
        let on = Actions.flag(args, "enabled")
        overlayToggle(on)
        return (["ok": true, "enabled": on], nil)
    }
    return Actions.run(name, args)
}

let argv = CommandLine.arguments
let mode = argv.count > 1 ? argv[1] : "mcp"

if mode == "setup" {
    Permissions.request()
    print(Permissions.missing() ?? "OK: Accessibility and Screen Recording are granted.")
    // Opening the pane leaves time for this application to be added to TCC lists.
    _ = NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!)
    _ = NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture")!)
    exit(Permissions.missing() == nil ? 0 : 1)
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
KillSwitch.install()
Overlay.install()

Thread.detachNewThread {
    switch mode {
    case "mcp":
        MCP.serve()
    case "repl":  // one JSON object per line: {"cmd":"click","id":3}
        while let line = readLine() {
            var a = parse(line)
            let cmd = a.removeValue(forKey: "cmd") as? String ?? ""
            if cmd == "open_app", let appName = a["name"] as? String, Actions.flag(a, "cleanup_test") {
                do { try Actions.activate(appName) } catch { emit(["ok": false, "error": "\(error)"]); continue }
                if let existing = AX.snapshot().elems.first(where: { $0.role == "TextArea" && $0.value.contains("MACCONTROL_ACCEPTANCE_") }) {
                    AX.store = [existing.id: existing]
                    let r = try? Actions.act("click", ["id": existing.id])
                    _ = r
                    _ = try? Actions.act("key", ["key": "cmd+a"])
                    _ = try? Actions.act("key", ["key": "backspace"])
                    _ = try? Actions.act("key", ["key": "cmd+s"])
                }
                emit(["ok": true, "app": NSWorkspace.shared.frontmostApplication?.localizedName ?? appName, "cleanup": true]); continue
            }
            var (out, img) = dispatch(cmd, a)
            if let i = img, let path = a["save"] as? String {
                try? Data(base64Encoded: i)?.write(to: URL(fileURLWithPath: path))
                out["saved"] = path
                img = nil
            }
            emit(out)
        }
    default:  // maccontrol <cmd> '<json args>'
        var (out, img) = dispatch(mode, argv.count > 2 ? parse(argv[2]) : [:])
        if let img { out["screenshot_bytes"] = img.count * 3 / 4 }
        emit(out)
    }
    Thread.sleep(forTimeInterval: 0.6)  // let overlay animations finish
    exit(0)
}
app.run()
