"""Windows UI Automation (UIA) wrapper built on top of `uiautomation`.

Reads buttons, fields, tabs, and links from any window and triggers semantic
actions (invoke, set_value, focus) without moving the user's real mouse.
"""

import threading

import uiautomation as auto
from uiautomation import uiautomation as _uia

from .win32_input import INPUT_LOCK, click, send_keys, type_text, window_title

# Each worker thread caches its own COM CacheRequest here.
_THREAD_LOCAL = threading.local()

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

VALUE_TYPES = ("Edit", "Document", "ComboBox")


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


def control_rect(control):
    r = control.BoundingRectangle
    return [r.left, r.top, r.right, r.bottom]


def focused_control_rect():
    """Return the bounding rect of the currently focused UIA control, or None."""
    try:
        return control_rect(auto.GetFocusedControl())
    except Exception:
        return None


def describe(control):
    return {
        "type": INTERACTIVE_TYPES.get(control.ControlTypeName, control.ControlTypeName),
        "name": (control.Name or "").strip()[:100],
        "rect": control_rect(control),
    }


def _read_element_info(element):
    """Read (control_type_name, name, rect, live_ctrl) from a UIA element."""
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
    """Return a compact list of interactive controls inside a window."""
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

        friendly_type = INTERACTIVE_TYPES.get(ctype_name)
        is_text_allowed = friendly_type != "Text" or (include_text and bool(name))
        is_named_or_input = bool(name) or friendly_type in VALUE_TYPES
        has_visible_size = right > left and bottom > top

        if friendly_type and is_text_allowed and is_named_or_input and has_visible_size:
            element_id = len(items) + 1
            entry = {"id": element_id, "type": friendly_type, "name": name[:100], "rect": rect}

            if control is None:
                control = auto.Control.CreateControlFromElement(element)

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

        children = _cached_children(element)
        if children is None:
            children = _live_children(element)
        for child_element in children:
            walk(child_element, depth + 1)
            if len(items) >= max_items:
                break

    walk(root.Element, 0)
    return {
        "hwnd": hwnd,
        "title": window_title(hwnd),
        "count": len(items),
        "elements": items,
    }, controls_by_id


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

    fast_match = _find_exact_fast(hwnd, name, ctype_needle)
    if fast_match is not None:
        return fast_match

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

        left, top, right, bottom = control_rect(control)
        click((left + right) // 2, (top + bottom) // 2)
        return "real_click_center"

    raise RuntimeError(f"Unsupported UIA action: {action}")
