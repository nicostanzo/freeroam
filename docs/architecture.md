# Architettura (per chi sviluppa)

## Il quadro

```text
Client AI (Antigravity, Claude Code, ...)            Browser (dashboard)
   │ MCP stdio, JSON-RPC a righe                        │ HTTP + token iniettato nella pagina
   ▼                                                    │
mcp/mcp-server.js  (Node, uno per connessione MCP)      │
   │ GET /api/tools, POST /api/call {tool, args, client}│
   ▼                                                    ▼
freeroam/hub.py  ExclusiveHTTPServer su 127.0.0.1:3857, un thread per richiesta
   │
   ├─ tools.call()            dispatch: tool di gestione subito; tool d'azione sul worker dell'agente
   ├─ agents.Registry         agenti, nomi di default per client, pausa globale, controllo
   │    └─ Agent              cursore virtuale (animazione), fumetti, evidenziazioni,
   │                          ThreadPoolExecutor(1) = il worker dell'agente (con UIA inizializzato)
   ├─ desktop                 finestre (win32gui), UIA (uiautomation), SendInput, cattura (mss)
   │    └─ INPUT_LOCK         RLock globale: un solo mouse e una sola tastiera reali
   ├─ overlay.Overlay         Tk sul thread principale, ~60 fps quando qualcosa si muove
   ├─ store.Store             SQLite WAL: agenti e journal
   └─ hotkey_loop             thread con RegisterHotKey(Ctrl+Alt+P) e GetMessage
```

## Le scelte, e perché

| Scelta | Perché |
| --- | --- |
| Un **hub** unico per utente, separato dai client | più client e più conversazioni condividono gli stessi agenti, cursori e lock dell'input; l'hub sopravvive al riavvio del client (come "una Pi per persona" in Pi Roam) |
| **Ponte Node** sottile, logica in Python | il percorso `mcp/mcp-server.js` era già configurato in Antigravity; UIA e pywin32 sono maturi in Python; il ponte non ha dipendenze npm |
| **Un worker thread per agente** | come "un worker per sessione" di Pi Roam: le chiamate di uno stesso agente vanno in ordine, agenti diversi vanno in parallelo. Gli oggetti COM di UIA (gli `id` di `roam_ui_tree`) restano validi perché sono usati sempre dallo stesso thread |
| **Cursori virtuali** disegnati da un overlay | il mouse vero è uno solo; i cursori virtuali permettono di vedere N agenti e di non rubare il puntatore all'utente |
| **INPUT_LOCK** solo per l'input reale | le azioni UIA non ne hanno bisogno; serializzare solo clic e tasti permette il massimo parallelismo senza tasti mischiati |
| Il mouse dell'utente **torna dov'era** dopo un clic | l'utente può continuare a lavorare mentre gli agenti cliccano |
| **Token + controllo Host** | `127.0.0.1` da solo non basta: una pagina web potrebbe fare POST verso localhost (CSRF) o usare il DNS rebinding |
| **SO_EXCLUSIVEADDRUSE** | su Windows `SO_REUSEADDR` permette a un secondo processo di aprire la stessa porta e rubare le richieste (è successo durante lo sviluppo) |
| Il **focus** si prende con un movimento nullo del mouse, non con Alt | il classico trucco del tasto Alt manda le finestre in modalità menu e il primo tasto digitato va perso |

## Il viaggio di una chiamata

Esempio: `roam_ui_action {agent: "A", name: "Salva"}`.

1. Il client scrive `tools/call` su stdin del ponte.
2. Il ponte legge `data/hub.json` (porta e token). Se l'hub non risponde lo avvia con `pythonw -m freeroam serve` e
   aspetta fino a 15 secondi. Poi fa `POST /api/call` con `client: "mcp-<pid>"`.
3. `hub.Handler.do_POST` controlla Host e token, poi chiama `tools.call(hub, name, args, client)`.
4. `Registry.resolve("A", client)` trova o crea l'agente A, con colore e posizione iniziale.
5. `Registry.run(A, h_ui_action, ...)` controlla pausa e stop (`check`), poi mette il lavoro nella coda del worker di
   A e aspetta il risultato, al massimo 120 secondi.
6. Sul worker di A, `h_ui_action` esegue in ordine:
   - `find_control` cerca il controllo;
   - `A.flash(rect)` lo evidenzia;
   - `A.glide(centro)` anima il cursore e aspetta che arrivi;
   - `act_on_control` esegue l'azione con InvokePattern;
   - `A.ripple()` disegna l'onda del clic;
   - `store.log` scrive nel journal.
7. Intanto il thread Tk (`Overlay._tick`) chiama `Registry.render_state()` a ogni frame e ridisegna i cursori.
8. Il risultato torna come `{content: [{type: "text", text: JSON}]}`; gli errori come `isError: true`.

## I file

| File | Contenuto |
| --- | --- |
| `freeroam/__main__.py` | CLI: `serve`, `start`, `status`, `stop`, `demo`, `dashboard` |
| `freeroam/hub.py` | `Hub`, server HTTP (le route sono sotto), `run_demo`, `hotkey_loop`, `serve()` (avvio, porta, overlay) |
| `freeroam/tools.py` | `TOOLS` (gli schemi MCP: unica fonte di verità, il ponte li legge da `/api/tools`), handler `h_*`, `call()` |
| `freeroam/agents.py` | `Agent` (cursore, animazione con easing, fumetti, worker), `Registry` (identità, pausa e stop, `control`, `state`) |
| `freeroam/desktop.py` | primitive Windows: finestre, UIA (`ui_tree`, `find_control`, `act_on_control`), `SendInput` (click, scroll, type, keys), `open_target`, `capture` |
| `freeroam/overlay.py` | finestra Tk trasparente (colore chiave `#010203`, stili WS_EX_TRANSPARENT, LAYERED, TOOLWINDOW, NOACTIVATE, TOPMOST), sprite per agente |
| `freeroam/store.py` | SQLite: tabelle `agents` e `journal` |
| `freeroam/dashboard.html` | dashboard vanilla JS; `__TOKEN__` viene sostituito dall'hub quando serve la pagina |
| `mcp/mcp-server.js` | ponte MCP stdio verso HTTP, con avvio automatico dell'hub |
| `hub/plugins/*.json` | workflow dichiarativi |
| `skill/` | la skill per gli agenti: `SKILL.md` e `references/tools.md` |
| `tests/` | `smoke_mcp.py` (end-to-end attraverso il ponte), `fixture_form.ps1` (finestra WinForms di prova) |

## API HTTP dell'hub

Tutte le route sotto `/api/` tranne `health` vogliono l'header `X-FreeRoam-Token`. Tutte vogliono `Host:
127.0.0.1:<porta>` oppure `localhost:<porta>`.

| Metodo e route | Corpo o query | Risposta |
| --- | --- | --- |
| `GET /api/health` | — | `{ok, version, pid, port, uptime_s}` |
| `GET /` | — | dashboard HTML |
| `GET /api/tools` | — | `{tools: [...]}` (schemi MCP) |
| `POST /api/call` | `{tool, args, client}` | risultato MCP `{content, isError?}` |
| `GET /api/state` | — | `{global_pause, screen, agents}` |
| `GET /api/windows` | — | `{windows}` |
| `GET /api/journal` | `?limit=&agent=` | `[ {id, ts, agent, kind, detail} ]` |
| `GET /api/plugins` | — | `{plugins}` |
| `POST /api/control` | `{action, target, value}` | stato; **source = user**, cioè con i poteri dell'utente |
| `POST /api/demo` | `{agents, seconds}` | `{ok}` |
| `POST /api/shutdown` | `{}` | `{ok}` |

## Lo stato e le regole di pausa

- `Agent.status` vale `active`, `paused` o `stopped`.
- `Agent.locked_by_user` è vero quando la pausa o lo stop vengono dalla dashboard o dalla hotkey. In quel caso
  `roam_control resume` via MCP viene rifiutato.
- `Registry.global_pause` si attiva solo dalla dashboard o dalla hotkey e blocca tutti.
- Al riavvio dell'hub le pause vengono tolte, gli stop restano.
- `Registry.check()` gira prima di ogni tool d'azione e tra un passo e l'altro di `roam_batch`. I tool in `UNGATED`
  (`roam_windows`, `roam_plugins`, `roam_say`) funzionano anche in pausa.
- Un cursore sparisce dopo 15 minuti senza chiamate (`HIDE_AFTER_IDLE`) e ricompare alla chiamata successiva.

Schema SQLite (`store.py`):

```sql
agents(name PK, color, status, created_at, last_seen, actions, x, y)
journal(id PK AUTOINCREMENT, ts, agent, kind, detail JSON)   -- tenute le ultime 5000 righe
```

## Come aggiungere un tool

1. In `freeroam/tools.py` aggiungi lo schema in `TOOLS`. Usa `_obj({...}, required)`, così il parametro `agent` c'è
   in automatico.
2. Scrivi l'handler `def h_nome(a, hub, args)`:
   - imposta `a.doing = "..."` (il testo che compare accanto al cursore);
   - prima di agire muovi il cursore con `a.glide(x, y, speed=hub.registry.speed)`;
   - usa `desktop.INPUT_LOCK` se tocchi mouse o tastiera reali;
   - incrementa `a.actions` e scrivi nel journal con `hub.store.log(a.name, "kind", {...})`;
   - restituisci un dict (diventa JSON) oppure `{"content": [...]}` per immagini.
3. Registralo in `AGENT_HANDLERS`. Se deve funzionare anche in pausa, aggiungilo a `UNGATED`. Se serve nei batch,
   aggiungilo a `BATCH_OPS`.
4. Documentalo in `skill/references/tools.md` (e in `skill/SKILL.md` se cambia il modo di lavorare).
5. Aggiungi un controllo in `tests/smoke_mcp.py` e lancia il test.
6. Riavvia l'hub (`python -m freeroam stop`) e ricarica i server MCP nel client: lo schema dei tool viene letto
   all'avvio della connessione.

## Test

- `python tests/smoke_mcp.py`: end-to-end reale (ponte, hub, UIA, input) su una finestra WinForms di prova. Avvia
  l'hub se serve. **Usa l'hub già in esecuzione**: se hai cambiato codice Python, prima `python -m freeroam stop`.
- `python -m freeroam demo`: verifica visiva dell'overlay.
- `python -m py_compile freeroam/*.py` e `node --check mcp/mcp-server.js`: verifiche sintattiche rapide.

## Rapporto con Pi Roam

[Pi Roam](https://pi.dev/roam) (MIT, `github.com/earendil-works/pi`, `apps/roam`) è un "sistema operativo per agenti".
È un server per persona con workspace, sessioni, ruoli, inviti, interfaccia web, plugin a tre facce
(server/worker/web) ricaricati a caldo, e circa 360.000 righe costruite su Chord e Durable.
**Non controlla il desktop**: i cursori multipli esistono solo nella sua lavagna condivisa. FreeRoam ne prende le idee
e le applica al desktop Windows:

| Pi Roam | FreeRoam |
| --- | --- |
| una Pi (server) per persona, su 127.0.0.1 | un hub per utente, su 127.0.0.1 |
| un worker (processo) per sessione | un worker (thread) per agente |
| store durevole (SQLite) | `data/state.db` (SQLite WAL) |
| presenza e cursori live (canvas) | cursori degli agenti sul desktop vero |
| plugin con apply a caldo | plugin JSON riletti a ogni chiamata |
| token di sign-in e admission sull'Host | token in `hub.json` e controllo Host |
| supervisor che riavvia il server | il ponte riavvia l'hub se non risponde |

## Limiti noti e prossimi passi

**Limiti:**

- È testato su un solo monitor a 96 DPI. Il multi-monitor è previsto dal codice (desktop virtuale) ma non verificato.
- UIA vede poco dentro i contenuti web di Chrome ed Edge e nelle app Electron: lì serve `roam_screenshot` di una
  singola finestra.
- L'overlay Tk non ha antialiasing.
- Non so se Antigravity usa un processo MCP per conversazione o uno solo condiviso. Per questo l'identità passa dal
  parametro `agent` e non dal processo.

**Idee per dopo:**

- un'icona nell'area di notifica (tray);
- registrare e riprodurre le sessioni;
- un'opzione per escludere l'overlay dagli screenshot (`SetWindowDisplayAffinity`);
- leggere il contenuto web tramite CDP;
- plugin Python con ricaricamento a caldo, come le "facce" di Pi Roam.
