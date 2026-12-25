"""Windows desktop primitives: windows, UI Automation, real input, and screen capture.

All coordinates are physical screen pixels (uiautomation enables per-monitor
DPI awareness on import), matching the exact coordinates UIA returns.
"""

import base64
import ctypes
import io
import os
import subprocess
import threading
import time
from ctypes import wintypes

import uiautomation as auto  # noqa: F401  (import sets DPI awareness first)
from uiautomation import uiautomation as _uia
import win32con
import win32gui
import win32process

# Per-thread storage for COM cache requests and screenshot objects.
_THREAD_LOCAL = threading.local()

user32 = ctypes.windll.user32

# Only ONE real mouse and ONE real keyboard exist: hold this lock during real input
# so different agents never mix clicks or keystrokes together.
INPUT_LOCK = threading.RLock()

# Set while the killswitch is ON so real-input loops stop immediately mid-action.
STOP = threading.Event()


class Interrupted(RuntimeError):
    """Raised when the killswitch interrupts a real mouse/keyboard action."""
    pass


def _check_stop():
    if STOP.is_set():
        raise Interrupted("Interrupted by the killswitch.")


# Friendly names for UI Automation control types we expose to agents.
INTERACTIVE_TYPES = {
    "ButtonControl": "Button",
    "EditControl": "Edit",
    "DocumentControl": "Document",
    "HyperlinkControl": "Link",
    "TabItemControl": "Tab",
    "MenuItemControl": "MenuItem",
    "ComboBoxControl": "ComboBox",
    "CheckBoxControl": "CheckBox",
    "RadioButtonControl": "RadioButton",
    "ListItemControl": "ListItem",
    "TreeItemControl": "TreeItem",
    "DataItemControl": "DataItem",
    "SplitButtonControl": "SplitButton",
    "SliderControl": "Slider",
    "TextControl": "Text",
}

# Controls that may hold editable text values (returned as "value" in ui_tree).
VALUE_TYPES = ("Edit", "Document", "ComboBox")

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


# ------------------------------------------------------------ UIA cache helpers

def _uia_client():
    return _uia._AutomationClient.instance()


def _cache_request(client):
    """Build (once per thread) a UIA CacheRequest for Name, ControlType, and Rect."""
    request = getattr(_THREAD_LOCAL, "cache_request", None)
    if request is None:
        request = client.IUIAutomation.CreateCacheRequest()
        request.AddProperty(auto.PropertyId.NameProperty)
        request.AddProperty(auto.PropertyId.ControlTypeProperty)
        request.AddProperty(auto.PropertyId.BoundingRectangleProperty)
        _THREAD_LOCAL.cache_request = request
    return request


def _cached_children(element):
    """Fetch direct children in one fast COM call, or return None if unsupported."""
    try:
        client = _uia_client()
        found = element.FindAllBuildCache(2, client.IUIAutomation.ControlViewCondition, _cache_request(client))
        return [found.GetElement(i) for i in range(found.Length)]
    except Exception:
        return None


def _live_children(element):
    """Fallback when an app does not support fast cached UIA queries."""
    try:
        control = auto.Control.CreateControlFromElement(element)
        if control is None:
            return []
        return [child.Element for child in control.GetChildren()]
    except Exception:
        return []


# ------------------------------------------------------------ screen & windows

def virtual_screen():
    """Return (left, top, width, height) covering all monitors."""
    left = user32.GetSystemMetrics(76)
    top = user32.GetSystemMetrics(77)
    width = user32.GetSystemMetrics(78)
    height = user32.GetSystemMetrics(79)
    return (left, top, width, height)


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
                window_text = (win32gui.GetWindowText(handle) or "").lower()
                if needle in window_text:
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
            return  # Skip FreeRoam's own overlay window.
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
        # Windows blocks background apps from stealing focus unless they sent the
        # last input event. A zero-distance mouse move satisfies that rule without
        # triggering Alt-key menu mode.
        _send_input(_make_mouse_input(MOUSEEVENTF_MOVE))
        if not user32.SetForegroundWindow(hwnd):
            # Fallback: temporarily attach our thread input queue to the foreground window.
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


# ------------------------------------------------------------ UI Automation

def _control_rect(ctrl):
    r = ctrl.BoundingRectangle
    return [r.left, r.top, r.right, r.bottom]


def _read_element_info(element):
    """Read (control_type_name, name, rect, live_ctrl) from a UIA element.

    Tries fast cached properties first, then falls back to the live COM object.
    """
    try:
        ctype_name = auto.ControlTypeNames.get(element.CachedControlType, "")
        name = (element.CachedName or "").strip()
        r = element.CachedBoundingRectangle
        return ctype_name, name, [r.left, r.top, r.right, r.bottom], None
    except Exception:
        control = auto.Control.CreateControlFromElement(element)
        if control is None:
            return None
        r = control.BoundingRectangle
        return control.ControlTypeName, (control.Name or "").strip(), [r.left, r.top, r.right, r.bottom], control


def ui_tree(hwnd, max_depth=6, max_items=80, include_text=False):
    """Return a compact list of interactive controls inside a window.

    Returns (json_result, controls_by_id) where `controls_by_id` holds live UIA
    objects valid on the calling agent's worker thread.
    """
    max_depth = max(1, min(12, int(max_depth)))
    max_items = max(10, min(300, int(max_items)))
    root = auto.ControlFromHandle(hwnd)
    if not root:
        raise RuntimeError(f"UIA cannot attach to hwnd {hwnd}.")

    items = []
    controls_by_id = {}

    def walk(element, depth):
        if depth > max_depth or len(items) >= max_items:
            return

        info = _read_element_info(element)
        if info is None:
            return
        ctype_name, name, rect, control = info
        left, top, right, bottom = rect

        # Decide if this element is useful to show the AI agent.
        friendly_type = INTERACTIVE_TYPES.get(ctype_name)
        is_text_allowed = friendly_type != "Text" or (include_text and bool(name))
        is_named_or_input = bool(name) or friendly_type in VALUE_TYPES
        has_visible_size = right > left and bottom > top

        if friendly_type and is_text_allowed and is_named_or_input and has_visible_size:
            element_id = len(items) + 1
            entry = {"id": element_id, "type": friendly_type, "name": name[:100], "rect": rect}

            if control is None:
                control = auto.Control.CreateControlFromElement(element)

            # Read current text value for Edit / Document / ComboBox fields.
            if friendly_type in VALUE_TYPES and control is not None:
                try:
                    value = (control.GetValuePattern().Value or "").strip()
                    if value:
                        entry["value"] = value[:120]
                except Exception:
                    pass

            items.append(entry)
            if control is not None:
                controls_by_id[element_id] = control

        if len(items) >= max_items or depth >= max_depth:
            return

        # Fetch children in one fast call when supported; fall back otherwise.
        children = _cached_children(element)
        if children is None:
            children = _live_children(element)
        for child_element in children:
            walk(child_element, depth + 1)
            if len(items) >= max_items:
                break

    walk(root.Element, 0)
    result = {
        "hwnd": hwnd,
        "title": window_title(hwnd),
        "count": len(items),
        "elements": items,
    }
    return result, controls_by_id


def _find_exact_fast(hwnd, name, ctype_needle):
    """Fast exact-name lookup using one native UIA property query."""
    clean_name = (name or "").strip()
    needle = clean_name.lower()
    if not needle:
        return None
    try:
        client = _uia_client()
        condition = client.IUIAutomation.CreatePropertyConditionEx(auto.PropertyId.NameProperty, clean_name, 1)
        root = auto.ControlFromHandle(hwnd)
        if not root:
            return None
        matches = root.Element.FindAll(4, condition)
        for i in range(matches.Length):
            control = auto.Control.CreateControlFromElement(matches.GetElement(i))
            if control is None:
                continue
            ctype = INTERACTIVE_TYPES.get(control.ControlTypeName, control.ControlTypeName)
            if ctype_needle and ctype_needle not in ctype.lower():
                continue
            if (control.Name or "").strip().lower() == needle:
                return control
    except Exception:
        return None
    return None


def find_control(hwnd, name, control_type=None, max_depth=10):
    """Find a control by exact name first, then fall back to a partial tree search."""
    needle = (name or "").strip().lower()
    ctype_needle = (control_type or "").strip().lower()

    # Step 1: Try the fast native exact-name query.
    fast_match = _find_exact_fast(hwnd, name, ctype_needle)
    if fast_match is not None:
        return fast_match

    # Step 2: Fall back to walking the control tree for exact or partial matches.
    root = auto.ControlFromHandle(hwnd)
    exact_match = None
    partial_match = None

    def walk(control, depth):
        nonlocal exact_match, partial_match
        if depth > max_depth or exact_match is not None:
            return
        control_name = (control.Name or "").strip().lower()
        ctype = INTERACTIVE_TYPES.get(control.ControlTypeName, control.ControlTypeName)
        type_ok = not ctype_needle or ctype_needle in ctype.lower()

        if needle and type_ok:
            if control_name == needle:
                exact_match = control
                return
            if needle in control_name and partial_match is None:
                partial_match = control
        try:
            for child in control.GetChildren():
                walk(child, depth + 1)
                if exact_match is not None:
                    return
        except Exception:
            pass

    walk(root, 0)
    found = exact_match or partial_match
    if found is None:
        raise RuntimeError(f"Element '{name}' not found in '{window_title(hwnd)}'.")
    return found


def describe(control):
    return {
        "type": INTERACTIVE_TYPES.get(control.ControlTypeName, control.ControlTypeName),
        "name": (control.Name or "").strip()[:100],
        "rect": _control_rect(control),
    }


def control_rect(control):
    return _control_rect(control)


def act_on_control(control, action, value=None):
    """Perform a semantic UIA action without touching the real mouse when possible."""
    action = (action or "invoke").lower()

    if action == "focus":
        control.SetFocus()
        return "uia_focus"

    if action == "hover":
        return "virtual_hover"

    if action == "set_value":
        if value is None:
            raise RuntimeError("value is required for set_value.")
        try:
            control.GetValuePattern().SetValue(str(value))
            return "uia_value_pattern"
        except Exception:
            # Fallback: focus the field, select all, and type with the real keyboard.
            with INPUT_LOCK:
                control.SetFocus()
                send_keys("ctrl+a")
                type_text(str(value))
            return "focus_and_type"

    if action in ("invoke", "click"):
        patterns = (
            ("GetInvokePattern", "Invoke", "uia_invoke"),
            ("GetSelectionItemPattern", "Select", "uia_select"),
            ("GetTogglePattern", "Toggle", "uia_toggle"),
            ("GetExpandCollapsePattern", "Expand", "uia_expand"),
        )
        for getter_name, method_name, label in patterns:
            try:
                pattern = getattr(control, getter_name)()
                if pattern:
                    getattr(pattern, method_name)()
                    return label
            except Exception:
                continue

        # Last resort: click the center of the element with the real mouse.
        left, top, right, bottom = _control_rect(control)
        click((left + right) // 2, (top + bottom) // 2)
        return "real_click_center"

    raise RuntimeError(f"Unsupported UIA action: {action}")


# ------------------------------------------------------------ Win32 SendInput structs
# Windows requires these exact C structs to simulate real mouse and keyboard events.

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
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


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
        _check_stop()
        saved_pos = real_cursor()
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.01)
        for _ in range(clicks):
            _check_stop()
            _send_input(_make_mouse_input(down_flag), _make_mouse_input(up_flag))
            time.sleep(0.02)
        if restore:
            time.sleep(0.02)
            user32.SetCursorPos(*saved_pos)


def scroll(dy, x=None, y=None):
    """Scroll the mouse wheel (dy > 0 scrolls down, dy < 0 scrolls up)."""
    with INPUT_LOCK:
        _check_stop()
        saved_pos = real_cursor()
        has_point = x is not None and y is not None
        if has_point:
            user32.SetCursorPos(int(x), int(y))

        # Windows wheel uses 120 units per notch; negative values scroll down.
        notches = int(round(-float(dy) / 100.0)) or (-1 if dy > 0 else 1)
        _send_input(_make_mouse_input(MOUSEEVENTF_WHEEL, notches * 120))
        time.sleep(0.015)

        if has_point:
            user32.SetCursorPos(*saved_pos)


def _utf16_units(char):
    """Encode a character as little-endian UTF-16 code units for KEYEVENTF_UNICODE."""
    raw = char.encode("utf-16-le")
    return [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]


def type_text(text):
    """Type Unicode text character by character, checking the killswitch in between."""
    with INPUT_LOCK:
        for char in str(text):
            _check_stop()
            if char == "\n":
                send_keys("enter")
                continue
            for code_unit in _utf16_units(char):
                key_down = _make_key_input(scan=code_unit, flags=KEYEVENTF_UNICODE)
                key_up = _make_key_input(scan=code_unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
                _send_input(key_down, key_up)
            time.sleep(0.004)


def _lookup_vk(name):
    """Convert a key name like 'ctrl' or 'a' to a Windows virtual key code."""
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
        _check_stop()
        downs = []
        ups = []
        for vk in keys:
            ext_flag = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_KEYS else 0
            downs.append(_make_key_input(vk=vk, flags=ext_flag))
        for vk in reversed(keys):
            ext_flag = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_KEYS else 0
            ups.append(_make_key_input(vk=vk, flags=ext_flag | KEYEVENTF_KEYUP))
        _send_input(*downs, *ups)
        time.sleep(0.01)


# ------------------------------------------------------------ open & screenshot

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

    # App name registered in Windows App Paths (e.g. notepad, calc, chrome).
    CREATE_NO_WINDOW = 0x08000000
    subprocess.Popen(["cmd", "/c", "start", "", clean], creationflags=CREATE_NO_WINDOW)
    return {"opened": clean}


def capture(rect=None, max_side=1280, quality=75):
    """Capture the whole desktop or a window rectangle as a base64 JPEG."""
    import mss
    from PIL import Image

    sct = getattr(_THREAD_LOCAL, "mss", None)
    if sct is None:
        sct = mss.mss()
        _THREAD_LOCAL.mss = sct

    if rect is None:
        monitor = sct.monitors[0]
        box = {
            "left": monitor["left"],
            "top": monitor["top"],
            "width": monitor["width"],
            "height": monitor["height"],
        }
    else:
        left, top, right, bottom = rect
        box = {
            "left": left,
            "top": top,
            "width": max(1, right - left),
            "height": max(1, bottom - top),
        }

    raw_shot = sct.grab(box)
    image = Image.frombytes("RGB", raw_shot.size, raw_shot.bgra, "raw", "BGRX")

    scale = min(1.0, float(max_side) / max(image.width, image.height))
    if scale < 1.0:
        new_size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        image = image.resize(new_size, Image.BILINEAR)

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)

    return {
        "mimeType": "image/jpeg",
        "data": base64.b64encode(buffer.getvalue()).decode("ascii"),
        "rect": [box["left"], box["top"], box["left"] + box["width"], box["top"] + box["height"]],
        "scale": round(scale, 4),
    }
