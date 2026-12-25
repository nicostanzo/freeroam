# Everyday use

## The concepts in 30 seconds

- **Hub:** one Python process per user (`python -m freeroam`). It holds the agents, draws the cursors, runs the
  desktop actions and keeps the history. The MCP bridge starts it automatically, or you start it with
  `python -m freeroam start`.
- **Agent:** a name with a color and a cursor. It is created by `roam_join` and used by whoever passes
  `agent="<name>"` to the tools. An agent is `active`, `paused` or `stopped`.
- **Virtual cursor:** the colored arrow with the name. It is drawn by a transparent window that lets clicks through:
  **it is not the real mouse**, so many cursors move at once.
- **UIA actions:** `invoke`, `set_value` and `focus` act on controls through Windows accessibility, with no mouse.
  Several agents do them in parallel.
- **Real input:** clicks, typing, scrolling and shortcuts use the real mouse and keyboard. They go through one shared
  lock, one at a time, and your mouse goes back where it was after every click.

## Commands

```powershell
python -m freeroam start                  # hub in the background (unless it's already running)
python -m freeroam status                 # hub and agent status (JSON)
python -m freeroam dashboard              # opens the dashboard in the browser
python -m freeroam demo --agents 3 --seconds 40
python -m freeroam stop
python -m freeroam serve --speed 0.6      # in the foreground: log in the terminal, faster animations
python -m freeroam serve --no-overlay     # without on-screen cursors (API only)
```

## The dashboard (http://127.0.0.1:3857)

- **Live screen:** a map of the windows and the agents' cursors, refreshed 5 times a second.
- **Agents:** status, current action, number of actions, and the Pause/Resume, Stop and ✕ (remove) buttons.
- **Pause all / Resume all:** same as **Ctrl+Alt+P**.
- **Killswitch / Rearm:** same as **Ctrl+Alt+K**. Freezes every agent at once: in-flight actions are interrupted
  between steps, every tool call is refused, and MCP cannot re-arm it. The state is saved in `data\state.db`, so it
  survives a hub restart. Only **Rearm** (with confirmation) clears it.
- **Kill hub now:** same as **Ctrl+Alt+Shift+K**. Engages the killswitch and terminates the hub process immediately,
  without a clean shutdown. The killswitch stays engaged after a restart until you rearm it.
- **Journal:** the latest 80 actions.
- **Demo: 3 agents:** try the show without any AI.

Pause and stop from the dashboard or Ctrl+Alt+P belong to **the user**: an agent cannot undo them over MCP. The
killswitch belongs to the user too: `roam_control` cannot engage or clear it, and while it is engaged only
`roam_agents` and `roam_journal` still answer over MCP.

## What to ask the agent (example prompts)

- *"Join FreeRoam as Gemini-Notes, open Notepad and type the shopping list: milk, bread, eggs."*
- *"As Gemini-Settings, open Windows Settings and take me to the Bluetooth page. Point your cursor at the switch, but
  don't change it."*
- *"Read the File Explorer window and tell me how many files are in Downloads."*
- *"Show me the active FreeRoam agents and what they are doing."*
- *"Pause Gemini-Notes."*
- *"Resume all agents."* This only works for agents paused over MCP, not for the ones you stopped yourself.
- *"Run the quick-note plugin with text 'call Marco' and window 'Notepad'."* On Italian Windows the window is
  'Blocco note'.

Tips:

- Ask for **semantic** actions ("press the Save button"), not coordinates.
- Ask the agent to **say what it is doing** (`roam_say`): you'll see its speech bubbles on screen.
- For long jobs, ask it to group the steps in one `roam_batch`.
- For dialogs and slow windows, ask it to wait with `roam_wait_for` instead of re-reading the tree in a loop.

## Several agents in parallel

1. Every agent needs a **different name**. In an Antigravity swarm use the worker name; in separate conversations
   give each one a name.
2. Give each agent **different windows**: two agents typing into the same window take turns, but the result is
   chaotic.
3. Reads (`roam_windows`, `roam_ui_tree`) and UIA actions run truly in parallel. Real clicks and typing queue up.

## Plugins (JSON workflows)

A plugin is a file `hub/plugins/<id>.json` with a list of steps, the same as in `roam_batch`. It is read again on
every call, so nothing needs restarting.

```json
{
  "id": "quick-note",
  "name": "Quick note in Notepad",
  "description": "Opens Notepad and types the given text.",
  "params": ["text", "window"],
  "steps": [
    { "op": "say",  "args": { "text": "Opening Notepad" } },
    { "op": "open", "args": { "target": "notepad" } },
    { "op": "wait", "args": { "ms": 1500 } },
    { "op": "type", "args": { "title": "{{window}}", "text": "{{text}}" } }
  ],
  "return_ui_tree": false,
  "continue_on_error": false
}
```

- **Available ops:** `open`, `focus_window`, `ui_action`, `move`, `click`, `type`, `press`, `scroll`, `wait`,
  `wait_for`, `say`.
- **Placeholders:** `{{name}}` is replaced with `params.name` from `roam_run_plugin`. The value is inserted as
  JSON-escaped text.
- **Window titles:** they depend on the Windows language ("Notepad" in English, "Blocco note" in Italian). That's
  why `quick-note` takes the title as a parameter.
- **Listing:** `roam_plugins` shows the available plugins; so does the dashboard API (`/api/plugins`).

## Where the data goes

| File | Contents |
| --- | --- |
| `data\state.db` | SQLite: the agents (name, color, status, position, counters), the journal (up to 5000 rows) and `meta` (the killswitch flag) |
| `data\hub.json` | port, pid and token of the running hub; the bridge and the CLI read it |
| `data\hub.log` | the hub's log when it runs in the background |

`data\` is excluded from git. To start from scratch: `python -m freeroam stop`, then delete `data\`.

The journal is **minimised by default** (typed text, bubble text, element names, plugin values and user paths are
replaced by their length/type), **hash-chained** so tampering is detectable, and **purged after 30 days**
(`FREEROAM_RETENTION_DAYS`, `0` = keep). The dashboard's *Privacy & data* card and the CLI give you the GDPR
rights:

```powershell
python -m freeroam audit                          # verify the hash chain
python -m freeroam export --out freeroam.json     # access / portability
python -m freeroam erase --agent Agent-1 --yes    # erasure for one agent
python -m freeroam erase --yes                    # erasure for everything
python -m freeroam purge --days 7                 # manual retention purge
```

Erasure overwrites the deleted data (`secure_delete` + `VACUUM`) and leaves only an anonymous receipt in the chain.
Full details: [privacy.md](privacy.md).

## Security in brief

- The hub listens **only on 127.0.0.1**.
- Every API call needs the token from `data\hub.json` (header `X-FreeRoam-Token`) and a local `Host` header. That way
  a web page open in your browser cannot drive your desktop.
- An agent using FreeRoam can do on the desktop **everything you could do**. Keep an eye on the cursors and press
  **Ctrl+Alt+P** to pause, **Ctrl+Alt+K** for the killswitch or **Ctrl+Alt+Shift+K** to also kill the hub process if
  something looks wrong.
