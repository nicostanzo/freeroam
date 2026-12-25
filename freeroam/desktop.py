"""Single import surface for all desktop operations.

All third-party / Windows OS code now lives inside `freeroam/external/`:
- external/win32_input.py : windows, mouse, keyboard, open apps/files
- external/uia.py         : UI Automation tree reading and semantic actions
- external/screen.py      : mss + Pillow screenshots

Re-exporting them here keeps the rest of the codebase short and clean.
"""

from .external.screen import capture
from .external.uia import (
    INTERACTIVE_TYPES,
    VALUE_TYPES,
    act_on_control,
    control_rect,
    describe,
    find_control,
    focused_control_rect,
    ui_tree,
)
from .external.win32_input import (
    INPUT_LOCK,
    KNOWN_FOLDERS,
    STOP,
    Interrupted,
    click,
    find_hwnd,
    focus_window,
    is_foreground,
    list_windows,
    open_target,
    real_cursor,
    scroll,
    send_keys,
    type_text,
    virtual_screen,
    window_rect,
    window_title,
)

__all__ = [
    "INPUT_LOCK", "STOP", "Interrupted", "INTERACTIVE_TYPES", "VALUE_TYPES", "KNOWN_FOLDERS",
    "virtual_screen", "find_hwnd", "list_windows", "focus_window", "is_foreground",
    "window_title", "window_rect",
    "ui_tree", "find_control", "describe", "control_rect", "focused_control_rect", "act_on_control",
    "real_cursor", "click", "scroll", "type_text", "send_keys",
    "open_target", "capture",
]
