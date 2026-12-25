# Step-by-step setup

This guide takes you from nothing to "an AI agent moves its own cursor on my desktop". The examples use
`D:\freeroam` as the project folder: if you put it elsewhere, replace the path everywhere.

## 0. Requirements

| Requirement | Version | Check |
| --- | --- | --- |
| Windows | 10 or 11 | — |
| Python | 3.10 or later (tested with 3.11) | `python --version` |
| Node.js | 18 or later (for the MCP bridge) | `node --version` |
| Git | any | `git --version` |
| An AI client with MCP support | Antigravity, Claude Code, Cursor… | — |

No API keys: FreeRoam never calls a model. The intelligence is your client's own agent.

## 1. Get the project

```powershell
git clone https://github.com/nicostanzo/freeroam.git D:\freeroam
cd D:\freeroam
```

## 2. Install the Python dependencies

```powershell
pip install -r requirements.txt
```

## 3. Check it works, without any AI

```powershell
python -m freeroam demo          # starts the hub and 3 simulated agents for 40 seconds
python -m freeroam dashboard     # opens http://127.0.0.1:3857
```

**What you should see:** three colored cursors (Demo-1, Demo-2, Demo-3) moving between the buttons of your open
windows, each with its name, speech bubbles and a dashed box around the element it looks at. The demo never clicks or
types.

Full test, optional:

```powershell
python tests\smoke_mcp.py
```

The test opens a "FreeRoam Test" window, has two agents work on it through the MCP bridge (as an AI client would) and
closes it at the end. It uses the real keyboard once, so don't touch the keyboard or mouse for about 15 seconds. It
must end with `RESULT: ALL OK`.

## 4. Connect Antigravity

### 4.1 MCP server

Open `%USERPROFILE%\.gemini\config\mcp_config.json`. In the app you also get there from **… (Additional Options) →
MCP Servers**. Add `freeroam` inside `mcpServers` and leave the rest of the file as it is:

```json
{
  "mcpServers": {
    "freeroam": {
      "command": "C:\\Program Files\\nodejs\\node.exe",
      "args": ["D:\\freeroam\\mcp\\mcp-server.js"]
    }
  }
}
```

Notes:

- In JSON, backslashes must be doubled.
- If `node` is on your PATH, `"command": "node"` works too.
- You don't need to start the hub yourself: the MCP bridge starts it on the first connection.

### 4.2 Skill

The skill teaches the agent how to use the tools. Link the project's `skill` folder into Antigravity's global skills
with a junction. It needs no admin rights and stays up to date with every `git pull`:

```powershell
New-Item -ItemType Junction -Path "$env:USERPROFILE\.gemini\config\skills\freeroam" -Target "D:\freeroam\skill"
```

### 4.3 Reload and check

1. Restart Antigravity, or reload the MCP servers from **… → MCP Servers**.
2. In the server list, **freeroam** must show **19 tools**, all starting with `roam_`.
3. Tell an agent:

   > Join FreeRoam as "Gemini-Test", tell me which windows are open, and point your cursor at the close button of
   > the Antigravity window.

   The agent calls `roam_join`, then `roam_windows`, `roam_ui_tree` and `roam_ui_action` with `action: "hover"`. Its
   cursor appears on screen and flies to the button.

### 4.4 Several agents at once

- **Antigravity swarm:** with the `swarm` skill, every worker is an agent in its own conversation. Tell the
  coordinator: *"Every worker should join FreeRoam with its own worker name"*. Each worker gets its own cursor.
- **Separate conversations:** open several conversations or agents and give each one a different name, for example
  *"You are Gemini-Mail"* and *"You are Gemini-Calendar"*.
- **Management:** from any conversation you can ask *"Show me the FreeRoam agents"*, *"Pause Gemini-Mail"* or
  *"Stop all agents"*. Or use the dashboard. **Ctrl+Alt+P** always pauses everyone.

## 5. Other AI clients

The server is always the same: command `node` with argument `D:\freeroam\mcp\mcp-server.js`, stdio transport.

**What has been verified:**

- The bridge is tested with a stdio MCP client (`tests/smoke_mcp.py`).
- The Antigravity configuration is the one in step 4.
- For the other clients, the formats below are the ones from their own documentation: if a client changes its
  format, its documentation wins.

To teach the agent FreeRoam's rules:

- If the client supports Agent Skills, link the `skill` folder as in step 4.2.
- Otherwise paste the content of `skill/SKILL.md` into the client's rules or custom instructions.
- The server also sends a short summary of the rules when it starts (the MCP `instructions` field).

### Claude Code

```powershell
claude mcp add --scope user freeroam -- node D:\freeroam\mcp\mcp-server.js
New-Item -ItemType Junction -Path "$env:USERPROFILE\.claude\skills\freeroam" -Target "D:\freeroam\skill"
```

Check with `claude mcp list`, or with `/mcp` inside a session.

### Claude Desktop

In `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{ "mcpServers": { "freeroam": { "command": "node", "args": ["D:\\freeroam\\mcp\\mcp-server.js"] } } }
```

Then restart Claude Desktop and paste `skill/SKILL.md` into a project's instructions.

### Gemini CLI

In `%USERPROFILE%\.gemini\settings.json` (not the same file as Antigravity's):

```json
{ "mcpServers": { "freeroam": { "command": "node", "args": ["D:\\freeroam\\mcp\\mcp-server.js"] } } }
```

For the rules, add the content of `skill/SKILL.md` to `GEMINI.md`.

### Cursor

In `%USERPROFILE%\.cursor\mcp.json` (global) or in the project's `.cursor\mcp.json`:

```json
{ "mcpServers": { "freeroam": { "command": "node", "args": ["D:\\freeroam\\mcp\\mcp-server.js"] } } }
```

For the rules, copy `skill/SKILL.md` into a Cursor rule (`.cursor/rules/`).

### VS Code (GitHub Copilot, agent mode)

In the project's `.vscode\mcp.json`, or with the **MCP: Add Server** command:

```json
{ "servers": { "freeroam": { "type": "stdio", "command": "node", "args": ["D:\\freeroam\\mcp\\mcp-server.js"] } } }
```

### Codex CLI

In `%USERPROFILE%\.codex\config.toml`:

```toml
[mcp_servers.freeroam]
command = "node"
args = ["D:\\freeroam\\mcp\\mcp-server.js"]
```

### Windsurf

In `%USERPROFILE%\.codeium\windsurf\mcp_config.json`, same `mcpServers` format as Cursor.

### Any other MCP client

It only needs stdio server support: run `node D:\freeroam\mcp\mcp-server.js` and speak JSON-RPC over stdin and
stdout. A complete Python example is in `tests/smoke_mcp.py`, class `Bridge`.

## 6. Environment variables (optional)

Put them in the MCP server's `env` block or in your shell:

| Variable | Default | What it's for |
| --- | --- | --- |
| `FREEROAM_PYTHON` | `pythonw`, then `python` | interpreter the bridge uses to start the hub, if Python isn't on the client's PATH |
| `FREEROAM_PORT` | `3857` | first port the hub tries (then the next 9) |
| `FREEROAM_DATA` | `D:\freeroam\data` | state folder: database, `hub.json`, log |

Example for Antigravity:

```json
"freeroam": {
  "command": "node",
  "args": ["D:\\freeroam\\mcp\\mcp-server.js"],
  "env": { "FREEROAM_PYTHON": "C:\\Python311\\pythonw.exe" }
}
```

## 7. Updating

```powershell
cd D:\freeroam
git pull
pip install -r requirements.txt
python -m freeroam stop          # next time it's used, the bridge restarts the hub with the new code
```

Then reload the MCP servers in your client. The skill linked with the junction is already up to date.

## 8. Uninstalling

1. `python -m freeroam stop`
2. Remove the `freeroam` block from the client's MCP configuration.
3. Remove the skill junction: `Remove-Item "$env:USERPROFILE\.gemini\config\skills\freeroam"`. This deletes only the
   link, not the project folder.
4. Delete the project folder.

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| No `roam_*` tools in the client | MCP server not configured or client not reloaded | check step 4.1 and reload the MCP servers |
| "Cannot start Python" | the client can't find Python on its PATH | set `FREEROAM_PYTHON` to the path of `pythonw.exe` |
| "The FreeRoam hub did not start" | the hub fails at startup | read `data\hub.log`; run `python -m freeroam serve` in a terminal to see the error |
| No cursors on screen | the overlay didn't start | run `python -m freeroam serve` in a terminal and check the errors; with `--no-overlay` the hub works without cursors |
| Ctrl+Alt+P does nothing | another app already uses that shortcut | the log says "hotkey unavailable"; use the dashboard's "Pause all" button |
| `roam_type` refuses to type | the window didn't come to the front | use `roam_ui_action` with `action: "set_value"` |
| "Element not found" | stale tree or element too deep | read `roam_ui_tree` again with `max_depth` 8-10 |
| The dashboard is on another port | 3857 was busy | the port in use is in `data\hub.json`; `python -m freeroam dashboard` opens the right one |
| All agents share one cursor | they don't pass `agent` | the skill must be loaded; remind the agent to use `roam_join` and `agent=` |
