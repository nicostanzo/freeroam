# FreeRoam

Hub locale per Windows in cui **più agenti lavorano sul desktop insieme, ognuno con il proprio cursore colorato
sullo schermo**. Gli agenti sono quelli di **Antigravity** (o di qualsiasi client MCP): nessuna chiave API esterna,
nessun modello collegato all'hub.

L'idea viene da [Pi Roam](https://pi.dev/roam): un server per persona sulla propria macchina, un worker per sessione,
uno stato durevole, una dashboard live e i plugin. Qui è applicata al desktop Windows.

```text
Antigravity (uno o più agenti)
   │  MCP stdio
   ▼
mcp/mcp-server.js        ponte: inoltra i tool all'hub e lo avvia se non è attivo
   │  HTTP 127.0.0.1:3857 (token + controllo Host)
   ▼
python -m freeroam       hub: un processo per utente
   ├─ agenti             un thread worker per agente (UIA in parallelo), stato pausa/stop
   ├─ overlay            finestra trasparente, sempre in primo piano, che lascia passare i clic: disegna i cursori
   ├─ desktop            UIA (pywin32 + uiautomation), SendInput, cattura per finestra
   ├─ input lock         mouse e tastiera reali serializzati tra gli agenti; il mouse dell'utente torna dov'era
   ├─ journal            SQLite (data/state.db): agenti e azioni
   └─ dashboard          http://127.0.0.1:3857: mappa live dei cursori, agenti, journal, pausa
```

## Come funziona il parallelismo

- **Cursori virtuali**: ogni agente ha il suo cursore, disegnato dall'overlay. Si muovono tutti insieme e non
  toccano il mouse vero.
- **Azioni UIA** (`invoke`, `set_value`, `focus`): non usano il mouse reale, quindi più agenti agiscono davvero in
  parallelo, anche su finestre diverse.
- **Input reale** (clic, digitazione, scorrimento): passa da un lock unico, così due agenti non mischiano mai i propri
  tasti. Dopo un clic il mouse dell'utente torna dov'era.

## Documentazione

| Per chi | Leggi |
| --- | --- |
| Chi installa (Antigravity, Claude Code, Cursor, VS Code, Gemini CLI, Codex…) | [docs/setup.md](docs/setup.md): passo passo |
| Chi lo usa ogni giorno | [docs/usage.md](docs/usage.md): comandi, dashboard, prompt, plugin |
| Un agente AI che usa i tool | [skill/SKILL.md](skill/SKILL.md) e [skill/references/tools.md](skill/references/tools.md) |
| Chi modifica il codice (persona o AI) | [AGENTS.md](AGENTS.md) e [docs/architecture.md](docs/architecture.md) |
| Cosa è cambiato | [CHANGELOG.md](CHANGELOG.md) |

## Setup rapido (Antigravity)

```powershell
git clone https://github.com/nicostanzo/freeroam.git D:\freeroam
pip install -r D:\freeroam\requirements.txt
New-Item -ItemType Junction -Path "$env:USERPROFILE\.gemini\config\skills\freeroam" -Target "D:\freeroam\skill"
```

Poi aggiungi il server in `%USERPROFILE%\.gemini\config\mcp_config.json` e ricarica i server MCP:

```json
"freeroam": { "command": "C:\\Program Files\\nodejs\\node.exe", "args": ["D:\\freeroam\\mcp\\mcp-server.js"] }
```

Servono Python 3.10 o superiore e Node 18 o superiore. L'hub parte da solo alla prima chiamata. I dettagli, gli altri
client e la risoluzione dei problemi sono in [docs/setup.md](docs/setup.md).

## Uso

```powershell
python -m freeroam start       # hub in background (il ponte MCP lo avvia anche da solo)
python -m freeroam dashboard   # apre la dashboard
python -m freeroam demo        # 3 agenti simulati sulle finestre vere (solo hover, nessun clic)
python -m freeroam status
python -m freeroam stop
python -m freeroam serve --speed 0.6   # in primo piano, animazioni più veloci
```

- **Ctrl+Alt+P** mette in pausa o riprende tutti gli agenti (freno d'emergenza).
- Da Antigravity puoi dire per esempio: *"Entra come Gemini-Ricerca e apri le impostazioni di rete"*, oppure
  *"Mostrami gli agenti attivi"*, o ancora *"Metti in pausa Gemini-Mail"*.
- Test end-to-end: `python tests/smoke_mcp.py` apre una finestra di prova e due agenti ci lavorano in parallelo.

## Tool MCP

| Tool | Cosa fa |
| --- | --- |
| `roam_join` | entra come agente (nome e colore) e ottiene il proprio cursore |
| `roam_windows`, `roam_ui_tree` | osservazione senza pixel (finestre, albero UIA con id) |
| `roam_ui_action` | `invoke` / `set_value` / `focus` / `click` / `hover` per id o nome |
| `roam_move`, `roam_say` | indica un punto, mostra un fumetto accanto al cursore |
| `roam_click`, `roam_type`, `roam_press`, `roam_scroll` | input reale serializzato |
| `roam_open` | cartelle note, file, URL, app |
| `roam_batch`, `roam_plugins`, `roam_run_plugin` | più passi in un round-trip; workflow JSON in `hub/plugins` con `{{parametri}}` |
| `roam_screenshot` | solo come fallback, preferibilmente di una sola finestra |
| `roam_agents`, `roam_control`, `roam_journal` | gestione: elenco, pausa, ripresa, stop, rimozione, rinomina, colore, storico |

## Struttura

```text
freeroam/        hub Python: hub.py (API + dashboard), agents.py, overlay.py, desktop.py, tools.py, store.py
mcp/             mcp-server.js (ponte stdio verso l'hub)
hub/plugins/     workflow JSON
skill/           la skill per gli agenti: SKILL.md e references/tools.md
docs/            setup.md, usage.md, architecture.md
tests/           smoke test end-to-end e finestra di prova
data/            stato locale (gitignored): state.db, hub.json (porta e token), hub.log
```
