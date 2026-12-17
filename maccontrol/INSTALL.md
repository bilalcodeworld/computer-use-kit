# Install

1. From the repository root run `./install.sh` (or `./install.sh --no-python` for maccontrol only).
   To install just the Swift server: `cd maccontrol && ./setup.sh`.
2. Allow Accessibility and Screen Recording for the launching app in System Settings > Privacy & Security.
3. Run `./maccontrol/.build/release/maccontrol status` to check both permissions.
4. OpenCode watches config and skills; `/reload` if this session's tool list is stale.
5. In a fresh session, use `maccontrol_status`, then `maccontrol_observe` before acting.
6. Use element ids first; verify every returned diff. Use screenshot-pixel coordinates only when AX lacks a target.
7. Toggle the cursor with `maccontrol_overlay(enabled: true|false)`.
8. Stop with Ctrl+Option+Cmd+. or hold Esc for one second; call `maccontrol_resume` only after user authorization.
