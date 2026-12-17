# App testing playbook

Concrete recipes for exercising real macOS apps with `open-computer-use`.
Always start with `get_status` when permissions or coordinates are in doubt.

## Standard smoke sequence

1. `get_status` → backend `macos`, `ready: true`, note `visual_ready`.
2. `list_apps` with the target name → confirm the exact `name`/`bundleIdentifier`.
3. `get_app_state` → confirm `app.active`, `windows`, non-empty tree.
4. `list_windows` → confirm window count and titles.
5. `focus_window` (index or title) when the target is not frontmost.
6. Act with `click`/`set_value`/`press_key`, then `wait_for` the expected text.
7. Re-read `get_app_state` and report the observed value.

## Finder

- `get_app_state("Finder")` returns the desktop/menu-bar tree even with no
  document window. Menu bar items (`File`, `Edit`, `View`, `Go`) are under the
  `menuBar` node.
- To open a folder: `press_key("cmd+shift+g")`, `wait_for` "Go to the folder",
  `type_text(path)`, `press_key("Return")`.
- Column/list rows often have empty titles; read `value`/`description`. Use
  `filter="interactive"` to cut noise.

## Calculator

- Buttons expose labels via AXDescription; the tree shows `title` = `1`,
  `All Clear`, `Add`, etc.
- `click` the digit by element index; verify the display with `wait_for` on the
  digit text or re-read the `AXStaticText` whose role is `Input`.
- After a digit is entered, `All Clear` becomes `Clear`; re-read the tree
  instead of reusing the old label.
- `get_status` on this machine: Screen Recording false → screenshots are dark.
  Calculator work is still fully verifiable through AX values.

## System Settings

- `get_app_state("System Settings")` after opening a pane. The pane title is
  the window title; sidebar rows often have no title, so use the pane title to
  confirm navigation.
- Some panes render their content in SwiftUI and expose only static text plus
  an empty group until the list loads; scroll with `scroll(element_index=...)`
  or wait and re-read. Do not conclude the setting is missing from one empty
  tree.
- Permission panes (Screen Recording, Accessibility) are TCC-protected: the
  server cannot grant them. Report the pane and ask the user to toggle.

## Browsers (Safari / Chrome)

- The accessibility tree exposes the toolbar, address bar, tabs, and page
  content. Prefer AX over OCR.
- Address bar: `press_key("cmd+l")`, `type_text(url)`, `press_key("Return")`,
  then `wait_for` a title or page text.
- Page controls may appear as `AXLink`, `AXButton`, `AXTextField`; scope with
  `window_index` when several windows are open.
- Chrome renders much of the page as one `AXWebArea`; if a control is missing,
  use tab navigation (`press_key("Tab")`) and read the focused element from a
  fresh tree before pressing `Return`.
- Never sign in, accept payments, or submit forms on the user's behalf unless
  explicitly asked.

## Text editors (TextEdit, Notes)

- TextEdit may open the Open dialog when no document exists. `press_key("cmd+n")`
  creates an untitled document; re-read state before looking for `AXTextArea`.
- `set_value` works on `AXTextArea` and reports `verified`. Prefer it to typing
  when replacing content.
- `type_text` handles unicode and multi-line text through the clipboard and
  restores the previous clipboard.
- Undo test edits with `press_key("cmd+z")`; close without saving if the test
  created a document.

## Menu-driven actions

1. `get_app_state`; find a node with role `AXMenuBarItem` and the menu title.
2. `click(element_index)` (or `perform_secondary_action` `AXPress`).
3. `wait_for` the menu item text.
4. Click the item, or use its keyboard equivalent from the tree.

Prefer keyboard shortcuts (`cmd+s`, `cmd+w`) when the tree documents them;
they are faster and less layout-dependent.

## Multi-display and Retina

- AX frames are points; screenshot pixels are not. `get_status.screen.displays`
  lists each display's point size, pixel size, scale, and pixel origin.
- Click by element index whenever possible. When clicking raw pixels, pass
  `coordinate_space="screenshot"`; when clicking an AX center, pass
  `"screen"`.
- A negative display origin (display left of main) is normal; `pixel_to_point`
  handles it. Do not clamp coordinates to the main display.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `get_status` shows `screen_recording.granted: false` | Visual tools are blind; use AX, ask user to grant + restart host. |
| `accessibility.granted: false` | Grant Accessibility to the host app, restart it. |
| Activation says active but tree is empty | Re-read once with `window_index=0`; then `list_windows`. An app can be frontmost with only a menu bar. |
| `element_index` not found / stale | The snapshot was replaced. Call `get_app_state` again. |
| `wait_for` times out | The text may be a `value`, not a `title`; try the exact quoted label or `match_strategy="ocr"` (if visual is ready). |
| `visual_locate` count 0 | Use a quoted phrase from the tree, or `match_strategy="accessibility"`. |
| Click lands on the wrong place | Verify `coordinate_space`; prefer element indexes. |
| MCP tools missing | Check `~/.config/opencode/opencode.jsonc` has `mcp.open-computer-use` directly, not under `mcp.servers`; restart OpenCode. |
