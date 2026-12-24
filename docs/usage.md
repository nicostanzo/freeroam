# Uso quotidiano

## I concetti in 30 secondi

- **Hub:** un processo Python per utente (`python -m freeroam`). Tiene gli agenti, disegna i cursori, esegue le azioni
  sul desktop e salva lo storico. Il ponte MCP lo avvia da solo, oppure lo avvii tu con `python -m freeroam start`.
- **Agente:** un nome con un colore e un cursore. Nasce con `roam_join` e lo usa chi passa `agent="<nome>"` nei tool.
  Un agente può essere `active`, `paused` o `stopped`.
- **Cursore virtuale:** la freccia colorata con il nome. È disegnata da una finestra trasparente che lascia passare
  i clic: **non è il mouse vero**, quindi tanti cursori si muovono insieme.
- **Azioni UIA:** `invoke`, `set_value` e `focus` agiscono sui controlli tramite l'accessibilità di Windows, senza
  mouse. Più agenti le fanno in parallelo.
- **Input reale:** clic, digitazione, scorrimento e scorciatoie usano mouse e tastiera veri. Passano da un lock unico,
  uno alla volta, e il tuo mouse torna dov'era dopo ogni clic.

## Comandi

```powershell
python -m freeroam start                  # hub in background (se non è già attivo)
python -m freeroam status                 # stato dell'hub e degli agenti (JSON)
python -m freeroam dashboard              # apre la dashboard nel browser
python -m freeroam demo --agents 3 --seconds 40
python -m freeroam stop
python -m freeroam serve --speed 0.6      # in primo piano: log a terminale, animazioni più rapide
python -m freeroam serve --no-overlay     # senza cursori a schermo (solo API)
```

## La dashboard (http://127.0.0.1:3857)

- **Schermo live:** una mappa delle finestre e dei cursori degli agenti, aggiornata 5 volte al secondo.
- **Agenti:** stato, azione in corso, numero di azioni e i pulsanti Pausa/Riprendi, Stop e ✕ (rimuovi).
- **Pausa tutti / Riprendi tutti:** fa la stessa cosa di **Ctrl+Alt+P**.
- **Journal:** le ultime 80 azioni.
- **Demo 3 agenti:** prova lo spettacolo senza nessuna AI.

Pausa e stop dati dalla dashboard o con Ctrl+Alt+P sono **dell'utente**: un agente non può annullarli via MCP.

## Cosa chiedere all'agente (esempi di prompt)

- *"Entra in FreeRoam come Gemini-Note, apri il Blocco note e scrivi la lista della spesa: latte, pane, uova."*
- *"Come Gemini-Impostazioni apri le impostazioni di Windows e portami alla pagina Bluetooth. Indicami col cursore
  l'interruttore, ma non cambiarlo."*
- *"Leggi la finestra di Esplora file e dimmi quanti file ci sono in Download."*
- *"Mostrami gli agenti FreeRoam attivi e cosa stanno facendo."*
- *"Metti in pausa Gemini-Note."*
- *"Riprendi tutti gli agenti."* Funziona solo per quelli messi in pausa via MCP, non per quelli fermati da te.
- *"Esegui il plugin nota-veloce con testo 'chiamare Marco'."*

Consigli:

- Chiedi azioni **semantiche** ("premi il pulsante Salva") e non coordinate.
- Chiedi all'agente di **dire cosa fa** (`roam_say`): vedrai i suoi fumetti sullo schermo.
- Per lavori lunghi, chiedi di raggruppare i passi in un `roam_batch`.

## Più agenti in parallelo

1. Ogni agente deve avere un **nome diverso**. Con lo swarm di Antigravity usa il nome del worker; in conversazioni
   separate dai un nome a ciascuna.
2. Dai a ciascuno **finestre diverse**: due agenti che scrivono nella stessa finestra si alternano, ma il risultato
   è caotico.
3. Le letture (`roam_windows`, `roam_ui_tree`) e le azioni UIA vanno in parallelo vero. Clic e digitazione reali
   vanno in fila.

## Plugin (workflow JSON)

Un plugin è un file `hub/plugins/<id>.json` con una lista di passi uguale a quella di `roam_batch`. Viene riletto a
ogni chiamata, quindi non serve riavviare niente.

```json
{
  "id": "nota-veloce",
  "name": "Nota veloce nel Blocco note",
  "description": "Apre il Blocco note e scrive il testo indicato.",
  "params": ["testo"],
  "steps": [
    { "op": "say",  "args": { "text": "Apro il Blocco note" } },
    { "op": "open", "args": { "target": "notepad" } },
    { "op": "wait", "args": { "ms": 1500 } },
    { "op": "type", "args": { "title": "Blocco note", "text": "{{testo}}" } }
  ],
  "return_ui_tree": false,
  "continue_on_error": false
}
```

- **Op disponibili:** `open`, `focus_window`, `ui_action`, `move`, `click`, `type`, `press`, `scroll`, `wait`, `say`.
- **Segnaposto:** `{{nome}}` viene sostituito con `params.nome` di `roam_run_plugin`. Il valore è inserito come testo
  JSON-escaped.
- **Titoli:** i titoli delle finestre dipendono dalla lingua di Windows ("Blocco note" in italiano, "Notepad" in
  inglese).
- **Elenco:** `roam_plugins` mostra i plugin disponibili, anche dalla dashboard (`/api/plugins`).

## Dove finiscono i dati

| File | Contenuto |
| --- | --- |
| `data\state.db` | SQLite: gli agenti (nome, colore, stato, posizione, contatori) e il journal, fino a 5000 righe |
| `data\hub.json` | porta, pid e token dell'hub in esecuzione; lo leggono ponte e CLI |
| `data\hub.log` | log dell'hub quando gira in background |

`data\` è esclusa da git. Per ricominciare da zero: `python -m freeroam stop`, poi cancella `data\`.

## Sicurezza in breve

- L'hub ascolta **solo su 127.0.0.1**.
- Ogni chiamata API vuole il token di `data\hub.json` (header `X-FreeRoam-Token`) e un header `Host` locale. Così una
  pagina web aperta nel browser non può comandare il desktop.
- Un agente che usa FreeRoam può fare sul desktop **tutto quello che faresti tu**. Tieni d'occhio i cursori e usa
  **Ctrl+Alt+P** se qualcosa non ti torna.
