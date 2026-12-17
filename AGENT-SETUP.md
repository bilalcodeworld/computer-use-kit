# Agent setup prompt

Copy everything between the two rules below and paste it into your agent
(OpenCode, Claude Code, Codex, or any MCP-capable agent). The agent will clone
the repo, install everything, verify it with real evidence, and then hand the
two macOS privacy permissions back to you — those can only be granted by a
human, by hand.

---

Install the computer-use kit on this machine from GitHub, then verify it. Work
through it in one go and don't ask me whether to continue; stop and ask only
where I marked "ASK ME".

Repo: `https://github.com/bilalcodeworld/computer-use-kit`

What it contains: the `computer-use` skill, a matching `computer-use` agent,
and two MCP servers — `maccontrol` (Swift, builds with `swift build`; virtual
pointer/keyboard that never touches my real mouse or keyboard) and
`open-computer-use` (Python, optional; drives the real pointer, so it is
opt-in).

Do this in order:

1. **Clone** to `~/computer-use-kit` (if a folder of that name already exists,
   rename the old one to `computer-use-kit.bak-<timestamp>` rather than
   deleting it):
   `git clone https://github.com/bilalcodeworld/computer-use-kit ~/computer-use-kit`

2. **Read** `~/computer-use-kit/README.md` first and follow it. Then run its
   installer: `cd ~/computer-use-kit && ./install.sh`
   (use `./install.sh --no-python` if I asked for maccontrol only).
   - Before running, check prerequisites and report anything missing rather
     than installing system packages silently: `swift --version` (needs Xcode
     command line tools — `xcode-select -p`) and `python3 --version` (needs
     3.10+). If Xcode CLT are missing, tell me to run `xcode-select --install`
     and wait for me. That's an ASK ME point.
   - The script copies the skill and agent into `~/.config/opencode/`, builds
     maccontrol, creates `open-computer-use/.venv`, and patches
     `~/.config/opencode/opencode.jsonc` with the MCP server entries and their
     permissions.
   - If I am not using OpenCode, skip the config patch and instead register the
     two MCP servers in my client's config the same way:
     `maccontrol` → `~/computer-use-kit/maccontrol/.build/release/maccontrol mcp`,
     `open-computer-use` → `~/computer-use-kit/open-computer-use/.venv/bin/open-computer-use-mcp`.

3. **Do not replace my agent config wholesale.** No config file from another
   machine should be copied in. Only the MCP-server and permissions blocks may
   change, and the installer makes a timestamped backup — confirm the backup
   file exists next to the config before you finish.

4. **Do not edit per-session permission prompts into existence or try to fake
   macOS privacy permissions.** Accessibility and Screen Recording must be
   granted by me, by hand.

5. **Verify the build**, not just the exit code:
   - `~/computer-use-kit/maccontrol/.build/release/maccontrol status` — report
     the raw JSON, especially `accessibility` and `screen_recording`.
   - `~/computer-use-kit/open-computer-use/.venv/bin/open-computer-use-mcp
     --self-test` — report the result.
   - Show me the new MCP-server entries and permissions additions that ended up
     in my agent config, and confirm the file still parses and that my
     pre-existing MCP servers are untouched.

6. **Stop before using the tools.** The new MCP servers are loaded at process
   start, so they will not exist in this session. Do not pretend to call
   `maccontrol_*` or `open-computer-use_*` now, and do not try to work around
   it with shell, AppleScript, or `cliclick`.

7. **Then tell me exactly this**, as a short numbered checklist:
   - Open System Settings → Privacy & Security → Accessibility and enable the
     app that launches my agent (Terminal, iTerm, or the agent app).
   - Same for Screen Recording.
   - Fully quit and reopen the agent, then start a new session.
   - Final check with a computer-use request; it should call
     `maccontrol_status`, then `maccontrol_observe` before acting.

Finish with a short report: install location, one line per step (done /
skipped / failed), the two binary paths, permission status as reported by
`maccontrol status`, the backup path of the config, and anything I must fix
myself. If any step failed, give me the exact error text and the command that
produced it instead of guessing at a workaround.

---

## Why the prompt is worded this way

- The repo is cloned, so the agent always gets the current public code.
- An agent that "helps" by rewriting the agent config from another machine's
  copy would wipe existing providers and plugins, so the config rule is
  explicit.
- macOS Accessibility / Screen Recording cannot be granted by an agent, and
  the MCP tools only appear after a restart — the prompt tells the agent to
  stop and hand off rather than flail.
- It asks for observable evidence (raw status JSON, self-test output, config
  diff) rather than "installation successful".
