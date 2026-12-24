# AGENTS.md: guida per le AI che lavorano su questo repository

FreeRoam è un hub locale per Windows. Più agenti AI (Antigravity, Claude Code, qualsiasi client MCP) lavorano sul
desktop insieme, ognuno con il proprio cursore colorato disegnato da un overlay trasparente. Non ci sono chiavi API
esterne: l'hub non chiama nessun modello.

- **Usare FreeRoam come agente** (non modificarlo): leggi `skill/SKILL.md`.
- **Installarlo:** `docs/setup.md`.
- **Uso quotidiano:** `docs/usage.md`.
- **Come è fatto dentro:** `docs/architecture.md`. Leggilo prima di modificare il codice.

## Mappa

```text
freeroam/   hub Python: hub.py (HTTP + avvio), tools.py (schemi e handler MCP), agents.py (agenti e worker),
            desktop.py (UIA, SendInput, cattura), overlay.py (cursori, Tk), store.py (SQLite), dashboard.html
mcp/        mcp-server.js: ponte MCP stdio verso l'hub, che avvia l'hub se manca. Niente dipendenze npm.
hub/plugins workflow JSON eseguiti da roam_run_plugin
skill/      la skill per gli agenti (collegata in ~/.gemini/config/skills/freeroam con una junction)
tests/      smoke_mcp.py (end-to-end) e fixture_form.ps1 (finestra di prova)
data/       stato runtime, escluso da git: state.db, hub.json (porta, pid, token), hub.log
```

## Comandi

```powershell
pip install -r requirements.txt
python -m py_compile freeroam/*.py ; node --check mcp/mcp-server.js   # verifiche sintattiche
python -m freeroam stop          # OBBLIGATORIO dopo ogni modifica Python: l'hub in esecuzione ha il codice vecchio
python tests/smoke_mcp.py        # test end-to-end; deve finire con "RISULTATO: TUTTO OK"
python -m freeroam demo          # verifica visiva dei cursori
python -m freeroam serve         # hub in primo piano, con log a terminale
```

`smoke_mcp.py` apre una finestra di prova e usa la tastiera reale per un momento: avvisa l'utente prima di lanciarlo.

## Invarianti (non romperle)

1. **L'unica fonte degli schemi dei tool è `freeroam/tools.py` (`TOOLS`).** Il ponte li legge da `/api/tools`.
   Non duplicarli nel JS.
2. **L'input reale passa sempre da `desktop.INPUT_LOCK`.** Mai `SendInput` o `SetCursorPos` fuori dal lock. Dopo un
   clic il mouse dell'utente torna dov'era.
3. **Le operazioni UIA di un agente girano sul suo worker** (`Registry.run`). Gli oggetti COM in `Agent.cache` sono
   validi solo su quel thread.
4. **`roam_type` e `roam_press` non scrivono se la finestra indicata non è in primo piano.** Lo controlla
   `_focus_and_point`. Non togliere il controllo: i tasti finirebbero in un'altra finestra.
5. **Pausa e stop dell'utente** (`source="user"`, cioè dashboard o Ctrl+Alt+P) non si annullano via MCP
   (`locked_by_user`).
6. **Sicurezza HTTP:** tutte le route `/api/*` tranne `/api/health` vogliono il token, e tutte vogliono un `Host`
   locale. L'hub ascolta solo su 127.0.0.1 con `SO_EXCLUSIVEADDRUSE`. Non aggiungere CORS, non ascoltare su 0.0.0.0.
7. **L'overlay non deve mai prendere focus o clic** (`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`). Tk solo sul thread
   principale.
8. I testi per l'utente e i messaggi d'errore dei tool sono **in italiano**; commenti e identificatori in inglese.
9. Il percorso `mcp/mcp-server.js` è registrato nella configurazione MCP degli utenti: **non spostarlo**. Anche
   `skill/` ha una junction che punta lì.

## Checklist prima del commit

- [ ] Verifiche sintattiche ok
- [ ] `python -m freeroam stop`, poi `python tests/smoke_mcp.py` con `TUTTO OK`
- [ ] Tool nuovi o cambiati documentati in `skill/references/tools.md` (e in `skill/SKILL.md` se cambia il flusso)
- [ ] Comandi, file o configurazioni nuove documentati in `docs/` e `README.md`
- [ ] Riga aggiunta in `CHANGELOG.md`
- [ ] Nessun file di `data/` nel commit (contiene il token)
