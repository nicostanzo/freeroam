# Architecture (for developers)

## The big picture

```text
AI client (Antigravity, Claude Code, ...)            Browser (dashboard)
   │ MCP stdio, line-delimited JSON-RPC                 │ HTTP + token injected into the page
   ▼                                                    │
mcp/mcp-server.js  (Node, one per MCP connection)       │
   │ GET /api/tools, POST /api/call {tool, args, client}│
   ▼                                                    ▼
freeroam/hub.py  ExclusiveHTTPServer on 127.0.0.1:3857, one thread per request
   │
   ├─ tools.call()            dispatch: management tools right away; action tools on the agent's worker
   ├─ agents.Registry         agents, default names per client, global pause, control
   │    └─ Agent              virtual cursor (animation), speech bubbles, highlights,
   │                          ThreadPoolExecutor(1) = the agent's worker (with UIA initialized)
   ├─ desktop                 windows (win32gui), UIA (uiautomation), SendInput, capture (mss)
   │    └─ INPUT_LOCK         global RLock: one real mouse and one real keyboard
   ├─ overlay.Overlay         Tk on the main thread, ~60 fps while something moves
   ├─ store.Store             SQLite WAL: agents and journal
   └─ hotkey_loop             thread with RegisterHotKey(Ctrl+Alt+P) and GetMessage
```

## The choices, and why

| Choice | Why |
| --- | --- |
| One **hub** per user, separate from the clients | several clients and conversations share the same agents, cursors and input lock; the hub survives a client restart (like "one Pi per person" in Pi Roam) |
| A thin **Node bridge**, logic in Python | the `mcp/mcp-server.js` path was already configured in Antigravity; UIA and pywin32 are mature in Python; the bridge has no npm dependencies |
| **One worker thread per agent** | like Pi Roam's "one worker per session": one agent's calls run in order, different agents run in parallel. UIA COM objects (the `id`s from `roam_ui_tree`) stay valid because the same thread always uses them |
| **Virtual cursors** drawn by an overlay | there's only one real mouse; virtual cursors let you see N agents without stealing the user's pointer |
| **INPUT_LOCK** for real input only | UIA actions don't need it; serializing only clicks and keys gives the most parallelism without mixed-up keystrokes |
| The user's mouse **goes back where it was** after a click | the user can keep working while agents click |
| **Token + Host check** | `127.0.0.1` alone isn't enough: a web page could POST to localhost (CSRF) or use DNS rebinding |
| **SO_EXCLUSIVEADDRUSE** | on Windows `SO_REUSEADDR` lets a second process open the same port and steal requests (this happened during development) |
| **Focus** is taken with a zero mouse move, not with Alt | the classic Alt-key trick puts windows in menu mode and the first typed key is lost |

## The journey of one call

Example: `roam_ui_action {agent: "A", name: "Save"}`.

1. The client writes `tools/call` to the bridge's stdin.
2. The bridge reads `data/hub.json` (port and token). If the hub doesn't answer, it starts it with
   `pythonw -m freeroam serve` and waits up to 15 seconds. Then it sends `POST /api/call` with `client: "mcp-<pid>"`.
3. `hub.Handler.do_POST` checks Host and token, then calls `tools.call(hub, name, args, client)`.
4. `Registry.resolve("A", client)` finds or creates agent A, with a color and a starting position.
5. `Registry.run(A, h_ui_action, ...)` checks pause and stop (`check`), then queues the work on A's worker and waits
   for the result, at most 120 seconds.
6. On A's worker, `h_ui_action` runs in order:
   - `find_control` looks for the control (native UIA exact-name search first, tree walk as fallback);
   - `A.flash(rect)` highlights it;
   - `A.glide(center)` only starts the cursor animation and returns at once;
   - `act_on_control` performs the action with InvokePattern;
   - `A.ripple()` draws the click ripple;
   - `store.log` writes to the journal.
7. Meanwhile the Tk thread (`Overlay._tick`) calls `Registry.render_state()` every frame and redraws the cursors.
8. The result comes back as `{content: [{type: "text", text: JSON}]}`; errors as `isError: true`.

## The files

| File | Contents |
| --- | --- |
| `freeroam/__main__.py` | CLI: `serve`, `start`, `status`, `stop`, `demo`, `dashboard` |
| `freeroam/hub.py` | `Hub`, the HTTP server (routes below), `run_demo`, `hotkey_loop`, `serve()` (startup, port, overlay) |
| `freeroam/tools.py` | `TOOLS` (the MCP schemas: the single source of truth, the bridge reads them from `/api/tools`), the `h_*` handlers, `call()` |
| `freeroam/agents.py` | `Agent` (cursor, eased animation, speech bubbles, worker), `Registry` (identity, pause and stop, `control`, `state`) |
| `freeroam/desktop.py` | Windows primitives: windows, UIA (`ui_tree`, `find_control`, `act_on_control`), `SendInput` (click, scroll, type, keys), `open_target`, `capture` |
| `freeroam/overlay.py` | transparent Tk window (color key `#010203`, WS_EX_TRANSPARENT, LAYERED, TOOLWINDOW, NOACTIVATE, TOPMOST styles), one sprite per agent |
| `freeroam/store.py` | SQLite: `agents` and `journal` tables |
| `freeroam/dashboard.html` | vanilla JS dashboard; the hub replaces `__TOKEN__` when it serves the page |
| `mcp/mcp-server.js` | stdio MCP to HTTP bridge, with automatic hub startup |
| `hub/plugins/*.json` | declarative workflows |
| `skill/` | the skill for agents: `SKILL.md` and `references/tools.md` |
| `tests/` | `smoke_mcp.py` (end to end through the bridge), `fixture_form.ps1` (WinForms test window) |

## The hub's HTTP API

All routes under `/api/` except `health` need the `X-FreeRoam-Token` header. All routes need `Host:
127.0.0.1:<port>` or `localhost:<port>`.

| Method and route | Body or query | Response |
| --- | --- | --- |
| `GET /api/health` | — | `{ok, version, pid, port, uptime_s}` |
| `GET /` | — | dashboard HTML |
| `GET /api/tools` | — | `{tools: [...]}` (MCP schemas) |
| `POST /api/call` | `{tool, args, client}` | MCP result `{content, isError?}` |
| `GET /api/state` | — | `{global_pause, screen, agents}` |
| `GET /api/windows` | — | `{windows}` |
| `GET /api/journal` | `?limit=&agent=` | `[ {id, ts, agent, kind, detail} ]` (minimised details) |
| `GET` | `/api/privacy/audit` | verify the journal hash chain |
| `GET` | `/api/privacy/export` | full JSON export (agents, journal with hashes, audit) |
| `POST` | `/api/privacy/erase` | `{"confirm": true, "agent"?: "NAME"}` — user-only erasure, re-seals the chain |
| `POST` | `/api/privacy/purge` | `{"days"?: N}` — retention purge, moves the chain anchor |
| `GET /api/plugins` | — | `{plugins}` |
| `POST /api/control` | `{action, target, value}` | state; **source = user**, i.e. with the user's powers. Extra actions: `kill`, `rearm`, `kill_hub` |
| `POST /api/demo` | `{agents, seconds}` | `{ok}` |
| `POST /api/shutdown` | `{}` | `{ok}` |

## State and the pause rules

- `Agent.status` is `active`, `paused` or `stopped`.
- `Agent.locked_by_user` is true when the pause or stop came from the dashboard or the hotkey. Then
  `roam_control resume` over MCP is refused.
- `Registry.global_pause` is only set from the dashboard or the hotkey, and blocks everyone.
- `Registry.killed` is the killswitch. Set by `control("kill", ..., source="user")` (dashboard, Ctrl+Alt+K) and
  cleared only by `control("rearm", ..., source="user")` (dashboard). It is stored in the `meta` table (`killed=1`),
  so it survives a hub restart; when the hub restarts, pauses are cleared and stops are kept.
- While `killed` is true: `Registry.check()` refuses everything; `tools.call()` refuses every tool except
  `roam_agents` and `roam_journal`; `roam_control` can neither resume nor rearm; `desktop.STOP` is set so
  the real-input primitives (`click`, `scroll`, `type_text`, `send_keys`) bail out mid-action;
  `h_wait` and `h_wait_for` check the state while sleeping.
- Performance: the virtual cursor animation never blocks an action (`glide` returns immediately, capped at
  0.35 s, scaled by `--speed`); `roam_ui_tree` fetches children with one `FindAllBuildCache` COM call per node
  (falling back to `GetChildren` when a provider doesn't support it), `find_control` tries a native exact-name
  UIA search before walking the tree; the journal keeps the chain head in memory and checks retention at most
  once a minute; `capture` reuses one `mss` instance per worker thread; `roam_wait_for` polls server-side.
- Hard kill: `Hub.kill_process()` logs `hub_kill`, persists the agents, removes `hub.json` and calls `os._exit(0)`.
  `/api/control {action: "kill_hub"}` and Ctrl+Alt+Shift+K engage the killswitch and schedule it 0.2 s later.
- `Registry.check()` runs before every action tool and between the steps of `roam_batch`. The tools in `UNGATED`
  (`roam_windows`, `roam_plugins`, `roam_say`) also work while paused.
- A cursor disappears after 15 minutes without calls (`HIDE_AFTER_IDLE`) and comes back on the next call.
- An agent that never called `roam_join` gets a default name per MCP client: `Agent-1`, `Agent-2`…

SQLite schema (`store.py`):

```sql
agents(name PK, color, status, created_at, last_seen, actions, x, y)
journal(id PK AUTOINCREMENT, ts, agent, kind, detail JSON,  -- the latest 5000 rows are kept;
        prev_hash, hash)                                     -- SHA-256 hash chain, private schema 2
meta(key PK, value)                                          -- killed=1 while the killswitch is engaged,
                                                             -- audit_anchor, last_purge_ts, privacy_schema
```

See [privacy.md](privacy.md) for minimisation, retention, hash chain, export and erasure (`Store.export_data`,
`Store.erase`, `Store.verify_chain`, `Store.purge_old`). Erasure and purge are exposed on the token-protected HTTP
API but **not** as MCP tools: only the user can delete the audit trail. The database runs with
`secure_delete=ON`; erasure and the legacy migration run `VACUUM` and truncate the WAL so removed text is gone
from disk.

## How to add a tool

1. In `freeroam/tools.py`, add the schema to `TOOLS`. Use `_obj({...}, required)` so the `agent` parameter is added
   automatically.
2. Write the handler `def h_name(a, hub, args)`:
   - set `a.doing = "..."` (the text shown next to the cursor);
   - before acting, move the cursor with `a.glide(x, y, speed=hub.registry.speed)` (it returns at once; never waits);
   - use `desktop.INPUT_LOCK` if you touch the real mouse or keyboard;
   - increment `a.actions` and write to the journal with `hub.store.log(a.name, "kind", {...})`;
   - return a dict (it becomes JSON) or `{"content": [...]}` for images.
3. Register it in `AGENT_HANDLERS`. If it must work while paused, add it to `UNGATED`. If it's needed in batches, add
   it to `BATCH_OPS`.
4. Document it in `skill/references/tools.md` (and in `skill/SKILL.md` if it changes how agents work).
5. Add a check to `tests/smoke_mcp.py` and run the test.
6. Restart the hub (`python -m freeroam stop`) and reload the MCP servers in the client: the tool schemas are read
   when the connection starts.

## Tests

- `python tests/smoke_mcp.py`: real end-to-end test (bridge, hub, UIA, input) on a WinForms test window. It starts
  the hub if needed. **It uses the hub that is already running**: if you changed Python code, run
  `python -m freeroam stop` first.
- `python -m freeroam demo`: visual check of the overlay.
- `python -m py_compile freeroam/*.py` and `node --check mcp/mcp-server.js`: quick syntax checks.

## Relation to Pi Roam

[Pi Roam](https://pi.dev/roam) (MIT, `github.com/earendil-works/pi`, `apps/roam`) is an "operating system for
agents". It's a server per person with workspaces, sessions, roles, invites, a web UI, three-faceted plugins
(server/worker/web) hot-reloaded live, and about 360,000 lines built on Chord and Durable.
**It doesn't control the desktop**: multiple cursors only exist in its shared canvas. FreeRoam takes its ideas and
applies them to the Windows desktop:

| Pi Roam | FreeRoam |
| --- | --- |
| one Pi (server) per person, on 127.0.0.1 | one hub per user, on 127.0.0.1 |
| one worker (process) per session | one worker (thread) per agent |
| durable store (SQLite) | `data/state.db` (SQLite WAL) |
| live presence and cursors (canvas) | the agents' cursors on the real desktop |
| plugins with live apply | JSON plugins read again on every call |
| sign-in tokens and Host admission | token in `hub.json` and Host check |
| a supervisor that restarts the server | the bridge restarts the hub if it doesn't answer |

## Known limits and next steps

**Limits:**

- Tested on a single monitor at 96 DPI. Multi-monitor is handled in the code (virtual desktop) but not verified.
- UIA sees little inside the web content of Chrome and Edge and inside Electron apps: there you need
  `roam_screenshot` of a single window.
- The Tk overlay has no antialiasing.
- It's unknown whether Antigravity uses one MCP process per conversation or a shared one. That's why identity comes
  from the `agent` parameter and not from the process.

**Ideas for later:**

- a system tray icon;
- recording and replaying sessions;
- an option to exclude the overlay from screenshots (`SetWindowDisplayAffinity`);
- reading web content through CDP;
- Python plugins with hot reload, like Pi Roam's facets.
