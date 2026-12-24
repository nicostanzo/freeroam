# Riferimento dei tool FreeRoam

Tutti i tool accettano `agent` (string): il nome con cui sei entrato con `roam_join`. Le eccezioni sono `roam_join`,
`roam_agents`, `roam_control` e `roam_journal`. Le coordinate sono **pixel fisici dello schermo**, gli stessi dei
`rect` restituiti da UIA (`[left, top, right, bottom]`).

Per indicare una finestra puoi passare `hwnd` (numero, da `roam_windows`) oppure `title` (una parte del titolo, senza
distinzione tra maiuscole e minuscole). Se non indichi nessuna delle due, si usa la finestra in primo piano.

## Identità

### `roam_join`
`{ "name": "Gemini-Mail", "color": "#4F8EF7" }`. Il colore è facoltativo.
Restituisce `{ "agent": "Gemini-Mail", "color": "#4F8EF7", "note": "..." }`. Se lo chiami di nuovo con lo stesso nome,
ritrovi lo stesso agente.

## Osservare

### `roam_windows`
`{ "agent": "Gemini-Mail" }` restituisce `{ "windows": [ { "hwnd", "pid", "title", "class", "rect", "minimized" } ] }`.

### `roam_ui_tree`
```json
{ "agent": "Gemini-Mail", "title": "Blocco note", "max_depth": 6, "max_items": 80, "include_text": false }
```
Restituisce `{ "hwnd", "title", "count", "elements": [ { "id", "type", "name", "rect", "value?" } ] }`.

- I tipi possibili sono Button, Edit, Document, Link, Tab, MenuItem, ComboBox, CheckBox, RadioButton, ListItem,
  TreeItem, DataItem, SplitButton, Slider e Text.
- I Text compaiono solo con `include_text: true`.
- Gli `id` restano validi fino al prossimo `roam_ui_tree` dello stesso agente.

### `roam_screenshot` (fallback)
`{ "agent": "...", "title": "Paint" }`. Senza finestra cattura tutto il desktop.

Restituisce un'immagine JPEG (lato lungo al massimo 1280 px) più `{ "rect", "scale" }`. Per convertire le coordinate
dell'immagine in pixel dello schermo: `x = rect[0] + x_img / scale`.

## Agire

### `roam_ui_action`
```json
{ "agent": "Gemini-Mail", "title": "Impostazioni", "name": "Bluetooth", "control_type": "Button", "action": "invoke" }
{ "agent": "Gemini-Mail", "id": 7, "action": "set_value", "value": "ciao" }
```

| `action` | Cosa fa | Usa il mouse reale? |
| --- | --- | --- |
| `invoke` (default) | Invoke, poi Select, Toggle o Expand; in ultima istanza un clic al centro dell'elemento | solo nell'ultimo caso |
| `click` | come `invoke` | solo nell'ultimo caso |
| `set_value` | ValuePattern; altrimenti focus, Ctrl+A e digitazione | solo nel fallback |
| `focus` | sposta il focus sul controllo | no |
| `hover` | sposta solo il tuo cursore virtuale sull'elemento | no |

La risposta indica il metodo usato, per esempio `"method": "uia_invoke"` o `"real_click_center"`.

### `roam_move`
`{ "agent": "...", "x": 800, "y": 400 }`: sposta solo il tuo cursore virtuale. Serve per indicare qualcosa
all'utente.

### `roam_click`
`{ "agent": "...", "x": 800, "y": 400, "button": "left", "count": 2 }`: clic reale. Dopo il clic il mouse
dell'utente torna dov'era.

### `roam_type`
`{ "agent": "...", "title": "Blocco note", "text": "riga 1\nriga 2" }`: tastiera reale, Unicode supportato, `\n`
diventa Invio.

### `roam_press`
`{ "agent": "...", "title": "Blocco note", "keys": "ctrl+s" }`. Nomi accettati:

- modificatori: ctrl, alt, shift, win;
- tasti speciali: enter, esc, tab, space, backspace, delete, insert, home, end, pageup, pagedown, up, down, left,
  right, f1…f24;
- lettere e cifre singole.

### `roam_scroll`
`{ "agent": "...", "title": "Chrome", "dy": 300 }`: `dy` positivo scorre giù, negativo su; 100 corrisponde a uno
scatto della rotella. In alternativa a `title` passa `x` e `y`.

### `roam_open`
`{ "agent": "...", "target": "downloads" }`. Accetta:

- cartelle note: desktop, documents (o documenti), downloads, pictures (o immagini), music (o musica), videos
  (o video), home;
- un percorso;
- un URL;
- il nome di un'app (notepad, calc, mspaint, chrome, code…).

### `roam_say`
`{ "agent": "...", "text": "Apro le impostazioni", "seconds": 4 }`: un fumetto accanto al tuo cursore.

## Batch e plugin

### `roam_batch`
```json
{
  "agent": "Gemini-Mail",
  "title": "Blocco note",
  "steps": [
    { "op": "say", "args": { "text": "Scrivo la nota" } },
    { "op": "open", "args": { "target": "notepad" } },
    { "op": "wait", "args": { "ms": 1500 } },
    { "op": "type", "args": { "title": "Blocco note", "text": "Ciao!" } }
  ],
  "return_ui_tree": true,
  "continue_on_error": false
}
```
Gli `args` di ogni passo sono quelli del tool con lo stesso nome; `wait` usa `ms`, al massimo 10000.

- Il batch si ferma al primo errore, salvo `continue_on_error`.
- Una pausa o uno stop ha effetto tra un passo e l'altro.
- Alla fine restituisce l'albero UIA della finestra indicata da `hwnd` o `title`.

### `roam_plugins` / `roam_run_plugin`
`{ "agent": "...", "id": "nota-veloce", "params": { "testo": "comprare il latte" } }`. I segnaposto `{{testo}}` nei
passi del plugin vengono sostituiti con i valori di `params`.

## Gestione

- `roam_agents` restituisce `{ "global_pause", "screen", "agents": [ { "name", "color", "status", "x", "y", "doing",
  "say", "actions", "idle_s", "visible", "locked_by_user" } ] }`.
- `roam_control` accetta per esempio `{ "action": "pause", "target": "Gemini-Mail" }` oppure
  `{ "action": "pause", "target": "all" }`.
  - Azioni: `pause`, `resume`, `stop`, `remove`, `rename` (`value` = nuovo nome), `color` (`value` = `#RRGGBB`).
  - Un agente con `locked_by_user: true` è stato fermato dall'utente: `resume` via MCP viene rifiutato.
- `roam_journal` accetta `{ "limit": 30, "agent": "Gemini-Mail" }` e restituisce le ultime azioni, dalla più recente.

## Errori tipici

| Messaggio | Cosa fare |
| --- | --- |
| `... è in pausa` / `pausa globale` | fermati e avvisa l'utente |
| `... è stato fermato` | non fare altre azioni sul desktop |
| `Elemento '...' non trovato` | rileggi `roam_ui_tree`; usa una parte del nome o un `max_depth` più alto |
| `Nessun roam_ui_tree recente per questa finestra` | chiama `roam_ui_tree` prima di usare gli `id` |
| `Non riesco a portare in primo piano ...` | usa `roam_ui_action` con `set_value` invece di `roam_type` |
