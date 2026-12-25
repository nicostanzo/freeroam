"""Win32 window helpers, real mouse/keyboard input (SendInput), and opening targets.

Uses: ctypes, pywin32 (win32con, win32gui, win32process).
All coordinates are physical screen pixels.
"""

import ctypes
import os
import subprocess
import threading
import time
from ctypes import wintypes

import uiautomation as auto  # noqa: F401  (enables per-monitor DPI awareness on import)
import win32con
import win32gui
import win32process

user32 = ctypes.windll.user32

# Only ONE real mouse and ONE real keyboard exist: hold this lock during real input
# so different agents never mix clicks or keystrokes together.
INPUT_LOCK = threading.RLock()

# Set while the killswitch is ON so real-input loops stop immediately mid-action.
STOP = threading.Event()


class Interrupted(RuntimeError):
    """Raised when the killswitch interrupts a real mouse/keyboard action."""
    pass


def check_stop():
    if STOP.is_set():
        raise Interrupted("Interrupted by the killswitch.")


# Win32 mouse event flags.
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800

# Win32 keyboard event flags.
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

# Friendly key names -> Windows virtual key codes.
VIRTUAL_KEYS = {
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "meta": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "capslock": 0x14, "printscreen": 0x2C, "menu": 0x5D,
}
VIRTUAL_KEYS.update({f"f{i}": 0x6F + i for i in range(1, 25)})
EXTENDED_KEYS = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x26, 0x28, 0x25, 0x27, 0x5B, 0x5D}

KNOWN_FOLDERS = {
    "desktop": "Desktop",
    "documents": "Documents",
    "downloads": "Downloads",
    "pictures": "Pictures",
    "music": "Music",
    "videos": "Videos",
    "home": "",
}


# ------------------------------------------------------------ screen & windows

def virtual_screen():
    """Return (left, top, width, height) covering all monitors."""
    return (
        user32.GetSystemMetrics(76),
        user32.GetSystemMetrics(77),
        user32.GetSystemMetrics(78),
        user32.GetSystemMetrics(79),
    )


def find_hwnd(hwnd=None, title=None):
    """Find a window handle by exact hwnd, by title substring, or the active window."""
    if hwnd:
        handle = int(hwnd)
        if win32gui.IsWindow(handle):
            return handle
        raise RuntimeError(f"Window hwnd {handle} not found.")

    if title:
        needle = str(title).lower()
        matches = []

        def check_window(handle, _):
            if win32gui.IsWindowVisible(handle):
                if needle in (win32gui.GetWindowText(handle) or "").lower():
                    matches.append(handle)

        win32gui.EnumWindows(check_window, None)
        if matches:
            return matches[0]
        raise RuntimeError(f"No visible window title contains '{title}'.")

    active_handle = win32gui.GetForegroundWindow()
    if not active_handle:
        raise RuntimeError("No foreground window.")
    return active_handle


def list_windows():
    """List visible top-level windows (excluding our own overlay window)."""
    my_pid = os.getpid()
    windows = []

    def collect_window(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = (win32gui.GetWindowText(hwnd) or "").strip()
        if not title:
            return
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        if right - left < 40 or bottom - top < 40:
            return
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid == my_pid:
            return
        windows.append({
            "hwnd": hwnd,
            "pid": pid,
            "title": title[:120],
            "class": win32gui.GetClassName(hwnd),
            "rect": [left, top, right, bottom],
            "minimized": bool(win32gui.IsIconic(hwnd)),
        })

    win32gui.EnumWindows(collect_window, None)
    return windows


def focus_window(hwnd):
    """Bring a window to the front, restoring it first if minimized."""
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)

    if user32.GetForegroundWindow() != hwnd:
        # Zero-distance mouse move satisfies Windows' foreground lock rule
        # without triggering Alt-key menu mode.
        _send_input(_make_mouse_input(MOUSEEVENTF_MOVE))
        if not user32.SetForegroundWindow(hwnd):
            fg_hwnd = user32.GetForegroundWindow()
            fg_thread = user32.GetWindowThreadProcessId(fg_hwnd, None)
            my_thread = ctypes.windll.kernel32.GetCurrentThreadId()
            user32.AttachThreadInput(my_thread, fg_thread, True)
            try:
                user32.SetForegroundWindow(hwnd)
                user32.BringWindowToTop(hwnd)
            finally:
                user32.AttachThreadInput(my_thread, fg_thread, False)
        time.sleep(0.03)

    return {
        "focused": hwnd,
        "title": win32gui.GetWindowText(hwnd),
        "foreground": user32.GetForegroundWindow() == hwnd,
    }


def is_foreground(hwnd):
    return user32.GetForegroundWindow() == int(hwnd)


def window_title(hwnd):
    try:
        return win32gui.GetWindowText(hwnd)
    except Exception:
        return ""


def window_rect(hwnd):
    return list(win32gui.GetWindowRect(hwnd))


# ------------------------------------------------------------ SendInput structs

class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _send_input(*inputs):
    array = (_INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), array, ctypes.sizeof(_INPUT))


def _make_mouse_input(flags, data=0):
    inp = _INPUT(type=0)
    inp.u.mi = _MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
    return inp


def _make_key_input(vk=0, scan=0, flags=0):
    inp = _INPUT(type=1)
    inp.u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
    return inp


# ------------------------------------------------------------ real mouse & keyboard

def real_cursor():
    """Return the user's real mouse position as (x, y)."""
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def click(x, y, button="left", count=1, restore=True):
    """Move the real mouse to (x, y), click, and put the mouse back where it was."""
    if button == "right":
        down_flag, up_flag = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    else:
        down_flag, up_flag = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP

    clicks = max(1, min(3, int(count)))
    with INPUT_LOCK:
        check_stop()
        saved_pos = real_cursor()
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.01)
        for _ in range(clicks):
            check_stop()
            _send_input(_make_mouse_input(down_flag), _make_mouse_input(up_flag))
            time.sleep(0.02)
        if restore:
            time.sleep(0.02)
            user32.SetCursorPos(*saved_pos)


def scroll(dy, x=None, y=None):
    """Scroll the mouse wheel (dy > 0 scrolls down, dy < 0 scrolls up)."""
    with INPUT_LOCK:
        check_stop()
        saved_pos = real_cursor()
        has_point = x is not None and y is not None
        if has_point:
            user32.SetCursorPos(int(x), int(y))

        notches = int(round(-float(dy) / 100.0)) or (-1 if dy > 0 else 1)
        _send_input(_make_mouse_input(MOUSEEVENTF_WHEEL, notches * 120))
        time.sleep(0.015)

        if has_point:
            user32.SetCursorPos(*saved_pos)


def _utf16_units(char):
    raw = char.encode("utf-16-le")
    return [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]


def type_text(text):
    """Type Unicode text character by character, checking the killswitch in between."""
    with INPUT_LOCK:
        for char in str(text):
            check_stop()
            if char == "\n":
                send_keys("enter")
                continue
            for code_unit in _utf16_units(char):
                key_down = _make_key_input(scan=code_unit, flags=KEYEVENTF_UNICODE)
                key_up = _make_key_input(scan=code_unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
                _send_input(key_down, key_up)
            time.sleep(0.004)


def _lookup_vk(name):
    clean = name.strip().lower()
    if clean in VIRTUAL_KEYS:
        return VIRTUAL_KEYS[clean]
    if len(clean) == 1:
        result = user32.VkKeyScanW(ord(clean))
        if result == -1:
            raise RuntimeError(f"Unknown key: {name}")
        return result & 0xFF
    raise RuntimeError(f"Unknown key: {name}")


def send_keys(chord):
    """Press a key or shortcut like 'ctrl+c', 'enter', 'alt+tab', or 'ctrl+shift+esc'."""
    parts = [p for p in str(chord).replace(" ", "").split("+") if p]
    keys = [_lookup_vk(part) for part in parts]
    if not keys:
        raise RuntimeError("Empty key combination.")

    with INPUT_LOCK:
        check_stop()
        downs = [_make_key_input(vk=vk, flags=KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_KEYS else 0) for vk in keys]
        ups = [_make_key_input(vk=vk, flags=(KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_KEYS else 0) | KEYEVENTF_KEYUP) for vk in reversed(keys)]
        _send_input(*downs, *ups)
        time.sleep(0.01)


def open_target(target):
    """Open a known folder (downloads, desktop...), file, URL, or app name."""
    clean = str(target or "").strip()
    if not clean:
        raise RuntimeError("Say what to open (folder, file, URL or app).")

    lower = clean.lower()
    if lower in KNOWN_FOLDERS:
        folder_path = os.path.join(os.path.expanduser("~"), KNOWN_FOLDERS[lower])
        os.startfile(folder_path)
        return {"opened": folder_path}

    if os.path.exists(clean) or "://" in clean:
        os.startfile(clean)
        return {"opened": clean}

    CREATE_NO_WINDOW = 0x08000000
    subprocess.Popen(["cmd", "/c", "start", "", clean], creationflags=CREATE_NO_WINDOW)
    return {"opened": clean}
