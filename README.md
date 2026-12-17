# computer-use-kit

**Give your AI agent its own hands on your Mac — without ever touching yours.**

Your agent gets a visible cursor of its own, drives real apps through the
Accessibility API, and verifies every click by looking at the screen again.
Meanwhile your mouse stays where you left it, your keyboard stays yours, and
your frontmost app stays frontmost. You keep working. The agent works too.

```text
you:   "open TextEdit, type a shopping list, save it to the Desktop"
agent: observes the AX tree → clicks with its own cyan cursor → types via
       process-targeted events → re-observes to verify → reports what it saw
you:   (still typing in your editor; your pointer never moved)
```

## Why you'll keep it installed

- **Two computers, one Mac.** The agent's input goes straight to its target
  process (`CGEvent.postToPid` + AX actions). It never moves your real pointer,
  never steals keyboard focus, never changes your frontmost app. Close the
  overlay, switch apps, keep working — the agent keeps going.
- **A cursor you can watch.** A cyan-to-blue arrow with subtle, Codex-style
  motion: spring glide with a faint tilt, click squash and a soft ring, and a
  breathing aura halo. An action-label pill ("click", "type"…) fades out ~2s
  after each action. You always see what the agent is doing.
- **It verifies itself.** Every action is followed by a re-observation. The
  agent reports what it *saw*, not what it hoped happened — `dispatched: true,
  changed: false` means unverified, and it will inspect before repeating.
- **Safety built in.** Destructive actions require explicit confirmation. A
  kill switch (Ctrl+Option+Cmd+. or hold Esc for one second) stops everything.
  The overlay is click-through and can never block your real input.
- **Small models welcome.** It performs extremely well with small local vision
  models — see below.

## 60-second install

**Let your agent do it.** Paste [AGENT-SETUP.md](AGENT-SETUP.md) into any
MCP-capable agent (OpenCode, Claude Code, Codex…). It clones the repo, builds
everything, verifies with real evidence, and hands you the two macOS privacy
permissions to grant by hand.

Or do it yourself:

```bash
git clone https://github.com/bilalcodeworld/computer-use-kit.git
cd computer-use-kit
./install.sh              # full kit (maccontrol + open-computer-use)
# or: ./install.sh --no-python   # maccontrol only (recommended)
```

Then grant **Accessibility** and **Screen Recording** to the app that launches
your agent (System Settings → Privacy & Security), restart the agent, and ask
it to "use the computer-use skill".

## What's in the box

| Component | Path | What it is |
|---|---|---|
| **maccontrol** | `maccontrol/` | Swift MCP server: AX-tree observation, ScreenCaptureKit screenshots with on-device OCR, AX actions, per-process input, and the animated agent-cursor overlay. Zero real-input hijacking. |
| **Skill + agent** | `opencode/` | The `computer-use` skill and agent definition: the observe → act → verify loop, tool cheat sheet, and per-app testing playbook. |
| **open-computer-use** | `open-computer-use/` | Optional Python MCP server (17 tools: app state, accessibility trees, mouse/keyboard, OCR, visual targeting). Drives the *real* pointer, so it's opt-in — `--no-python` skips it. |
| **Installer** | `install.sh`, `install/` | One command: builds maccontrol, sets up the Python env, patches the agent config (with timestamped backup), checks permissions. |

## How the virtual input works

1. **Targeting** — the agent picks a target app; it's tracked separately from
   the frontmost app, so switching targets never steals focus.
2. **Observation** — the Accessibility tree plus screenshots with on-device
   OCR; coordinates are in screenshot pixels, elements come with stable ids.
3. **Action** — AX actions (`press`, `set value`, …) where available, otherwise
   `CGEvent.postToPid` so events go directly to the target process.
4. **Verification** — re-observe and compare; the agent reports observed
   changes, never assumed ones.

### Custom cursor artwork

The built-in arrow is drawn in code, so the binary ships with no third-party
image. To use your own PNG: set `MACCONTROL_CURSOR_ART=/path/to/art.png`, or
drop a `cursor.png` next to the built binary. The tip is detected automatically
as the opaque pixel closest to the top-left corner, so the arrow lands exactly
on the target point.

## Small local models: this is the point

You don't need a frontier model to drive a Mac. The servers do the heavy
lifting: the AX tree returns compact, labeled elements with stable ids, and
screenshots come with on-device OCR — so the model never has to infer pixel
coordinates from raw images. A small vision model only needs to pick element
ids, read the returned diffs, and verify: the same loop a frontier model runs.

In practice, a local Ollama or LM Studio vision model drives real macOS apps
reliably through this skill. If your laptop can run a 3B–8B vision model, it
can run computer-use.

## Built on

This kit's computer-use skill and app-testing playbook are adapted from
[TopherMayor/open-computer-use](https://github.com/TopherMayor/open-computer-use)
(MIT), and the bundled `open-computer-use/` directory is that project, included
under its MIT license (see `open-computer-use/LICENSE`). Local modifications:
the skill was rewritten around maccontrol's virtual-input tools, and personal
test artifacts were removed. Thanks to TopherMayor for the original work.

`maccontrol` itself is original code, released under the MIT license below.

## License

MIT — see [LICENSE](LICENSE).
