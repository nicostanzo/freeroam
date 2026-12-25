# FreeRoam tool reference

Every tool accepts `agent` (string): the name you joined with via `roam_join`. The exceptions are `roam_join`,
`roam_agents`, `roam_control` and `roam_journal`. Coordinates are **physical screen pixels**, the same as the UIA
`rect`s (`[left, top, right, bottom]`).

To target a window, pass `hwnd` (number, from `roam_windows`) or `title` (part of the title, case-insensitive). If you
pass neither, the foreground window is used.

## Identity

### `roam_join`
`{ "name": "Gemini-Mail", "color": "#4F8EF7" }`. The color is optional.
Returns `{ "agent": "Gemini-Mail", "color": "#4F8EF7", "note": "..." }`. Calling it again with the same name gets you
the same agent.

## Observing

### `roam_windows`
`{ "agent": "Gemini-Mail" }` returns `{ "windows": [ { "hwnd", "pid", "title", "class", "rect", "minimized" } ] }`.

### `roam_ui_tree`
```json
{ "agent": "Gemini-Mail", "title": "Notepad", "max_depth": 6, "max_items": 80, "include_text": false }
```
Returns `{ "hwnd", "title", "count", "elements": [ { "id", "type", "name", "rect", "value?" } ] }`.

- Possible types: Button, Edit, Document, Link, Tab, MenuItem, ComboBox, CheckBox, RadioButton, ListItem, TreeItem,
  DataItem, SplitButton, Slider and Text.
- Text elements appear only with `include_text: true`.
- The `id`s stay valid until the same agent's next `roam_ui_tree`.

### `roam_screenshot` (fallback)
`{ "agent": "...", "title": "Paint", "max_side": 1280, "quality": 75 }`. Without a window it captures the whole desktop.
`max_side` (320–3840) and `quality` (20–95) are optional.

Returns a JPEG (longest side at most `max_side` px) plus `{ "rect", "scale" }`. To convert image coordinates to screen
pixels: `x = rect[0] + x_img / scale`.

### `roam_wait_for`
```json
{ "agent": "Gemini-Mail", "title": "Settings", "name": "Save", "control_type": "Button", "state": "appear",
  "timeout_ms": 5000, "poll_ms": 120 }
```
Waits until a control (or, without `name`, a window) appears (`state: "appear"`, default) or disappears
(`"disappear"`). Polls UIA on the hub, so you don't spend round trips on `roam_ui_tree` loops. Returns
`{ "ok", "state", "elapsed_ms", "element"? | "window"? }`; on timeout it fails with an error. A pause, stop or
killswitch interrupts it.

## Acting

### `roam_ui_action`
```json
{ "agent": "Gemini-Mail", "title": "Settings", "name": "Bluetooth", "control_type": "Button", "action": "invoke" }
{ "agent": "Gemini-Mail", "id": 7, "action": "set_value", "value": "hello" }
```

| `action` | What it does | Uses the real mouse? |
| --- | --- | --- |
| `invoke` (default) | Invoke, then Select, Toggle or Expand; as a last resort a click at the element's center | only in the last case |
| `click` | same as `invoke` | only in the last case |
| `set_value` | ValuePattern; otherwise focus, Ctrl+A and typing | only in the fallback |
| `focus` | moves the focus to the control | no |
| `hover` | moves only your virtual cursor onto the element | no |

The reply says which method was used, for example `"method": "uia_invoke"` or `"real_click_center"`.

### `roam_move`
`{ "agent": "...", "x": 800, "y": 400 }`: moves only your virtual cursor. Use it to point something out to the user.

### `roam_click`
`{ "agent": "...", "x": 800, "y": 400, "button": "left", "count": 2 }`: real click. After the click the user's mouse
goes back where it was.

### `roam_type`
`{ "agent": "...", "title": "Notepad", "text": "line 1\nline 2" }`: real keyboard, Unicode supported, `\n` becomes
Enter.

### `roam_press`
`{ "agent": "...", "title": "Notepad", "keys": "ctrl+s" }`. Accepted names:

- modifiers: ctrl, alt, shift, win;
- special keys: enter, esc, tab, space, backspace, delete, insert, home, end, pageup, pagedown, up, down, left, right,
  f1…f24;
- single letters and digits.

### `roam_scroll`
`{ "agent": "...", "title": "Chrome", "dy": 300 }`: positive `dy` scrolls down, negative up; 100 is one wheel notch.
Instead of `title` you can pass `x` and `y`.

### `roam_open`
`{ "agent": "...", "target": "downloads" }`. Accepts:

- known folders: desktop, documents, downloads, pictures, music, videos, home;
- a path;
- a URL;
- an app name (notepad, calc, mspaint, chrome, code…).

### `roam_say`
`{ "agent": "...", "text": "Opening the settings", "seconds": 4 }`: a speech bubble next to your cursor.

## Batches and plugins

### `roam_batch`
```json
{
  "agent": "Gemini-Mail",
  "title": "Notepad",
  "steps": [
    { "op": "say", "args": { "text": "Writing the note" } },
    { "op": "open", "args": { "target": "notepad" } },
    { "op": "wait", "args": { "ms": 1500 } },
    { "op": "type", "args": { "title": "Notepad", "text": "Hello!" } }
  ],
  "return_ui_tree": true,
  "continue_on_error": false
}
```
Each step's `args` are those of the tool with the same name; `wait` uses `ms`, at most 10000; `wait_for` uses the
arguments of `roam_wait_for` (`name`, `control_type`, `state`, `timeout_ms`, `poll_ms`).

- The batch stops at the first error, unless `continue_on_error` is set.
- A pause or stop takes effect between steps.
- At the end it returns the UIA tree of the window given by `hwnd` or `title`.
- The cursor animation never delays the steps: actions run immediately while the cursor flies.

### `roam_plugins` / `roam_run_plugin`
`{ "agent": "...", "id": "quick-note", "params": { "text": "buy milk", "window": "Notepad" } }`. The `{{text}}` and
`{{window}}` placeholders in the plugin's steps are filled from `params`.

## Management

- `roam_agents` returns `{ "global_pause", "killed", "screen", "agents": [ { "name", "color", "status", "x", "y", "doing", "say",
  "actions", "idle_s", "visible", "locked_by_user" } ] }`.
- `roam_control` takes for example `{ "action": "pause", "target": "Gemini-Mail" }` or
  `{ "action": "pause", "target": "all" }`.
  - Actions: `pause`, `resume`, `stop`, `remove`, `rename` (`value` = new name), `color` (`value` = `#RRGGBB`).
  - An agent with `locked_by_user: true` was stopped by the user: `resume` over MCP is refused.
  - When `killed` is true the **killswitch** is engaged (user-only, Ctrl+Alt+K or the dashboard): every tool except
    `roam_agents` and `roam_journal` is refused, and `roam_control` cannot resume or rearm it.
- `roam_journal` takes `{ "limit": 30, "agent": "Gemini-Mail" }` and returns the latest actions, newest first.

## Common errors

| Message | What to do |
| --- | --- |
| `KILLSWITCH is engaged` | stop, tell the user; only the user can rearm from the dashboard |
| `... is paused` / `global pause` | stop and tell the user |
| `... was stopped` | do not perform any more desktop actions |
| `Element '...' not found` | read `roam_ui_tree` again; use part of the name or a higher `max_depth` |
| `No recent roam_ui_tree for this window` | call `roam_ui_tree` before using `id`s |
| `Cannot bring ... to the front` | use `roam_ui_action` with `set_value` instead of `roam_type` |
