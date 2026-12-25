"""Win32 global hotkey listener (RegisterHotKey + GetMessageW loop)."""

import ctypes
import threading
from ctypes import wintypes

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312


def run_hotkey_loop(hub):
    """Listen for global Windows safety shortcuts:
    - Ctrl+Alt+P       : pause or resume all agents
    - Ctrl+Alt+K       : engage persistent killswitch
    - Ctrl+Alt+Shift+K : engage killswitch and terminate the hub immediately
    """
    user32 = ctypes.windll.user32
    shortcuts = (
        (1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("P"), "Ctrl+Alt+P"),
        (2, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("K"), "Ctrl+Alt+K"),
        (3, MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, ord("K"), "Ctrl+Alt+Shift+K"),
    )
    for hotkey_id, modifiers, vk_code, label in shortcuts:
        if not user32.RegisterHotKey(None, hotkey_id, modifiers, vk_code):
            print(f"{label} hotkey unavailable (already used by another app)", flush=True)

    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message != WM_HOTKEY:
            continue
        hotkey_id = int(msg.wParam)
        if hotkey_id == 1:
            if hub.registry.killed:
                continue
            state = hub.registry.toggle_global_pause()
            hub.store.log(None, "hotkey", {"global_pause": state["global_pause"]})
        elif hotkey_id == 2:
            hub.registry.control("kill", "all", source="user")
        elif hotkey_id == 3:
            hub.registry.control("kill", "all", source="user")
            threading.Timer(0.2, hub.kill_process).start()
