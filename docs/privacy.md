# Activity logging and privacy (GDPR)

FreeRoam records **what the agents do** in a local SQLite journal (`data/state.db`) so you can follow and audit
the activity on your desktop. The design follows the GDPR principles of **data minimisation, storage limitation,
integrity, accountability and the rights of the data subject**. This page explains what is stored, what is not,
and how to exercise the rights. It is an engineering description, not legal advice.

## What is logged

| Event | Stored by default (`minimal`) |
| --- | --- |
| Agent join, control (pause/resume/stop/remove/rename/colour), killswitch, hotkeys, hub start/stop | agent name, action, source (`user`/`mcp`) |
| `roam_click`, `roam_scroll` | coordinates, button |
| `roam_move`, `roam_ui_action` | coordinates, action, **element name redacted** (only its length), method (`uia`/`coordinates`) |
| `roam_type` | only the **length** of the text — never the text itself |
| `roam_press` | the key combination (a short token such as `ctrl+c`) |
| `roam_say` | **redacted** (only the length of the bubble text) |
| `roam_open` | target reduced to a type: URL scheme + host, known folder/app name, or `local_path` / `folder` (the user name and path disappear) |
| `roam_run_plugin` | plugin id and the **parameter names** only, never their values |
| `roam_screenshot` | the captured rectangle, no pixels |
| Errors | tool name; the error message is redacted to its length |
| Privacy operations | anonymous erasure receipts (a hash of the agent name), purge results, export events |

Not stored at all: screenshots, UIA trees, clipboard, typed text, speech bubble text, file paths inside the user
profile, plugin values. With `FREEROAM_LOG_DETAIL=full` the raw details are kept instead (useful for local
debugging; treat the database as personal data then).

## Integrity: tamper-evident hash chain

Every journal row stores `prev_hash` (the hash of the previous row, or an anchor) and `hash` = SHA-256 of
`[id, ts, agent, kind, detail, prev_hash]`. `python -m freeroam audit` recomputes the chain and reports
`ok: true, checked: N, head: <hash>`. Deleting or editing a row by hand breaks the chain (`bad_id` is reported).
Retention purges and erasures keep the chain verifiable: deleting a prefix moves the anchor to the last removed
row's hash, and an agent erasure re-seals the remaining rows from the anchor.

## Storage limitation: retention

- Default retention: **30 days** (`FREEROAM_RETENTION_DAYS`, `0` disables automatic deletion and keeps rows until
  erased manually or pushed out by the 5000-row cap).
- Expired rows are purged automatically at most once per hour (and on startup). A `retention_purge` event with the
  count is logged.
- Manual purge: `python -m freeroam purge --days 7` or the dashboard button.

## Rights of the data subject

| Right | How |
| --- | --- |
| Access / portability (art. 15, 20) | `python -m freeroam export --out export.json`, dashboard **Export data (JSON)**, `GET /api/privacy/export`. The export contains agents, every journal row with its hashes, retention settings and the audit result. |
| Erasure (art. 17) | `python -m freeroam erase --agent NAME --yes` or `python -m freeroam erase --yes` for everything; dashboard **Erase one agent / Erase everything**; `POST /api/privacy/erase {"confirm": true, "agent": "NAME"}` (`agent` omitted or `*` = all). |
| Rectification (art. 16) | Journal rows are historical records; set `FREEROAM_LOG_DETAIL=full` to keep full detail, or erase and start over. Agents can be renamed/recoloured from the dashboard. |

Erasure **really deletes**: SQLite runs with `secure_delete=ON`, then the database is `VACUUM`ed and the WAL is
checkpointed and truncated, so the removed text is overwritten in the file, not left in free pages. An anonymous
receipt (`erasure`, with `subject` = first 12 hex chars of SHA-256 of `freeroam:<agent>`) stays in the chain as
proof the request was honoured. Erasing everything leaves only that receipt.

Erasure and purge are **user-only actions**: they are exposed on the token-protected HTTP API, the CLI and the
dashboard, but not as MCP tools, so an agent cannot delete its own audit trail. The MCP agent can still read the
journal with `roam_journal` (already minimised).

## Where the data lives and who is the controller

Everything is in `data/state.db` on this machine (`data/` is git-ignored). The hub listens only on `127.0.0.1`,
requires a per-run token for every `/api/*` route, and makes no outbound network calls. No data leaves the machine
unless you export it yourself: **you are the controller**, the hub is a purely local tool. If you run FreeRoam on
a shared or company machine, tell the people whose desktop is being driven, keep the retention short, and erase
agent data when a worker is retired. Remember that what an agent sees on screen (UIA trees, screenshots) is
processed only by your MCP client's model, not by FreeRoam; the journal stores none of that content.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `FREEROAM_RETENTION_DAYS` | `30` | days before journal rows are purged; `0` = keep |
| `FREEROAM_LOG_DETAIL` | `minimal` | `minimal` = redact free text, elements, paths, params; `full` = keep raw detail |

## API endpoints

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/journal?limit=&agent=` | recent journal rows (same as `roam_journal`) |
| `GET` | `/api/privacy/audit` | verify the hash chain |
| `GET` | `/api/privacy/export` | full JSON export (all rows, hashes, audit) |
| `POST` | `/api/privacy/erase` | `{"confirm": true, "agent"?: "NAME"}`; omit `agent` to erase everything |
| `POST` | `/api/privacy/purge` | `{"days"?: N}`; purge rows older than the retention (or `N` days) |

All of them require `X-FreeRoam-Token` and a local `Host` header, like every other `/api/*` route (except
`/api/health`).
