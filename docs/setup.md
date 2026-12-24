# Installazione passo passo

Questa guida porta da zero a "un agente AI muove il suo cursore sul mio desktop". Gli esempi usano `D:\freeroam`
come cartella del progetto: se lo metti altrove, sostituisci il percorso ovunque.

## 0. Cosa serve

| Requisito | Versione | Verifica |
| --- | --- | --- |
| Windows | 10 o 11 | — |
| Python | 3.10 o superiore (testato con 3.11) | `python --version` |
| Node.js | 18 o superiore (per il ponte MCP) | `node --version` |
| Git | qualsiasi | `git --version` |
| Un client AI con supporto MCP | Antigravity, Claude Code, Cursor… | — |

Non servono chiavi API: FreeRoam non chiama nessun modello. L'intelligenza è quella dell'agente del tuo client.

## 1. Scarica il progetto

```powershell
git clone https://github.com/nicostanzo/freeroam.git D:\freeroam
cd D:\freeroam
```

## 2. Installa le dipendenze Python

```powershell
pip install -r requirements.txt
```

## 3. Verifica senza nessuna AI

```powershell
python -m freeroam demo          # avvia l'hub e 3 agenti simulati per 40 secondi
python -m freeroam dashboard     # apre http://127.0.0.1:3857
```

**Cosa devi vedere:** tre cursori colorati (Demo-1, Demo-2, Demo-3) che si spostano tra i pulsanti delle finestre
aperte, con il proprio nome, dei fumetti e un riquadro tratteggiato sull'elemento che guardano. La demo non clicca e
non scrive niente.

Test completo, opzionale:

```powershell
python tests\smoke_mcp.py
```

Il test apre una finestra di prova "FreeRoam Test", ci fa lavorare due agenti attraverso il ponte MCP (come farebbe un
client AI) e alla fine la chiude. Usa la tastiera reale una volta, quindi non toccare tastiera e mouse per circa 15
secondi. Deve finire con `RISULTATO: TUTTO OK`.

## 4. Collega Antigravity

### 4.1 Server MCP

Apri `%USERPROFILE%\.gemini\config\mcp_config.json`. Dall'app ci arrivi anche da **… (Additional Options) → MCP
Servers**. Aggiungi `freeroam` dentro `mcpServers`, lasciando com'è il resto del file:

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

Note:

- Nel JSON i backslash vanno raddoppiati.
- Se `node` è nel PATH, `"command": "node"` va bene lo stesso.
- Non serve avviare l'hub a mano: lo avvia il ponte MCP alla prima connessione.

### 4.2 Skill

La skill insegna all'agente come usare i tool. Collega la cartella `skill` del progetto alle skill globali di
Antigravity con una junction, che non richiede diritti di amministratore e si aggiorna da sola a ogni `git pull`:

```powershell
New-Item -ItemType Junction -Path "$env:USERPROFILE\.gemini\config\skills\freeroam" -Target "D:\freeroam\skill"
```

### 4.3 Ricarica e controlla

1. Riavvia Antigravity, oppure ricarica i server MCP da **… → MCP Servers**.
2. Nell'elenco dei server, **freeroam** deve avere **18 tool**, tutti con il prefisso `roam_`.
3. Scrivi a un agente:

   > Entra in FreeRoam come "Gemini-Prova", dimmi quali finestre sono aperte e indica col tuo cursore il pulsante
   > di chiusura della finestra di Antigravity.

   L'agente chiama `roam_join`, poi `roam_windows`, `roam_ui_tree` e `roam_ui_action` con `action: "hover"`. Sullo
   schermo compare il suo cursore che vola sul pulsante.

### 4.4 Più agenti insieme

- **Swarm di Antigravity:** con la skill `swarm` ogni worker è un agente in una conversazione separata. Chiedi al
  coordinatore: *"Ogni worker entri in FreeRoam con il proprio nome di worker"*. Ogni worker avrà il suo cursore.
- **Conversazioni separate:** apri più conversazioni o agenti e dai a ciascuno un nome diverso, per esempio
  *"Sei Gemini-Mail"* e *"Sei Gemini-Calendario"*.
- **Gestione:** da qualsiasi conversazione puoi chiedere *"Mostrami gli agenti FreeRoam"*, *"Metti in pausa
  Gemini-Mail"* o *"Ferma tutti gli agenti"*. In alternativa usa la dashboard. **Ctrl+Alt+P** mette in pausa tutti,
  sempre.

## 5. Altri client AI

Il server è sempre lo stesso: comando `node` con argomento `D:\freeroam\mcp\mcp-server.js`, trasporto stdio.

**Cosa è stato verificato:**

- Il ponte è testato con un client MCP stdio (`tests/smoke_mcp.py`).
- La configurazione di Antigravity è quella del punto 4.
- Per gli altri client i formati qui sotto sono quelli della loro documentazione: se un client cambia formato, vale
  la sua documentazione.

Per far conoscere le regole di FreeRoam all'agente:

- Se il client supporta le Agent Skills, collega la cartella `skill` come al punto 4.2.
- Altrimenti incolla il contenuto di `skill/SKILL.md` nelle regole o nelle istruzioni personalizzate del client.
- Il server manda comunque all'avvio un riassunto delle regole (il campo `instructions` del protocollo MCP).

### Claude Code

```powershell
claude mcp add --scope user freeroam -- node D:\freeroam\mcp\mcp-server.js
New-Item -ItemType Junction -Path "$env:USERPROFILE\.claude\skills\freeroam" -Target "D:\freeroam\skill"
```

Controlla con `claude mcp list`, oppure con `/mcp` dentro una sessione.

### Claude Desktop

In `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{ "mcpServers": { "freeroam": { "command": "node", "args": ["D:\\freeroam\\mcp\\mcp-server.js"] } } }
```

Poi riavvia Claude Desktop e incolla `skill/SKILL.md` nelle istruzioni di un progetto.

### Gemini CLI

In `%USERPROFILE%\.gemini\settings.json` (non è lo stesso file di Antigravity):

```json
{ "mcpServers": { "freeroam": { "command": "node", "args": ["D:\\freeroam\\mcp\\mcp-server.js"] } } }
```

Per le regole aggiungi il contenuto di `skill/SKILL.md` a `GEMINI.md`.

### Cursor

In `%USERPROFILE%\.cursor\mcp.json` (globale) oppure in `.cursor\mcp.json` del progetto:

```json
{ "mcpServers": { "freeroam": { "command": "node", "args": ["D:\\freeroam\\mcp\\mcp-server.js"] } } }
```

Per le regole copia `skill/SKILL.md` in una regola di Cursor (`.cursor/rules/`).

### VS Code (GitHub Copilot, modalità agente)

In `.vscode\mcp.json` del progetto, oppure con il comando **MCP: Add Server**:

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

In `%USERPROFILE%\.codeium\windsurf\mcp_config.json`, stesso formato `mcpServers` di Cursor.

### Qualsiasi altro client MCP

Basta che supporti i server stdio: avvia `node D:\freeroam\mcp\mcp-server.js` e parla JSON-RPC su stdin e stdout.
Un esempio completo in Python è in `tests/smoke_mcp.py`, classe `Bridge`.

## 6. Variabili d'ambiente (facoltative)

Si mettono nel blocco `env` del server MCP oppure nella shell:

| Variabile | Default | A cosa serve |
| --- | --- | --- |
| `FREEROAM_PYTHON` | `pythonw`, poi `python` | interprete con cui il ponte avvia l'hub, se Python non è nel PATH del client |
| `FREEROAM_PORT` | `3857` | prima porta provata dall'hub (poi le 9 successive) |
| `FREEROAM_DATA` | `D:\freeroam\data` | cartella dello stato: database, `hub.json`, log |

Esempio per Antigravity:

```json
"freeroam": {
  "command": "node",
  "args": ["D:\\freeroam\\mcp\\mcp-server.js"],
  "env": { "FREEROAM_PYTHON": "C:\\Python311\\pythonw.exe" }
}
```

## 7. Aggiornare

```powershell
cd D:\freeroam
git pull
pip install -r requirements.txt
python -m freeroam stop          # al prossimo uso il ponte riavvia l'hub con il codice nuovo
```

Poi ricarica i server MCP nel client. La skill collegata con la junction è già aggiornata.

## 8. Disinstallare

1. `python -m freeroam stop`
2. Togli il blocco `freeroam` dalla configurazione MCP del client.
3. Rimuovi la junction della skill: `Remove-Item "$env:USERPROFILE\.gemini\config\skills\freeroam"`. Cancella solo
   il collegamento, non la cartella del progetto.
4. Cancella la cartella del progetto.

## 9. Risoluzione problemi

| Sintomo | Causa probabile | Soluzione |
| --- | --- | --- |
| Nessun tool `roam_*` nel client | server MCP non configurato o client non ricaricato | ricontrolla il punto 4.1 e ricarica i server MCP |
| "Impossibile avviare Python" | il client non vede Python nel PATH | imposta `FREEROAM_PYTHON` con il percorso di `pythonw.exe` |
| "L'hub FreeRoam non si è avviato" | errore all'avvio dell'hub | leggi `data\hub.log`; prova `python -m freeroam serve` in un terminale per vedere l'errore |
| I cursori non si vedono | l'overlay non è partito | avvia `python -m freeroam serve` in un terminale e controlla gli errori; con `--no-overlay` l'hub funziona senza cursori |
| Ctrl+Alt+P non fa niente | combinazione già usata da un'altra app | il log dice "hotkey non disponibile"; usa il pulsante "Pausa tutti" della dashboard |
| `roam_type` rifiuta di scrivere | la finestra non è andata in primo piano | usa `roam_ui_action` con `action: "set_value"` |
| "Elemento non trovato" | albero vecchio o elemento troppo profondo | rileggi `roam_ui_tree` con `max_depth` 8-10 |
| La dashboard è su un'altra porta | la 3857 era occupata | la porta in uso è in `data\hub.json`; `python -m freeroam dashboard` apre quella giusta |
| Tutti gli agenti usano lo stesso cursore | non passano `agent` | la skill deve essere caricata; ricorda all'agente di usare `roam_join` e `agent=` |
