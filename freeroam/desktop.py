"""Windows desktop primitives: windows, UI Automation, real input, capture.

Coordinates are physical screen pixels (the process is per-monitor DPI aware:
`uiautomation` sets it on import), the same space UIA rects use.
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

_UIA_TLS = threading.local()


def _uia_client():
    return _uia._AutomationClient.instance()


def _cache_request(ac):
    """Per-thread UIA CacheRequest: Name, ControlType and rect fetched in one go."""
    req = getattr(_UIA_TLS, "cache_request", None)
    if req is None:
        req = ac.IUIAutomation.CreateCacheRequest()
        for pid in (auto.PropertyId.NameProperty, auto.PropertyId.ControlTypeProperty,
                    auto.PropertyId.BoundingRectangleProperty):
            req.AddProperty(pid)
        _UIA_TLS.cache_request = req
    return req


def _cached_children(el):
    """Direct children of an IUIAutomationElement in one COM call, or None if the
    provider doesn't support FindAllBuildCache."""
    try:
        ac = _uia_client()
        arr = el.FindAllBuildCache(2, ac.IUIAutomation.ControlViewCondition, _cache_request(ac))
        return [arr.GetElement(i) for i in range(arr.Length)]
    except Exception:
        return None


def _live_children(el):
    try:
        ctrl = auto.Control.CreateControlFromElement(el)
        if ctrl is None:
            return []
        return [child.Element for child in ctrl.GetChildren()]
    except Exception:
        return []

user32 = ctypes.windll.user32

# One real mouse and one keyboard: every real-input operation holds this lock,
# so agents never interleave clicks or keystrokes.
INPUT_LOCK = threading.RLock()

# Set while the killswitch is engaged: real-input primitives check it between
# steps and bail out instead of finishing a click or a long typed string.
STOP = threading.Event()


class Interrupted(RuntimeError):
    pass


def _check_stop():
    if STOP.is_set():
        raise Interrupted("Interrupted by the killswitch.")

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
VALUE_TYPES = ("Edit", "Document", "ComboBox")


def virtual_screen():
    """(left, top, width, height) of the whole desktop across monitors."""
    return (
        user32.GetSystemMetrics(76),
        user32.GetSystemMetrics(77),
        user32.GetSystemMetrics(78),
        user32.GetSystemMetrics(79),
    )


# ---------------------------------------------------------------- windows


def find_hwnd(hwnd=None, title=None):
    if hwnd:
        h = int(hwnd)
        if win32gui.IsWindow(h):
            return h
        raise RuntimeError(f"Window hwnd {h} not found.")
    if title:
        needle = str(title).lower()
        found = []

        def cb(h, _):
            if win32gui.IsWindowVisible(h) and needle in (win32gui.GetWindowText(h) or "").lower():
                found.append(h)

        win32gui.EnumWindows(cb, None)
        if found:
            return found[0]
        raise RuntimeError(f"No visible window title contains '{title}'.")
    h = win32gui.GetForegroundWindow()
    if not h:
        raise RuntimeError("No foreground window.")
    return h


def list_windows():
    me = os.getpid()
    windows = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = (win32gui.GetWindowText(hwnd) or "").strip()
        if not title:
            return
        l, t, r, b = win32gui.GetWindowRect(hwnd)
        if r - l < 40 or b - t < 40:
            return
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid == me:
            return  # the overlay itself
        windows.append(
            {
                "hwnd": hwnd,
                "pid": pid,
                "title": title[:120],
                "class": win32gui.GetClassName(hwnd),
                "rect": [l, t, r, b],
                "minimized": bool(win32gui.IsIconic(hwnd)),
            }
        )

    win32gui.EnumWindows(cb, None)
    return windows


def focus_window(hwnd):
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    if user32.GetForegroundWindow() != hwnd:
        # Windows lets a process change the foreground window only if it sent
        # the last input event: a zero mouse move counts and, unlike the usual
        # Alt tap, doesn't put the target in menu mode (which eats a key).
        _send(_mouse(0x0001))
        if not user32.SetForegroundWindow(hwnd):
            fg = user32.GetForegroundWindow()
            fg_tid = user32.GetWindowThreadProcessId(fg, None)
            me = ctypes.windll.kernel32.GetCurrentThreadId()
            user32.AttachThreadInput(me, fg_tid, True)
            try:
                user32.SetForegroundWindow(hwnd)
                user32.BringWindowToTop(hwnd)
            finally:
                user32.AttachThreadInput(me, fg_tid, False)
        time.sleep(0.03)
    return {"focused": hwnd, "title": win32gui.GetWindowText(hwnd), "foreground": user32.GetForegroundWindow() == hwnd}


def is_foreground(hwnd):
    return user32.GetForegroundWindow() == int(hwnd)


def window_title(hwnd):
    try:
        return win32gui.GetWindowText(hwnd)
    except Exception:
        return ""


def window_rect(hwnd):
    return list(win32gui.GetWindowRect(hwnd))


# ---------------------------------------------------------------- UIA


def _rect(ctrl):
    r = ctrl.BoundingRectangle
    return [r.left, r.top, r.right, r.bottom]


def _item_info(el):
    """Read (control_type_name, name, rect, live_ctrl) from a UIA element.
    Tries fast cached properties first, then falls back to the live object."""
    try:
        ctype_name = auto.ControlTypeNames.get(el.CachedControlType, "")
        name = (el.CachedName or "").strip()
        r = el.CachedBoundingRectangle
        return ctype_name, name, [r.left, r.top, r.right, r.bottom], None
    except Exception:
        ctrl = auto.Control.CreateControlFromElement(el)
        if ctrl is None:
            return None
        r = ctrl.BoundingRectangle
        return ctrl.ControlTypeName, (ctrl.Name or "").strip(), [r.left, r.top, r.right, r.bottom], ctrl


def ui_tree(hwnd, max_depth=6, max_items=80, include_text=False):
    """Compact list of interactive controls. Returns (result, controls) where
    controls maps element id -> live UIA control (valid on this thread).
    Children are fetched with FindAllBuildCache (one COM call per node) and the
    cached properties are used; providers that don't support it fall back to
    the classic GetChildren walk."""
    max_depth = max(1, min(12, int(max_depth)))
    max_items = max(10, min(300, int(max_items)))
    root = auto.ControlFromHandle(hwnd)
    if not root:
        raise RuntimeError(f"UIA cannot attach to hwnd {hwnd}.")
    items, controls = [], {}

    def walk(el, depth):
        if depth > max_depth or len(items) >= max_items:
            return
        info = _item_info(el)
        if info is None:
            return
        ctype_name, name, rect, ctrl = info
        l, t, rr, b = rect
        ctype = INTERACTIVE_TYPES.get(ctype_name)
        is_text_ok = ctype != "Text" or (include_text and name)
        is_named_or_input = bool(name) or ctype in VALUE_TYPES
        if ctype and is_text_ok and is_named_or_input and rr > l and b > t:
            eid = len(items) + 1
            entry = {"id": eid, "type": ctype, "name": name[:100], "rect": rect}
            if ctrl is None:
                ctrl = auto.Control.CreateControlFromElement(el)
            if ctype in VALUE_TYPES and ctrl is not None:
                try:
                    val = (ctrl.GetValuePattern().Value or "").strip()
                    if val:
                        entry["value"] = val[:120]
                except Exception:
                    pass
            items.append(entry)
            if ctrl is not None:
                controls[eid] = ctrl
        if len(items) >= max_items or depth >= max_depth:
            return
        kids = _cached_children(el)
        if kids is None:
            kids = _live_children(el)
        for child_el in kids:
            walk(child_el, depth + 1)
            if len(items) >= max_items:
                break

    walk(root.Element, 0)
    return {"hwnd": hwnd, "title": window_title(hwnd), "count": len(items), "elements": items}, controls


def _find_exact(hwnd, name, ctype_needle):
    """Exact (case-insensitive) name match through a native UIA property search:
    one COM call instead of walking the tree node by node."""
    needle = (name or "").strip().lower()
    if not needle:
        return None
    try:
        ac = _uia_client()
        cond = ac.IUIAutomation.CreatePropertyConditionEx(auto.PropertyId.NameProperty, (name or "").strip(), 1)
        root = auto.ControlFromHandle(hwnd)
        if not root:
            return None
        arr = root.Element.FindAll(4, cond)
        for i in range(arr.Length):
            ctrl = auto.Control.CreateControlFromElement(arr.GetElement(i))
            if ctrl is None:
                continue
            ctype = INTERACTIVE_TYPES.get(ctrl.ControlTypeName, ctrl.ControlTypeName)
            if ctype_needle and ctype_needle not in ctype.lower():
                continue
            if (ctrl.Name or "").strip().lower() == needle:
                return ctrl
    except Exception:
        return None
    return None


def find_control(hwnd, name, control_type=None, max_depth=10):
    needle = (name or "").strip().lower()
    ctype_needle = (control_type or "").strip().lower()
    found = _find_exact(hwnd, name, ctype_needle)
    if found is not None:
        return found
    root = auto.ControlFromHandle(hwnd)
    exact, partial = None, None

    def walk(ctrl, depth):
        nonlocal exact, partial
        if depth > max_depth or exact is not None:
            return
        cname = (ctrl.Name or "").strip().lower()
        ctype = INTERACTIVE_TYPES.get(ctrl.ControlTypeName, ctrl.ControlTypeName)
        if needle and (not ctype_needle or ctype_needle in ctype.lower()):
            if cname == needle:
                exact = ctrl
                return
            if needle in cname and partial is None:
                partial = ctrl
        try:
            for child in ctrl.GetChildren():
                walk(child, depth + 1)
                if exact is not None:
                    return
        except Exception:
            pass

    walk(root, 0)
    found = exact or partial
    if not found:
        raise RuntimeError(f"Element '{name}' not found in '{window_title(hwnd)}'.")
    return found


def describe(ctrl):
    return {
        "type": INTERACTIVE_TYPES.get(ctrl.ControlTypeName, ctrl.ControlTypeName),
        "name": (ctrl.Name or "").strip()[:100],
        "rect": _rect(ctrl),
    }


def control_rect(ctrl):
    return _rect(ctrl)


def act_on_control(ctrl, action, value=None):
    """Semantic action. invoke/set_value/focus/select never touch the real mouse;
    'click' falls back to a real click at the element's center."""
    action = (action or "invoke").lower()
    if action == "focus":
        ctrl.SetFocus()
        return "uia_focus"
    if action == "hover":
        return "virtual_hover"
    if action == "set_value":
        if value is None:
            raise RuntimeError("value is required for set_value.")
        try:
            ctrl.GetValuePattern().SetValue(str(value))
            return "uia_value_pattern"
        except Exception:
            with INPUT_LOCK:
                ctrl.SetFocus()
                send_keys("ctrl+a")
                type_text(str(value))
            return "focus_and_type"
    if action in ("invoke", "click"):
        for getter, method, label in (
            ("GetInvokePattern", "Invoke", "uia_invoke"),
            ("GetSelectionItemPattern", "Select", "uia_select"),
            ("GetTogglePattern", "Toggle", "uia_toggle"),
            ("GetExpandCollapsePattern", "Expand", "uia_expand"),
        ):
            try:
                pattern = getattr(ctrl, getter)()
                if pattern:
                    getattr(pattern, method)()
                    return label
            except Exception:
                continue
        l, t, r, b = _rect(ctrl)
        click((l + r) // 2, (t + b) // 2)
        return "real_click_center"
    raise RuntimeError(f"Unsupported UIA action: {action}")


# ---------------------------------------------------------------- real input


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _send(*inputs):
    arr = (_INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))


def _mouse(flags, data=0):
    i = _INPUT(type=0)
    i.u.mi = _MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
    return i


def _key(vk=0, scan=0, flags=0):
    i = _INPUT(type=1)
    i.u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


def real_cursor():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def click(x, y, button="left", count=1, restore=True):
    down, up = (0x0008, 0x0010) if button == "right" else (0x0002, 0x0004)
    with INPUT_LOCK:
        _check_stop()
        saved = real_cursor()
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.01)
        for _ in range(max(1, min(3, int(count)))):
            _check_stop()
            _send(_mouse(down), _mouse(up))
            time.sleep(0.02)
        if restore:
            time.sleep(0.02)
            user32.SetCursorPos(*saved)


def scroll(dy, x=None, y=None):
    with INPUT_LOCK:
        _check_stop()
        saved = real_cursor()
        if x is not None and y is not None:
            user32.SetCursorPos(int(x), int(y))
        # positive dy = down; one wheel notch is 120
        notches = int(round(-float(dy) / 100.0)) or (-1 if dy > 0 else 1)
        _send(_mouse(0x0800, notches * 120))
        time.sleep(0.015)
        if x is not None and y is not None:
            user32.SetCursorPos(*saved)


def type_text(text):
    with INPUT_LOCK:
        for ch in str(text):
            _check_stop()
            if ch == "\n":
                send_keys("enter")
                continue
            for unit in _utf16(ch):
                _send(_key(scan=unit, flags=0x0004), _key(scan=unit, flags=0x0004 | 0x0002))
            time.sleep(0.004)


def _utf16(ch):
    b = ch.encode("utf-16-le")
    return [int.from_bytes(b[i:i + 2], "little") for i in range(0, len(b), 2)]


VK = {
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "meta": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "capslock": 0x14, "printscreen": 0x2C, "menu": 0x5D,
}
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
EXTENDED = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x26, 0x28, 0x25, 0x27, 0x5B, 0x5D}


def _vk(name):
    n = name.strip().lower()
    if n in VK:
        return VK[n]
    if len(n) == 1:
        res = user32.VkKeyScanW(ord(n))
        if res == -1:
            raise RuntimeError(f"Unknown key: {name}")
        return res & 0xFF
    raise RuntimeError(f"Unknown key: {name}")


def send_keys(chord):
    """'ctrl+c', 'enter', 'alt+tab', 'ctrl+shift+esc'..."""
    keys = [_vk(k) for k in str(chord).replace(" ", "").split("+") if k]
    if not keys:
        raise RuntimeError("Empty key combination.")
    with INPUT_LOCK:
        _check_stop()
        downs = [_key(vk=k, flags=0x0001 if k in EXTENDED else 0) for k in keys]
        ups = [_key(vk=k, flags=(0x0001 if k in EXTENDED else 0) | 0x0002) for k in reversed(keys)]
        _send(*downs, *ups)
        time.sleep(0.01)


# ---------------------------------------------------------------- open & capture

KNOWN_FOLDERS = {
    "desktop": "Desktop", "documents": "Documents", "downloads": "Downloads", "pictures": "Pictures",
    "music": "Music", "videos": "Videos", "home": "",
}


def open_target(target):
    t = str(target or "").strip()
    if not t:
        raise RuntimeError("Say what to open (folder, file, URL or app).")
    key = t.lower()
    if key in KNOWN_FOLDERS:
        path = os.path.join(os.path.expanduser("~"), KNOWN_FOLDERS[key])
        os.startfile(path)
        return {"opened": path}
    if os.path.exists(t) or "://" in t:
        os.startfile(t)
        return {"opened": t}
    # App name or command registered in App Paths (notepad, calc, chrome, code...)
    subprocess.Popen(["cmd", "/c", "start", "", t], creationflags=0x08000000)
    return {"opened": t}


def capture(rect=None, max_side=1280, quality=75):
    import mss
    from PIL import Image

    sct = getattr(_UIA_TLS, "mss", None)
    if sct is None:
        sct = mss.mss()
        _UIA_TLS.mss = sct
    if rect is None:
        mon = sct.monitors[0]
        box = {"left": mon["left"], "top": mon["top"], "width": mon["width"], "height": mon["height"]}
    else:
        l, t, r, b = rect
        box = {"left": l, "top": t, "width": max(1, r - l), "height": max(1, b - t)}
    shot = sct.grab(box)
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    k = min(1.0, float(max_side) / max(img.width, img.height))
    if k < 1.0:
        img = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return {
        "mimeType": "image/jpeg",
        "data": base64.b64encode(buf.getvalue()).decode("ascii"),
        "rect": [box["left"], box["top"], box["left"] + box["width"], box["top"] + box["height"]],
        "scale": round(k, 4),
    }
