---
name: freeroam
description: Local, zero-API-key Windows desktop automation using UIA Accessibility Tree, semantic UI actions, action batching, and per-window fallback screenshots.
---

# FreeRoam Desktop Automation Rules

1. **CLI / API / MCP First**: Prefer direct file, shell, or API tools over GUI automation whenever available.
2. **UIA Accessibility Tree First (No Screenshot Loops)**:
   - Call `opensky_list_windows` to find visible windows (`hwnd`, `title`, `pid`, `rect`).
   - Call `opensky_ui_tree` to inspect controls as compact JSON (buttons, edits, tabs, links, values) instead of sending screenshots.
   - Use `opensky_ui_action` (`invoke`, `set_value`, `focus`, `click`) to act semantically by control name.
3. **Action Batching**:
   - Group multi-step sequences (`open`, `focus_window`, `ui_action`, `click`, `type`, `press`, `scroll`, `wait`) into a single `opensky_batch` call and return only the final `ui_tree`.
4. **Per-Window Fallback Only**:
   - Use `opensky_window_screenshot` (cropped to the target window) **only** when UIA does not expose the target (e.g., `<canvas>`, custom-drawn UI, verification of visual art).
   - Avoid full-desktop `opensky_screenshot` loops.
