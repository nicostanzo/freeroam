"""Wrappers around external libraries and Windows OS APIs.

Every direct call to third-party or OS-level libraries lives in this folder:
- win32_input.py : ctypes + pywin32 (windows, mouse, keyboard, open apps/files)
- uia.py         : uiautomation (reading and clicking UI controls)
- screen.py      : mss + Pillow (taking JPEG screenshots)
- tk_overlay.py  : Win32 window styles for the click-through overlay
- hotkeys.py     : Win32 global keyboard shortcuts (RegisterHotKey)
"""
