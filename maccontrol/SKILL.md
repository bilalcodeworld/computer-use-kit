---
name: computer-use
description: Control macOS apps with native Accessibility and CoreGraphics tools; observe the real UI and verify each action.
---

# macOS Computer Use

Use the `maccontrol_*` MCP tools for visible UI work. They use the Accessibility tree, ScreenCaptureKit, AX actions, and process-targeted CoreGraphics input. Do not drive UI with shell, AppleScript, `cliclick`, pyautogui, or `open-computer-use_*`; those move the user's real pointer and steal keyboard focus.

The loop is deliberately model-agnostic: structured AX elements with stable ids and on-device OCR mean even small local vision models can drive real apps reliably through this skill. The agent has its own virtual pointer and keyboard. Input is sent directly to the agent's target app (AX actions plus per-process events); the user's physical pointer, keyboard focus, and frontmost app are not touched, so the user can keep working in another app while the agent works.

## Loop: observe → act → verify

1. Call `maccontrol_status` first if permissions are uncertain or a tool fails. It reports permissions, displays, scale, the user's real pointer (for reference only), and the current `target_app`.
2. Call `maccontrol_observe`. It returns compact interactive elements (`id`, `role`, `label`, `value`, `frame`) for the agent's target app. Pass `app` to switch target without stealing focus. Request `screenshot: "yes"` for an image plus on-device OCR (`visible_text`); screenshot-pixel coordinates and OCR boxes share the frame coordinate space. Use a fresh id from the latest observation.
3. Prefer `maccontrol_click`/`maccontrol_type` with an element `id`. Use `x,y` only if the AX tree is empty or lacks the control; request `screenshot: "yes"` and use coordinates in screenshot pixels.
4. Read the action result and call `maccontrol_observe` to confirm meaningful changes. `dispatched: true, changed: false` means unverified—not failed. Never blindly repeat; inspect UI/OCR, then decide.
5. The visible agent cursor is on by default: a cyan-to-blue rounded arrow drawn in code (no third-party artwork shipped; supply your own PNG via `MACCONTROL_CURSOR_ART` or a `cursor.png` next to the binary), anchored tip-first at the target point. Motion is subtle and Codex-style: a critically damped spring glide with a faint velocity tilt and stretch, a squash pulse plus one soft ring on click, and a soft breathing cyan/blue aura halo behind the arrow. Once the agent acts, the cursor stays visible until toggled off; the small action-label pill ("move", "click", …) fades out ~2s after each action. The overlay is click-through and never takes focus or blocks real input. Toggle it with `maccontrol_overlay(enabled: true|false)`. It is visual feedback only; the real system pointer stays where the user left it. **When the task is done, toggle it off before your final response — see "Task-end cleanup" below.**

## Tools

- `maccontrol_status` — report permissions, displays, scale, activity/target app, and the user's real pointer in screenshot pixels.
- `maccontrol_open_app(name, activate?)` — launch an app or switch the agent target to it in the background (no focus theft), then observe it. Set `activate: true` only when it must come frontmost.
- `maccontrol_focus_window(app?, title?, index?)` — raise/select a window in the target app, or list its windows when no title/index is given.
- `maccontrol_click`, `maccontrol_double_click`, `maccontrol_right_click`, `maccontrol_move` — target `id` or screenshot-pixel `x,y`.
- `maccontrol_type(text, id?, replace?, submit?)` — enter text; `replace` selects all first. `submit` presses Return.
- `maccontrol_key(key)` — press a key/chord such as `cmd+n`, `cmd+shift+t`, `Return`.
- `maccontrol_scroll(direction, amount?, id?, x?, y?)` — scroll at a target or screen centre.
- `maccontrol_drag(from_x, from_y, to_x, to_y)` or use `from_id`/`to_id`.
- `maccontrol_wait(text?, seconds?)` — wait for a UI label/window or a duration (max 30s).
- `maccontrol_resume` — clear the kill switch only after the user says to continue.
- `maccontrol_overlay(enabled)` — show/hide the agent cursor overlay.

## Task-end cleanup (mandatory)

The skill stops when the task stops. When a computer-use task is complete and you are writing your final response to the user:

1. Hide the agent cursor overlay: `maccontrol_overlay(enabled: false)`. The overlay persists after the last action by default; leaving it on screen makes it look like the agent is still active and confuses the user.
2. Cancel anything still running for that task (pending commands, background tasks) so nothing acts after the response.
3. Do not re-enable the overlay until the next computer-use task begins (`maccontrol_overlay(enabled: true)` at task start, if it is not already on).

This applies even when the task ended in failure or was abandoned: clean up the visible artifacts before responding.

## Safety and permissions

- Ask before deleting, sending, purchasing, paying, or otherwise committing. If a tool returns `needs_confirmation`, obtain explicit user approval, then repeat with `confirm: true`.
- Stop on Ctrl+Option+Cmd+. or Esc held for one second. Do not call `resume` without user authorization.
- The server requires macOS Accessibility and Screen Recording permissions. `maccontrol_setup` prompts; allow the launching app (usually Terminal or OpenCode) under System Settings → Privacy & Security, then restart it.
- Screenshots are JPEG, mosaicked across active displays and scaled to at most 1280px wide; AX frames and x,y map across that mosaic. Input is delivered to the target app without moving the real pointer. Local Vision OCR is included. Canvas-only visual work still needs an image-capable model; OCR cannot interpret icons, layers or visual quality.
