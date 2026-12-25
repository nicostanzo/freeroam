<div align="center">

<!-- Header Banner -->
<img src="https://capsule-render.vercel.app/api?type=waving&color=0:0d1117,50:161b22,100:00f5d4&height=190&section=header&text=FreeRoam&fontSize=64&fontColor=e6edf3&animation=fadeIn&fontAlignY=38&desc=Multi-Agent%20Windows%20Desktop%20Control%20over%20MCP&descAlignY=62&descSize=19" width="100%" />

<!-- Row 1: Core Repo Badges -->
<p>
  <img src="https://img.shields.io/badge/VERSION-V0.2.0-0088cc?style=for-the-badge&logo=github&logoColor=white&labelColor=555555" alt="Version" />
  <img src="https://img.shields.io/badge/PYTHON-3.10+-4c1?style=for-the-badge&logo=python&logoColor=white&labelColor=555555" alt="Python" />
  <img src="https://img.shields.io/badge/NODE.JS-18+-5a2d82?style=for-the-badge&logo=node.js&logoColor=white&labelColor=555555" alt="Node.js" />
  <img src="https://img.shields.io/badge/PLATFORM-WINDOWS-0078D4?style=for-the-badge&logo=windows&logoColor=white&labelColor=555555" alt="Windows" />
  <img src="https://img.shields.io/badge/STATUS-LOCAL--FIRST-4c1?style=for-the-badge&logo=shield&logoColor=white&labelColor=555555" alt="Local First" />
</p>

<!-- Row 2: Activity & Community Badges -->
<p>
  <a href="https://github.com/nicostanzo/freeroam/commits/main"><img src="https://img.shields.io/github/commit-activity/m/nicostanzo/freeroam?style=for-the-badge&label=COMMIT&color=0088cc&logo=github&logoColor=white&labelColor=555555" alt="Commit Activity" /></a>
  <a href="https://github.com/nicostanzo/freeroam/pulls"><img src="https://img.shields.io/badge/PRS-WELCOME-4c1?style=for-the-badge&logo=github&logoColor=white&labelColor=555555" alt="PRs Welcome" /></a>
  <img src="https://img.shields.io/badge/API%20KEYS-NONE-fe7d37?style=for-the-badge&logo=key&logoColor=white&labelColor=555555" alt="No API Keys" />
</p>

<!-- Row 3: Compatible AI Clients -->
<p>
  <img src="https://img.shields.io/badge/Antigravity-4285F4?style=flat&logo=google&logoColor=white" alt="Antigravity" />
  <img src="https://img.shields.io/badge/Claude%20Code-D97757?style=flat&logo=anthropic&logoColor=white" alt="Claude Code" />
  <img src="https://img.shields.io/badge/Cursor-1F2937?style=flat&logo=cursor&logoColor=white" alt="Cursor" />
  <img src="https://img.shields.io/badge/VS%20Code-007ACC?style=flat&logo=visualstudiocode&logoColor=white" alt="VS Code" />
  <img src="https://img.shields.io/badge/Gemini%20CLI-8E75B2?style=flat&logo=googlegemini&logoColor=white" alt="Gemini CLI" />
  <img src="https://img.shields.io/badge/Codex-10A37F?style=flat&logo=openai&logoColor=white" alt="Codex" />
  <img src="https://img.shields.io/badge/Any%20MCP%20Client-00B894?style=flat" alt="Any MCP Client" />
</p>

<br/>

<p>
  &#x1F5B1;&#xFE0F; <b>Your own multi-agent Windows desktop hub. Colored cursors, parallel UIA actions &amp; zero API keys.</b>
</p>

<p>
  <a href="#-quick-setup-antigravity">&#x1F680; Quick Setup</a> &middot;
  <a href="CHANGELOG.md">&#x2728; What's New</a> &middot;
  <a href="#-usage">&#x2699;&#xFE0F; Usage Guide</a> &middot;
  <a href="#-mcp-tools">&#x1F6E0;&#xFE0F; MCP Tools</a> &middot;
  <a href="docs/privacy.md">&#x1F512; Privacy</a> &middot;
  <a href="docs/setup.md">&#x1F4DA; Docs</a>
</p>

</div>

> Inspired by [Pi Roam](https://pi.dev/roam): one server per person on their own machine, one worker per session, durable state, a live dashboard and plugins — applied to the Windows desktop.

---

## ⚡ Architecture

```mermaid
flowchart TB
    AG["Antigravity / Any MCP Client\n(one or more agents)"]
    MCP["mcp/mcp-server.js\nStdio bridge • auto-starts hub"]
    HUB["python -m freeroam\nLocal HTTP Hub • 127.0.0.1:3857\n(token + Host check)"]

    AG -- "MCP stdio" --> MCP
    MCP -- "HTTP + token" --> HUB

    subgraph Core ["Hub Internals (one process per user)"]
        direction LR
        A["agents.py\n1 worker thread / agent\nUIA in parallel"]
        O["overlay.py\nTransparent click-through\ncolored cursors"]
        D["desktop.py\nUIA • SendInput\nper-window capture"]
        L["INPUT_LOCK\nSerialized mouse & keys\nrestores user cursor"]
        S["store.py\nSQLite (data/state.db)\nhash-chained journal"]
        UI["dashboard.html\nLive map, pause,\nkillswitch & audit"]
    end

    HUB --> Core
```

---

## 🧩 How the parallelism works

<table>
  <tr>
    <td width="33%" valign="top">
      <h4>&#x1F5B1;&#xFE0F; Virtual cursors</h4>
      Every agent gets its own colored cursor drawn by the transparent overlay. They all glide smoothly at once without ever touching your real mouse.
    </td>
    <td width="33%" valign="top">
      <h4>&#x26A1; Parallel UIA actions</h4>
      Semantic actions (<code>invoke</code>, <code>set_value</code>, <code>focus</code>) bypass the real mouse completely, so multiple agents genuinely act in parallel — even across different windows.
    </td>
    <td width="33%" valign="top">
      <h4>&#x1F512; Serialized real input</h4>
      Clicks, typing, and scrolling share one lock (<code>INPUT_LOCK</code>) so agents never mix up keystrokes. After a click, your real mouse returns to where it was.
    </td>
  </tr>
</table>

---

## 🚀 Quick setup (Antigravity)

**Requirements:** Python `3.10+` and Node.js `18+` on Windows. The hub auto-starts on the first tool call.

```powershell
git clone https://github.com/nicostanzo/freeroam.git D:\freeroam
pip install -r D:\freeroam\requirements.txt
New-Item -ItemType Junction -Path "$env:USERPROFILE\.gemini\config\skills\freeroam" -Target "D:\freeroam\skill"
```

Add the server to `%USERPROFILE%\.gemini\config\mcp_config.json` and reload your MCP servers:

```json
"freeroam": {
  "command": "C:\\Program Files\\nodejs\\node.exe",
  "args": ["D:\\freeroam\\mcp\\mcp-server.js"]
}
```

> [!TIP]
> Step-by-step instructions for Claude Code, Cursor, VS Code, Gemini CLI, Codex, and troubleshooting live in **[docs/setup.md](docs/setup.md)**.

---

## 🎮 Usage

```powershell
python -m freeroam start       # start hub in the background (auto-started by MCP bridge too)
python -m freeroam dashboard   # open live dashboard at http://127.0.0.1:3857
python -m freeroam demo        # launch 3 simulated agents on real windows (hover only)
python -m freeroam status      # inspect health and active agents
python -m freeroam stop        # stop the hub cleanly
python -m freeroam serve --speed 0.6   # foreground mode with faster cursor animations
```

**Privacy & audit commands:**

```powershell
python -m freeroam audit                               # verify the journal hash chain
python -m freeroam export --out freeroam-export.json   # export all local data (JSON)
python -m freeroam erase --agent NAME --yes            # erase one agent (omit --agent for all)
python -m freeroam purge                               # purge rows older than retention days
```

### Emergency safety controls

| Shortcut | Action |
| --- | --- |
| `Ctrl+Alt+P` | Pause or resume all agents (emergency brake) |
| `Ctrl+Alt+K` | **Killswitch** — freezes every agent immediately, interrupts in-flight actions, survives restarts |
| `Ctrl+Alt+Shift+K` | Engages the killswitch **and** terminates the hub process immediately |

> [!WARNING]
> Once the killswitch is engaged, MCP calls cannot re-arm it. Only clicking **Rearm** on the local dashboard clears it.

**Example prompts:**
- *"Join as Gemini-Research and open the network settings"*
- *"Show me the active agents"*
- *"Pause Gemini-Mail"*

**End-to-end smoke test:** `python tests/smoke_mcp.py` opens a test window and runs two agents against it in parallel.

---

## 🛠️ MCP tools

| Tool | Purpose |
| --- | --- |
| `roam_join` | Join as an agent (name and `#RRGGBB` color) and get your own cursor |
| `roam_windows`, `roam_ui_tree` | Observe windows and UIA controls with numeric IDs (zero screenshots) |
| `roam_ui_action` | Run `invoke` / `set_value` / `focus` / `click` / `hover` by ID or name |
| `roam_move`, `roam_say` | Glide your virtual cursor and show a speech bubble next to it |
| `roam_click`, `roam_type`, `roam_press`, `roam_scroll` | Serialized real mouse and keyboard input |
| `roam_open` | Open known folders, files, URLs, or apps |
| `roam_wait_for` | Wait server-side until a window or control appears/disappears |
| `roam_batch`, `roam_plugins`, `roam_run_plugin` | Run multi-step sequences or JSON workflows in `hub/plugins` with `{{params}}` |
| `roam_screenshot` | Fallback visual capture (preferably scoped to a single window) |
| `roam_agents`, `roam_control`, `roam_journal` | List, pause, resume, stop, remove, rename, recolor, and inspect history |

---

## 📚 Documentation

| Who | Guide |
| --- | --- |
| Installing (Antigravity, Claude Code, Cursor, VS Code, Gemini CLI, Codex…) | [docs/setup.md](docs/setup.md) |
| Everyday usage (commands, dashboard, prompts, plugins) | [docs/usage.md](docs/usage.md) |
| AI agents using the tools | [skill/SKILL.md](skill/SKILL.md) • [skill/references/tools.md](skill/references/tools.md) |
| Privacy, activity log & GDPR rights | [docs/privacy.md](docs/privacy.md) |
| Contributors & architecture | [AGENTS.md](AGENTS.md) • [docs/architecture.md](docs/architecture.md) |
| Release history | [CHANGELOG.md](CHANGELOG.md) |

---

## 📁 Project layout

```text
freeroam/        Python hub (hub.py, agents.py, overlay.py, desktop.py, tools.py, store.py)
mcp/             mcp-server.js (stdio bridge to the local HTTP hub)
hub/plugins/     JSON multi-step workflows
skill/           Agent skill (SKILL.md + references/tools.md)
docs/            setup.md, usage.md, architecture.md, privacy.md
tests/           smoke_mcp.py, test_privacy.py, fixture_form.ps1
data/            Local runtime state (git-ignored: state.db, hub.json, hub.log)
```

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:0d1117,50:161b22,100:00f5d4&height=100&section=footer" width="100%" />
