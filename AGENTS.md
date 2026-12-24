# AGENTS.md: guide for AIs working on this repository

FreeRoam is a local hub for Windows. Several AI agents (Antigravity, Claude Code, any MCP client) work on the desktop
together, each with its own colored cursor drawn by a transparent overlay. No external API keys: the hub never calls
a model.

- **Using FreeRoam as an agent** (not changing it): read `skill/SKILL.md`.
- **Installing it:** `docs/setup.md`.
- **Everyday use:** `docs/usage.md`.
- **How it works inside:** `docs/architecture.md`. Read it before changing the code.

## Map

```text
freeroam/   Python hub: hub.py (HTTP + startup), tools.py (MCP schemas and handlers), agents.py (agents and
            workers), desktop.py (UIA, SendInput, capture), overlay.py (cursors, Tk), store.py (SQLite), dashboard.html
mcp/        mcp-server.js: stdio MCP bridge to the hub, starts the hub if it's missing. No npm dependencies.
hub/plugins JSON workflows run by roam_run_plugin
skill/      the skill for agents (linked as ~/.gemini/config/skills/freeroam with a junction)
tests/      smoke_mcp.py (end to end) and fixture_form.ps1 (test window)
data/       runtime state, excluded from git: state.db, hub.json (port, pid, token), hub.log
```

## Commands

```powershell
pip install -r requirements.txt
python -m py_compile freeroam/*.py ; node --check mcp/mcp-server.js   # syntax checks
python -m freeroam stop          # REQUIRED after any Python change: the running hub has the old code
python tests/smoke_mcp.py        # end-to-end test; must end with "RESULT: ALL OK"
python -m freeroam demo          # visual check of the cursors
python -m freeroam serve         # hub in the foreground, logging to the terminal
```

`smoke_mcp.py` opens a test window and uses the real keyboard for a moment: tell the user before running it.

## Invariants (don't break them)

1. **The only source of the tool schemas is `freeroam/tools.py` (`TOOLS`).** The bridge reads them from
   `/api/tools`. Don't duplicate them in the JS.
2. **Real input always goes through `desktop.INPUT_LOCK`.** Never call `SendInput` or `SetCursorPos` outside the lock.
   After a click the user's mouse goes back where it was.
3. **An agent's UIA operations run on its worker** (`Registry.run`). The COM objects in `Agent.cache` are valid only
   on that thread.
4. **`roam_type` and `roam_press` don't type if the given window isn't in the foreground.** `_focus_and_point`
   checks it. Don't remove the check: the keys would land in another window.
5. **The user's pause and stop** (`source="user"`, i.e. dashboard or Ctrl+Alt+P) can't be undone over MCP
   (`locked_by_user`).
6. **HTTP security:** every `/api/*` route except `/api/health` needs the token, and every route needs a local `Host`.
   The hub listens only on 127.0.0.1 with `SO_EXCLUSIVEADDRUSE`. Don't add CORS, don't listen on 0.0.0.0.
7. **The overlay must never take focus or clicks** (`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`). Tk only on the main
   thread.
8. **Everything is in English:** code, comments, user-facing text, tool messages, docs and commit messages.
9. The `mcp/mcp-server.js` path is registered in users' MCP configurations: **don't move it**. `skill/` also has a
   junction pointing at it.

## Checklist before committing

- [ ] Syntax checks pass
- [ ] `python -m freeroam stop`, then `python tests/smoke_mcp.py` gives `ALL OK`
- [ ] New or changed tools documented in `skill/references/tools.md` (and in `skill/SKILL.md` if the workflow changes)
- [ ] New commands, files or settings documented in `docs/` and `README.md`
- [ ] A line added to `CHANGELOG.md`
- [ ] No file from `data/` in the commit (it holds the token)
