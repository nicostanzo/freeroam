# Changelog

## Unreleased

- Dashboard: new **Stop all** button (user-only stop of every agent, with confirmation; disabled while the
  killswitch is engaged). Stopped agents can be resumed only by the user.
- Privacy-minded activity logging (GDPR): journal rows are hash-chained (SHA-256, `prev_hash`/`hash`),
  minimised by default (`FREEROAM_LOG_DETAIL=minimal`: typed text, bubbles, element names, plugin values, errors
  and user paths are redacted to lengths/types; legacy rows are migrated once), purged after 30 days
  (`FREEROAM_RETENTION_DAYS`, `0` = keep). New user-only rights: `python -m freeroam audit|export|erase|purge`
  and `/api/privacy/{audit,export,erase,purge}`, plus a "Privacy & data" dashboard card; erasure uses
  `secure_delete` + `VACUUM` and leaves only an anonymous receipt. Details in `docs/privacy.md`, unit tests in
  `tests/test_privacy.py`.
- Killswitch (user-only): Ctrl+Alt+K or the dashboard freezes every agent immediately and interrupts in-flight
  actions (glide, wait, click/scroll/typing primitives); every tool except `roam_agents` and `roam_journal` is
  refused, MCP cannot rearm it, and the state survives restarts in the new `meta` table. Ctrl+Alt+Shift+K or
  "Kill hub now" also terminates the hub process immediately. Only "Rearm" from the dashboard clears it.
- Everything translated to English: docs, skill, tool descriptions and messages, dashboard, overlay, CLI, tests.
- Default agent names are now `Agent-1`, `Agent-2`… (they were `Agente-N`).
- The `nota-veloce` plugin is now `quick-note`, with the Notepad window title as a `window` parameter (it depends on
  the Windows language).
- `open` folder aliases: English names only (`documents`, `pictures`, `music`, `videos`…).
- `CLAUDE.local.md` is git-ignored.

## 0.2.0 (2026-12-24)

Rewrite as a multi-agent hub inspired by Pi Roam.

- New Python hub `freeroam/`: one worker thread per agent, a transparent overlay with one colored cursor per agent
  (name, speech bubbles, highlights, click ripples), a live dashboard, a SQLite journal.
- 18 MCP tools `roam_*`: identity (`roam_join`), UIA observation, semantic actions, serialized real input, batches,
  JSON plugins with parameters, agent management (`roam_agents`, `roam_control`, `roam_journal`).
- `mcp/mcp-server.js` becomes a thin bridge to the hub and starts it automatically. The same path works with the
  existing MCP configuration.
- Security: token and `Host` check against CSRF and DNS rebinding; exclusive port (`SO_EXCLUSIVEADDRUSE`).
- Emergency brake Ctrl+Alt+P. The user's pause and stop can't be undone over MCP.
- No longer depends on OpenSky: the local `vendor/opensky` folder was deleted and its references removed from
  `.gitignore` and the workspace.
- Removed `hub/roam_hub.py` and `mcp/uia_helper.py`, replaced by the `freeroam/` package.
- Documentation: `docs/setup.md`, `docs/usage.md`, `docs/architecture.md`, `AGENTS.md`, `skill/references/tools.md`.
- End-to-end test `tests/smoke_mcp.py`.

## 0.1.0

`opensky_*` MCP server with a UIA helper and a demo dashboard.
