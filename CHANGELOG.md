# Changelog

## 0.2.0 (2026-12-24)

Riscrittura come hub multi-agente ispirato a Pi Roam.

- Nuovo hub Python `freeroam/`: un worker thread per agente, overlay trasparente con un cursore colorato per
  agente (nome, fumetti, evidenziazioni, onde di clic), dashboard live, journal SQLite.
- 18 tool MCP `roam_*`: identità (`roam_join`), osservazione UIA, azioni semantiche, input reale serializzato,
  batch, plugin JSON con parametri, gestione degli agenti (`roam_agents`, `roam_control`, `roam_journal`).
- `mcp/mcp-server.js` diventa un ponte sottile verso l'hub e lo avvia da solo. Lo stesso percorso funziona con la
  configurazione MCP esistente.
- Sicurezza: token e controllo `Host` contro CSRF e DNS rebinding; porta esclusiva (`SO_EXCLUSIVEADDRUSE`).
- Freno d'emergenza Ctrl+Alt+P. Pausa e stop dell'utente non si annullano via MCP.
- Non dipende più da OpenSky: la cartella locale `vendor/opensky` è stata cancellata e i suoi riferimenti tolti da
  `.gitignore` e dal workspace.
- Rimossi `hub/roam_hub.py` e `mcp/uia_helper.py`, sostituiti dal pacchetto `freeroam/`.
- Documentazione: `docs/setup.md`, `docs/usage.md`, `docs/architecture.md`, `AGENTS.md`,
  `skill/references/tools.md`.
- Test end-to-end `tests/smoke_mcp.py`.

## 0.1.0

Server MCP `opensky_*` con helper UIA e una dashboard dimostrativa.
