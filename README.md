# FreeRoam

A local hub for Windows where **several agents work on the desktop together, each with its own colored cursor on
screen**. The agents are **Antigravity's** (or any MCP client's): no external API keys, no model connected to the hub.

The idea comes from [Pi Roam](https://pi.dev/roam): one server per person on their own machine, one worker per
session, durable state, a live dashboard and plugins. Here it is applied to the Windows desktop.

```text
Antigravity (one or more agents)
   │  MCP stdio
   ▼
mcp/mcp-server.js        bridge: forwards the tools to the hub and starts it if it isn't running
   │  HTTP 127.0.0.1:3857 (token + Host check)
   ▼
python -m freeroam       hub: one process per user
   ├─ agents             one worker thread per agent (UIA in parallel), pause/stop state
   ├─ overlay            transparent, always-on-top window that lets clicks through: draws the cursors
   ├─ desktop            UIA (pywin32 + uiautomation), SendInput, per-window capture
   ├─ input lock         real mouse and keyboard serialized between agents; the user's mouse goes back where it was
   ├─ journal            SQLite (data/state.db): agents and actions
   └─ dashboard          http://127.0.0.1:3857: live map of the cursors, agents, journal, pause
```

## How the parallelism works

- **Virtual cursors:** every agent has its own cursor, drawn by the overlay. They all move at once and never touch
  the real mouse.
- **UIA actions** (`invoke`, `set_value`, `focus`): they don't use the real mouse, so several agents really act in
  parallel, even on different windows.
- **Real input** (clicks, typing, scrolling): goes through one shared lock, so two agents never mix up their
  keystrokes. After a click the user's mouse goes back where it was.

## Documentation

| For | Read |
| --- | --- |
| Whoever installs it (Antigravity, Claude Code, Cursor, VS Code, Gemini CLI, Codex…) | [docs/setup.md](docs/setup.md): step by step |
| Everyday users | [docs/usage.md](docs/usage.md): commands, dashboard, prompts, plugins |
| An AI agent using the tools | [skill/SKILL.md](skill/SKILL.md) and [skill/references/tools.md](skill/references/tools.md) |
| Privacy, activity log and GDPR rights | [docs/privacy.md](docs/privacy.md) |
| Whoever changes the code (person or AI) | [AGENTS.md](AGENTS.md) and [docs/architecture.md](docs/architecture.md) |
| What changed | [CHANGELOG.md](CHANGELOG.md) |

## Quick setup (Antigravity)

```powershell
git clone https://github.com/nicostanzo/freeroam.git D:\freeroam
pip install -r D:\freeroam\requirements.txt
New-Item -ItemType Junction -Path "$env:USERPROFILE\.gemini\config\skills\freeroam" -Target "D:\freeroam\skill"
```

Then add the server to `%USERPROFILE%\.gemini\config\mcp_config.json` and reload the MCP servers:

```json
"freeroam": { "command": "C:\\Program Files\\nodejs\\node.exe", "args": ["D:\\freeroam\\mcp\\mcp-server.js"] }
```

You need Python 3.10 or later and Node 18 or later. The hub starts by itself on the first call. Details, other clients
and troubleshooting are in [docs/setup.md](docs/setup.md).

## Usage

```powershell
python -m freeroam start       # hub in the background (the MCP bridge also starts it by itself)
python -m freeroam dashboard   # opens the dashboard
python -m freeroam demo        # 3 simulated agents on your real windows (hover only, no clicks)
python -m freeroam status
python -m freeroam audit       # verify the journal hash chain
python -m freeroam export --out freeroam-export.json   # access/portability export
python -m freeroam erase --agent NAME --yes             # right to erasure (omit --agent: everything)
python -m freeroam purge       # purge rows older than FREEROAM_RETENTION_DAYS (default 30)
python -m freeroam stop
python -m freeroam serve --speed 0.6   # in the foreground, faster animations
```

- **Ctrl+Alt+P** pauses or resumes all agents (emergency brake).
- **Ctrl+Alt+K** engages the killswitch: every agent is frozen immediately (in-flight actions are interrupted) and nothing can re-arm it over MCP; it survives a hub restart. **Ctrl+Alt+Shift+K** also kills the hub process at once. Both are on the dashboard too; only "Rearm" clears the killswitch.
- From Antigravity you can say for example: *"Join as Gemini-Research and open the network settings"*,
  *"Show me the active agents"*, or *"Pause Gemini-Mail"*.
- End-to-end test: `python tests/smoke_mcp.py` opens a test window and two agents work on it in parallel.

## MCP tools

| Tool | What it does |
| --- | --- |
| `roam_join` | join as an agent (name and color) and get your own cursor |
| `roam_windows`, `roam_ui_tree` | observation without pixels (windows, UIA tree with ids) |
| `roam_ui_action` | `invoke` / `set_value` / `focus` / `click` / `hover` by id or name |
| `roam_move`, `roam_say` | point at a spot, show a speech bubble next to the cursor |
| `roam_click`, `roam_type`, `roam_press`, `roam_scroll` | serialized real input |
| `roam_open` | known folders, files, URLs, apps |
| `roam_wait_for` | wait until a window or control appears/disappears, without polling from the client |
| `roam_batch`, `roam_plugins`, `roam_run_plugin` | several steps in one round trip; JSON workflows in `hub/plugins` with `{{parameters}}` |
| `roam_screenshot` | fallback only, preferably of a single window |
| `roam_agents`, `roam_control`, `roam_journal` | management: list, pause, resume, stop, remove, rename, color, history |

## Layout

```text
freeroam/        Python hub: hub.py (API + dashboard), agents.py, overlay.py, desktop.py, tools.py, store.py
mcp/             mcp-server.js (stdio bridge to the hub)
hub/plugins/     JSON workflows
skill/           the skill for agents: SKILL.md and references/tools.md
docs/            setup.md, usage.md, architecture.md, privacy.md
tests/           end-to-end smoke test and test window
data/            local state (git-ignored): state.db, hub.json (port and token), hub.log
```
