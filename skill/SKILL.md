---
name: freeroam
description: >-
  Use this skill when the user asks to operate Windows desktop applications (open apps, read a window, press
  buttons, fill fields, type, navigate menus) through the FreeRoam MCP tools (roam_*), or to see or manage
  several agents working on the desktop at once, each with its own colored cursor on screen. Observation goes
  through the UIA accessibility tree, actions are semantic, screenshots are a fallback. No external API keys.
---

# FreeRoam: lavorare sul desktop Windows

FreeRoam è un hub locale. Ogni agente ha un cursore colorato tutto suo sullo schermo, e l'utente vede in tempo reale
cosa fa ciascun agente. I tool sono quelli del server MCP `freeroam` e iniziano tutti con `roam_`.
Riferimento completo dei tool, con esempi: [references/tools.md](references/tools.md).

## Procedura

1. **Prima CLI / API / file.** Se il compito si risolve con un comando, un'API o la modifica di un file, fai così
   e non usare la GUI.
2. **Entra come agente.** `roam_join` con un nome unico e descrittivo (es. `Gemini-Mail`, `Worker-Report`). Poi passa
   `agent="<nome>"` in **ogni** chiamata `roam_*`. Agenti diversi usano nomi diversi, altrimenti condividono lo
   stesso cursore. Se lavori in uno swarm, usa il nome del tuo worker.
3. **Osserva senza pixel.** `roam_windows` dà finestre, hwnd e titoli. `roam_ui_tree` con `hwnd` o `title` dà i
   controlli con `id`, `type`, `name`, `value` e `rect`. Gli `id` valgono fino al prossimo `roam_ui_tree`.
4. **Agisci in modo semantico.** Usa `roam_ui_action` con `id` o `name`:
   - `invoke` per pulsanti, link e voci di menu;
   - `set_value` per i campi di testo;
   - `focus` per spostare il focus;
   - `hover` solo per indicare un elemento.

   `invoke`, `set_value` e `focus` non usano il mouse reale, quindi più agenti lavorano in parallelo.
5. **Input reale solo se serve.** `roam_click`, `roam_type`, `roam_press` e `roam_scroll` usano mouse e tastiera
   veri, uno alla volta tra tutti gli agenti. A `roam_type` e `roam_press` passa sempre `hwnd` o `title`: se la
   finestra non va in primo piano, il tool si rifiuta di scrivere.
6. **Raggruppa.** Metti più passi in un solo `roam_batch` (op: `open`, `focus_window`, `ui_action`, `move`, `click`,
   `type`, `press`, `scroll`, `wait`, `say`). Il batch restituisce l'albero UIA finale.
7. **Verifica.** Dopo ogni azione importante rileggi con `roam_ui_tree` (`include_text: true` per le etichette) e
   controlla che il valore o lo stato atteso ci sia davvero.
8. **Comunica.** `roam_say` mostra un fumetto accanto al tuo cursore: di' all'utente cosa stai per fare.
9. **Screenshot come ultima risorsa.** Usa `roam_screenshot` con `hwnd` o `title` solo quando UIA non espone il
   contenuto (canvas, giochi, pagine disegnate a mano). Per convertire le coordinate dell'immagine in pixel dello
   schermo: `x = rect[0] + x_img / scale`, `y = rect[1] + y_img / scale`.

## Regole di sicurezza

- Se un tool risponde che sei **in pausa** o **fermato**, smetti di agire sul desktop e avvisa l'utente. Non provare
  a riattivarti con `roam_control`: un agente fermato dall'utente (dashboard o **Ctrl+Alt+P**) può riattivarlo solo
  l'utente.
- Non chiudere finestre, cancellare dati, inviare messaggi o fare acquisti senza una richiesta esplicita
  dell'utente.
- Non interferire con il cursore di un altro agente: lavora sulle tue finestre.

## Gestione (quando l'utente lo chiede)

- `roam_agents`: chi c'è, cosa sta facendo, se è attivo o in pausa.
- `roam_control`: `pause`, `resume`, `stop`, `remove`, `rename`, `color` su un agente oppure su `target: "all"`.
- `roam_journal`: lo storico delle azioni.
- `roam_plugins` e `roam_run_plugin`: workflow JSON salvati in `hub/plugins`.

## Se qualcosa non va

- Nessun tool `roam_*` disponibile: il server MCP non è configurato o non è partito (vedi `docs/setup.md` del
  progetto).
- Errore di connessione all'hub: l'utente esegue `python -m freeroam status`. Il log è in `data/hub.log`.
- "Elemento non trovato": rileggi l'albero (gli `id` scadono). Prova `name` con una parte del testo, oppure aumenta
  `max_depth` o `max_items`.
