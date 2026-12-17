# OpenComputerUse vs Codex Computer-Use Comparison

## What You Have Now (OpenComputerUse MCP)

| Feature | Codex | OpenComputerUse |
|---------|-------|-----------------|
| **Visual feed** | Live video with mouse overlay | Base64 screenshots returned via tools |
| **Control loop** | Autonomous (capture→analyze→act) | Tool-based (you call tools) |
| **Element detection** | Vision model + Accessibility | macOS Accessibility API + OCR |
| **Mouse visualization** | Real-time cursor | Annotated screenshots with numbered boxes |
| **App interaction** | Direct OS control | Direct OS control (Accessibility API) |

## Key Improvements Made

### 1. Updated Skill (`the computer-use skill`)
- Clear **Codex-like workflow** diagram
- **Visual feedback tips**: Always use `annotate_screenshot=true`
- **Tool cheat sheet** with when to use each tool
- **Common patterns** for click, type, wait, multi-window
- **Troubleshooting table** for common issues

### 2. Visual Agent Script (`scripts/visual_agent.py`)
Runs an **autonomous observe→act→verify loop** like Codex:
```bash
cd open-computer-use
./scripts/run_visual_agent.sh --app Safari --task "Go to github.com and search for opencode"
```
Features:
- Captures annotated screenshots at each step
- Saves screenshots to `artifacts/screenshots/`
- Shows element list with indexes
- Interactive action selection (or `--vision` for GPT-4o)
- Draws mouse pointer on screenshots when clicking

### 3. Existing MCP Tools Already Provide Codex-like Features

| Codex Feature | OpenComputerUse Equivalent |
|---------------|---------------------------|
| See mouse pointer | `annotate_screenshot=true` draws numbered boxes on every element |
| Live screen | `get_app_state` returns fresh screenshot + tree |
| Click by description | `visual_click description="Submit button"` |
| Find element | `visual_locate description="login field"` |
| OCR text | `analyze_screenshot ocr=true` |
| Wait for UI | `wait_for condition="text" text="Welcome"` |
| Compare before/after | `screenshot_diff before="last"` |

## How to Use in OpenCode (Codex-like Workflow)

```python
# 1. Get annotated state (like Codex's live view)
state = get_app_state(app="Safari", annotate_screenshot=True)
# state.screenshot = base64 PNG with numbered boxes
# state.accessibility_tree = elements with element_index

# 2. Find target (by description like Codex)
match = visual_locate(app="Safari", description="Search box")

# 3. Act
click(element_index=match.element_index)  # or visual_click

# 4. Verify
state = get_app_state(app="Safari", annotate_screenshot=True)
# Check screenshot shows expected result
```

## Permissions Required

For the **MCP server** (used by OpenCode):
- ✅ Accessibility: Granted to OpenCode app
- ✅ Screen Recording: Granted to OpenCode app

For **standalone visual_agent.py**:
- Run via `./scripts/run_visual_agent.sh` (uses venv python)
- Grant Accessibility + Screen Recording to Terminal/iTerm2
- Or run through OpenCode's MCP (recommended)

## Quick Start

1. **In OpenCode**: Just ask naturally — "Open Safari and go to github.com"
2. **Standalone visual agent**: 
   ```bash
   cd open-computer-use
   ./scripts/run_visual_agent.sh --app Safari --task "Go to github.com"
   ```
3. **With vision model** (autonomous decisions):
   ```bash
   ./scripts/run_visual_agent.sh --app Safari --task "..." --vision --vision-key $OPENAI_API_KEY
   ```

## Architecture Summary

```
OpenCode (LLM)          MCP Server (open-computer-use)          macOS
     │                         │                                  │
     ├─ get_app_state ────────►│                                  │
     │◄── screenshot + tree ───┤  Accessibility API               │
     │                         │  Screencapture                    │
     ├─ click(element_index)──►│                                  │
     │◄── result ──────────────┤  AXPress / pyautogui             │
     │                         │                                  │
     └─ visual_click ──────────│  OCR + Matcher                   │
```

The MCP server **already uses native macOS APIs** (not shell commands) — the skill just needed better guidance on how to use the visual tools effectively.