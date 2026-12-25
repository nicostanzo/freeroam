---
name: freeroam
description: >-
  Use this skill when the user asks to operate Windows desktop applications (open apps, read a window, press
  buttons, fill fields, type, navigate menus) through the FreeRoam MCP tools (roam_*), or to see or manage
  several agents working on the desktop at once, each with its own colored cursor on screen. Observation goes
  through the UIA accessibility tree, actions are semantic, screenshots are a fallback. No external API keys.
---

# FreeRoam: working on the Windows desktop

FreeRoam is a local hub. Every agent has its own colored cursor on screen, and the user watches what each agent
does in real time. The tools come from the `freeroam` MCP server and all start with `roam_`.
Full tool reference with examples: [references/tools.md](references/tools.md).

## Procedure

1. **CLI / API / files first.** If the task can be done with a command, an API or a file edit, do that instead of
   using the GUI.
2. **Join as an agent.** Call `roam_join` with a unique, descriptive name (e.g. `Gemini-Mail`, `Worker-Report`).
   Then pass `agent="<name>"` in **every** `roam_*` call. Different agents use different names; otherwise they share
   one cursor. In a swarm, use your worker name.
3. **Observe without pixels.** `roam_windows` gives windows, hwnds and titles. `roam_ui_tree` with `hwnd` or `title`
   gives the controls with `id`, `type`, `name`, `value` and `rect`. The `id`s are valid until your next
   `roam_ui_tree`.
4. **Act semantically.** Use `roam_ui_action` with `id` or `name`:
   - `invoke` for buttons, links and menu items;
   - `set_value` for text fields;
   - `focus` to move the focus;
   - `hover` only to point at an element.

   `invoke`, `set_value` and `focus` don't use the real mouse, so several agents work in parallel.
5. **Real input only when needed.** `roam_click`, `roam_type`, `roam_press` and `roam_scroll` use the real mouse and
   keyboard, one agent at a time. Always pass `hwnd` or `title` to `roam_type` and `roam_press`: if the window doesn't
   come to the front, the tool refuses to type.
6. **Group steps.** Put several steps in one `roam_batch` (ops: `open`, `focus_window`, `ui_action`, `move`, `click`,
   `type`, `press`, `scroll`, `wait`, `wait_for`, `say`). The batch returns the final UIA tree. To wait for a dialog
   or a control, use `roam_wait_for` (or the `wait_for` op) instead of polling `roam_ui_tree` in a loop.
7. **Verify.** After every important action, read again with `roam_ui_tree` (`include_text: true` for labels) and
   check that the expected value or state is really there.
8. **Communicate.** `roam_say` shows a speech bubble next to your cursor: tell the user what you are about to do.
9. **Screenshots as a last resort.** Use `roam_screenshot` with `hwnd` or `title` only when UIA doesn't expose the
   content (canvas, games, custom-drawn pages). To convert image coordinates to screen pixels:
   `x = rect[0] + x_img / scale`, `y = rect[1] + y_img / scale`.

## Safety rules

- If a tool says you are **paused** or **stopped**, stop acting on the desktop and tell the user. Don't try to
  resume yourself with `roam_control`: an agent stopped by the user (dashboard or **Ctrl+Alt+P**) can only be resumed
  by the user.
- If a tool says **KILLSWITCH is engaged** (`roam_agents` shows `"killed": true`), the user froze everything from the
  dashboard or **Ctrl+Alt+K**. Stop calling tools and wait; only the user can rearm it. `roam_control` cannot engage
  or clear the killswitch.
- Don't close windows, delete data, send messages or buy anything unless the user explicitly asked for it.
- Don't interfere with another agent's cursor: work on your own windows.

## Management (when the user asks)

- `roam_agents`: who is there, what they are doing, active or paused.
- `roam_control`: `pause`, `resume`, `stop`, `remove`, `rename`, `color` on one agent or on `target: "all"`.
- `roam_journal`: the action history.
- `roam_plugins` and `roam_run_plugin`: JSON workflows saved in `hub/plugins`.

## If something goes wrong

- No `roam_*` tools available: the MCP server is not configured or didn't start (see the project's `docs/setup.md`).
- Can't reach the hub: the user runs `python -m freeroam status`. The log is in `data/hub.log`.
- "Element not found": read the tree again (ids expire). Try `name` with part of the text, or raise `max_depth` or
  `max_items`.
