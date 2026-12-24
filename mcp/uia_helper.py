#!/usr/bin/env python3
"""Compact Windows UI Automation (UIA) & per-window capture helper for Opensky MCP."""

import base64
import io
import json
import sys

import uiautomation as auto
import win32con
import win32gui
import win32process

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
    "TextControl": "Text",
}


def find_hwnd(hwnd=None, title=None):
    if hwnd:
        h = int(hwnd)
        if win32gui.IsWindow(h):
            return h
        raise RuntimeError(f"Window hwnd {h} not found.")
    if title:
        needle = title.lower()
        found = []

        def cb(h, _):
            if win32gui.IsWindowVisible(h):
                t = win32gui.GetWindowText(h) or ""
                if needle in t.lower():
                    found.append(h)

        win32gui.EnumWindows(cb, None)
        if found:
            return found[0]
        raise RuntimeError(f"No visible window matching '{title}'.")
    h = win32gui.GetForegroundWindow()
    if not h:
        raise RuntimeError("No foreground window found.")
    return h


def cmd_list_windows(_args):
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
        windows.append(
            {
                "hwnd": hwnd,
                "pid": pid,
                "title": title[:120],
                "class": win32gui.GetClassName(hwnd),
                "rect": [l, t, r, b],
            }
        )

    win32gui.EnumWindows(cb, None)
    return {"windows": windows}


def cmd_focus_window(args):
    hwnd = find_hwnd(args.get("hwnd"), args.get("title"))
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        # Windows occasionally blocks SetForegroundWindow; try ShowWindow.
        win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
    return {"focused": hwnd, "title": win32gui.GetWindowText(hwnd)}


def cmd_ui_tree(args):
    hwnd = find_hwnd(args.get("hwnd"), args.get("title"))
    max_depth = max(1, min(12, int(args.get("max_depth", 6))))
    max_items = max(10, min(300, int(args.get("max_items", 80))))
    include_text = bool(args.get("include_text", False))

    root = auto.ControlFromHandle(hwnd)
    if not root:
        raise RuntimeError(f"Could not attach UIA to hwnd {hwnd}.")

    items = []

    def walk(ctrl, depth):
        if depth > max_depth or len(items) >= max_items:
            return
        ctype_raw = ctrl.ControlTypeName
        ctype = INTERACTIVE_TYPES.get(ctype_raw)
        name = (ctrl.Name or "").strip()

        if ctype and (ctype != "Text" or (include_text and name)):
            if name or ctype in ("Edit", "Document", "ComboBox"):
                rect = ctrl.BoundingRectangle
                if rect.width() > 0 and rect.height() > 0:
                    entry = {
                        "id": len(items) + 1,
                        "type": ctype,
                        "name": name[:100],
                        "rect": [rect.left, rect.top, rect.right, rect.bottom],
                    }
                    if ctype in ("Edit", "Document", "ComboBox"):
                        try:
                            vp = ctrl.GetValuePattern()
                            if vp:
                                val = (vp.Value or "").strip()
                                if val:
                                    entry["value"] = val[:120]
                        except Exception:
                            pass
                    items.append(entry)

        if len(items) >= max_items:
            return
        try:
            for child in ctrl.GetChildren():
                walk(child, depth + 1)
                if len(items) >= max_items:
                    break
        except Exception:
            pass

    walk(root, 0)
    return {
        "hwnd": hwnd,
        "title": win32gui.GetWindowText(hwnd),
        "count": len(items),
        "elements": items,
    }


def _find_control(root, name, control_type=None, max_depth=8):
    needle = (name or "").strip().lower()
    ctype_needle = (control_type or "").strip().lower()
    exact = None
    partial = None

    def walk(ctrl, depth):
        nonlocal exact, partial
        if depth > max_depth or exact is not None:
            return
        cname = (ctrl.Name or "").strip()
        ctype = INTERACTIVE_TYPES.get(ctrl.ControlTypeName, ctrl.ControlTypeName)
        type_ok = not ctype_needle or ctype_needle in ctype.lower()
        if type_ok and needle:
            low = cname.lower()
            if low == needle:
                exact = ctrl
                return
            if needle in low and partial is None:
                partial = ctrl
        try:
            for child in ctrl.GetChildren():
                walk(child, depth + 1)
                if exact is not None:
                    return
        except Exception:
            pass

    walk(root, 0)
    return exact or partial


def cmd_ui_action(args):
    hwnd = find_hwnd(args.get("hwnd"), args.get("title"))
    name = args.get("name", "")
    control_type = args.get("control_type")
    action = (args.get("action") or "invoke").lower()
    value = args.get("value")

    root = auto.ControlFromHandle(hwnd)
    ctrl = _find_control(root, name, control_type)
    if not ctrl:
        raise RuntimeError(f"Element '{name}' not found in window '{win32gui.GetWindowText(hwnd)}'.")

    method_used = None
    if action == "focus":
        ctrl.SetFocus()
        method_used = "uia_focus"
    elif action == "set_value":
        if value is None:
            raise RuntimeError("value is required for set_value.")
        try:
            vp = ctrl.GetValuePattern()
            vp.SetValue(str(value))
            method_used = "uia_value_pattern"
        except Exception:
            ctrl.SetFocus()
            auto.SendKeys("{Ctrl}a" + str(value), waitTime=0.05)
            method_used = "focus_and_sendkeys"
    elif action in ("invoke", "click"):
        try:
            ip = ctrl.GetInvokePattern()
            ip.Invoke()
            method_used = "uia_invoke"
        except Exception:
            try:
                sp = ctrl.GetSelectionItemPattern()
                sp.Select()
                method_used = "uia_select"
            except Exception:
                ctrl.Click(simulateMove=False)
                method_used = "uia_click_center"
    else:
        raise RuntimeError(f"Unsupported ui_action: {action}")

    return {
        "ok": True,
        "action": action,
        "method": method_used,
        "element": {
            "type": INTERACTIVE_TYPES.get(ctrl.ControlTypeName, ctrl.ControlTypeName),
            "name": (ctrl.Name or "").strip()[:100],
        },
    }


def cmd_window_screenshot(args):
    import mss
    from PIL import Image

    hwnd = find_hwnd(args.get("hwnd"), args.get("title"))
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    w, h = max(1, r - l), max(1, b - t)
    with mss.mss() as sct:
        shot = sct.grab({"left": l, "top": t, "width": w, "height": h})
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        k = min(1.0, 1280.0 / max(img.width, img.height))
        if k < 1.0:
            img = img.resize(
                (max(1, round(img.width * k)), max(1, round(img.height * k))),
                Image.BILINEAR,
            )
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=75)
        return {
            "hwnd": hwnd,
            "title": win32gui.GetWindowText(hwnd),
            "rect": [l, t, r, b],
            "mimeType": "image/jpeg",
            "data": base64.b64encode(buf.getvalue()).decode("ascii"),
        }


COMMANDS = {
    "list_windows": cmd_list_windows,
    "focus_window": cmd_focus_window,
    "ui_tree": cmd_ui_tree,
    "ui_action": cmd_ui_action,
    "window_screenshot": cmd_window_screenshot,
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.stderr.write(f"Usage: {sys.argv[0]} <{'|'.join(COMMANDS)}> [json_args]\n")
        sys.exit(2)
    cmd = sys.argv[1]
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    try:
        res = COMMANDS[cmd](args)
        sys.stdout.write(json.dumps(res, ensure_ascii=False))
    except Exception as exc:
        sys.stdout.write(json.dumps({"error": str(exc)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
