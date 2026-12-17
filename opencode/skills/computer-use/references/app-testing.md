# App testing playbook (`maccontrol_*`)

Concrete recipes for exercising real macOS apps in the background. Input goes
only to the agent's target app; the user's real pointer/keyboard/frontmost app
stay untouched. Start with `maccontrol_status` when permissions, coordinates,
or the target app are in doubt.

## Standard smoke sequence

1. `maccontrol_status` → confirm `accessibility` and `screen_recording` are
   true and note `target_app`.
2. `maccontrol_open_app(name)` → launches or switches target in the background
   (no focus theft) and returns elements.
3. `maccontrol_observe` → confirm the expected window and non-empty elements.
4. Act with `maccontrol_click` / `maccontrol_type` / `maccontrol_key` by
   element `id`.
5. `maccontrol_wait` for expected text or `maccontrol_observe` again; report
   the value or window you observed.

## Finder

- `maccontrol_open_app("Finder")` observes the desktop/menu bar even with no
  document window. `menubar: true` on observe includes menu bar items.
- To open a folder: `maccontrol_key("cmd+shift+g")`, `maccontrol_wait` for
  "Go to the folder", `maccontrol_type`, `maccontrol_key("Return")`.
- Column/list rows often have empty titles; read `label`/`value`.

## Calculator

- Buttons expose labels via AXDescription, so `label` carries `1`,
  `All Clear`, `Add`, etc.
- `maccontrol_click` the digit by element `id`; verify the display with
  `maccontrol_wait` on the digit text or a fresh observe.
- After a digit is entered, `All Clear` becomes `Clear`; re-read the tree
  instead of reusing old ids.

## System Settings

- `maccontrol_open_app("System Settings")` opens it in the background.
- Some panes render in SwiftUI and expose only static text plus an empty group
  until content loads; scroll with `maccontrol_scroll(element_index=...)` or
  wait and re-read. Do not conclude a setting is missing from one empty tree.
- TCC/permission panes cannot be toggled by the server. Report the pane and ask
  the user to toggle the setting.

## Browsers (Safari / Chrome)

- `maccontrol_observe` exposes toolbar, address bar, tabs, and page content.
- Address bar: `maccontrol_key("cmd+l")`, `maccontrol_type(url)`,
  `maccontrol_key("Return")`, then `maccontrol_wait` for a title/page text.
- Page controls may be `AXLink`, `AXButton`, `AXTextField`; if a control is
  missing, use `maccontrol_key("Tab")` and re-read the focused element before
  pressing `Return`.
- Never sign in, accept payments, or submit forms on the user's behalf unless
  explicitly asked.

## Text editors (TextEdit, Notes)

- TextEdit may open an Open dialog when no document exists;
  `maccontrol_key("cmd+n")` creates a new background document. Re-read before
  looking for `AXTextArea`.
- `maccontrol_type(id, text, replace: true)` prefers AX value setting and
  reports the resulting diff. Prefer it to raw typing when replacing content.
- The agent cursor overlay is on by default and shows an action label and click
  ripple; toggle it with `maccontrol_overlay(enabled: true|false)`.
- Close test documents without saving when you created them; do not leave test
  artifacts in the user's apps.

## Menus and keyboard shortcuts

- Prefer documented keyboard shortcuts (`cmd+s`, `cmd+w`) via `maccontrol_key`;
  they are faster and less layout-dependent.
- For menu items, `maccontrol_observe(menubar: true)` and click the menu bar
  item by `id`, then `maccontrol_wait` for the menu, then click the item.
- Return/Escape/destructive shortcuts go through the safety check; a
  `needs_confirmation` result requires explicit user approval before repeating
  with `confirm: true`.

## Multi-display and Retina

- `maccontrol_status` lists each display's frame and reports `image_scale`.
- AX frames and `x,y` share the scaled top-left mosaic space of screenshots;
  use `screenshot: "yes"` to get the exact current canvas and OCR boxes.
- Click by element `id` whenever possible. The visible agent cursor picks the
  display containing the target and never moves the real pointer.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `accessibility: false` | Run `maccontrol_setup`, allow the launching app in System Settings → Privacy & Security → Accessibility, restart it. |
| `screen_recording: false` | Grant Screen Recording to the launching app and restart it; visual-only work is blocked. |
| `aborted: true` | Kill switch tripped (Ctrl+Option+Cmd+. or Esc held 1s). Stop; only call `maccontrol_resume` after the user says to continue. |
| Element id stale/gone | Call `maccontrol_observe` again for fresh ids. |
| `needs_confirmation` | Ask the user for explicit approval, then repeat with `confirm: true`. |
| Dispatched but `changed: false` | Unverified, not failed. Observe/inspect UI or OCR before deciding; never blindly repeat. |
| Target app wrong | `maccontrol_open_app(name)` or `maccontrol_observe(app: name)` switches the agent target without focus theft. |
| Window not chosen | `maccontrol_focus_window(title or index)` selects the right window in the target app. |
