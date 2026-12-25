"""The MCP tools: definitions (served to the bridge) and handlers (run on the
calling agent's worker thread)."""

import json
import re
import time
from pathlib import Path

import uiautomation as auto

from . import desktop
from .agents import AgentBlocked

PLUGINS_DIR = Path(__file__).resolve().parent.parent / "hub" / "plugins"

AGENT = {"type": "string", "description": "YOUR agent name (from roam_join). Always pass it: each name has its own cursor."}
WIN = {
    "hwnd": {"type": "number", "description": "Window (from roam_windows)"},
    "title": {"type": "string", "description": "Substring of the window title"},
}


def _obj(props, required=()):
    p = {"agent": AGENT, **props}
    return {"type": "object", "properties": p, **({"required": list(required)} if required else {})}


TOOLS = [
    {"name": "roam_join", "description": "Join FreeRoam as an agent with your own colored cursor on screen. "
     "Call it first with a unique name (e.g. 'Gemini-Research'), then pass agent=<name> in EVERY call.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "color": {"type": "string", "description": "optional #RRGGBB"}}}},
    {"name": "roam_windows", "description": "List visible windows (hwnd, pid, title, class, rect) without a screenshot.",
     "inputSchema": _obj({})},
    {"name": "roam_ui_tree", "description": "PRIMARY OBSERVATION: compact UIA accessibility tree of the window "
     "(buttons, fields, tabs, links, values, rects) with numeric ids for roam_ui_action.",
     "inputSchema": _obj({**WIN, "max_depth": {"type": "number", "default": 6}, "max_items": {"type": "number", "default": 80},
                          "include_text": {"type": "boolean", "default": False}})},
    {"name": "roam_ui_action", "description": "Semantic action on a control (by id from the last roam_ui_tree, or by name): "
     "invoke | click | set_value | focus | hover. invoke/set_value/focus do NOT use the real mouse, so several agents "
     "work in parallel. Your cursor flies to the element.",
     "inputSchema": _obj({**WIN, "id": {"type": "number"}, "name": {"type": "string"}, "control_type": {"type": "string"},
                          "action": {"type": "string", "enum": ["invoke", "click", "set_value", "focus", "hover"], "default": "invoke"},
                          "value": {"type": "string"}})},
    {"name": "roam_move", "description": "Move ONLY your virtual cursor (point something out to the user). Screen pixels.",
     "inputSchema": _obj({"x": {"type": "number"}, "y": {"type": "number"}}, ["x", "y"])},
    {"name": "roam_click", "description": "REAL click in screen pixels (serialized with the other agents; the user's mouse "
     "goes back where it was). Prefer roam_ui_action.",
     "inputSchema": _obj({"x": {"type": "number"}, "y": {"type": "number"},
                          "button": {"type": "string", "enum": ["left", "right"], "default": "left"},
                          "count": {"type": "number", "default": 1}}, ["x", "y"])},
    {"name": "roam_type", "description": "Type text into the given window (brought to the front) or the active one. "
     "Serialized. For fields prefer roam_ui_action set_value.",
     "inputSchema": _obj({**WIN, "text": {"type": "string"}}, ["text"])},
    {"name": "roam_press", "description": "Press keys/shortcuts (enter, esc, tab, ctrl+s, alt+f4, ctrl+shift+t) "
     "in the given window or the active one.",
     "inputSchema": _obj({**WIN, "keys": {"type": "string"}}, ["keys"])},
    {"name": "roam_scroll", "description": "Scroll (dy>0 down, dy<0 up) over the given window or at point x,y.",
     "inputSchema": _obj({**WIN, "dy": {"type": "number"}, "x": {"type": "number"}, "y": {"type": "number"}}, ["dy"])},
    {"name": "roam_open", "description": "Open a known folder (downloads, documents, desktop...), a file, a URL or an app (notepad, calc, chrome...).",
     "inputSchema": _obj({"target": {"type": "string"}}, ["target"])},
    {"name": "roam_say", "description": "Show a speech bubble next to your cursor (tell the user what you are doing).",
     "inputSchema": _obj({"text": {"type": "string"}, "seconds": {"type": "number", "default": 4}}, ["text"])},
    {"name": "roam_screenshot", "description": "FALLBACK only when UIA is not enough: JPEG of the window (or the whole desktop if "
     "no window is given). Screen pixels = rect[0] + x_img/scale, rect[1] + y_img/scale.",
     "inputSchema": _obj({**WIN, "max_side": {"type": "number", "default": 1280},
                          "quality": {"type": "number", "default": 75}})},
    {"name": "roam_wait_for", "description": "Wait until a window or a control appears (or disappears) instead of polling "
     "roam_ui_tree in a loop. Polls UIA every poll_ms; a pause, stop or killswitch interrupts it.",
     "inputSchema": _obj({**WIN, "name": {"type": "string", "description": "Control name (omit to wait for the window)"},
                          "control_type": {"type": "string"},
                          "state": {"type": "string", "enum": ["appear", "disappear"], "default": "appear"},
                          "timeout_ms": {"type": "number", "default": 5000},
                          "poll_ms": {"type": "number", "default": 120}})},
    {"name": "roam_batch", "description": "Run several steps in ONE round trip and get the final UIA tree. op: open, "
     "focus_window, ui_action, move, click, type, press, scroll, wait, wait_for, say (args as in the tools of the same "
     "name; wait uses ms). Prefer this over many separate calls.",
     "inputSchema": _obj({**WIN, "steps": {"type": "array", "items": {"type": "object", "properties": {
         "op": {"type": "string", "enum": ["open", "focus_window", "ui_action", "move", "click", "type", "press", "scroll", "wait", "wait_for", "say"]},
         "args": {"type": "object"}}, "required": ["op"]}},
         "return_ui_tree": {"type": "boolean", "default": True},
         "continue_on_error": {"type": "boolean", "default": False}}, ["steps"])},
    {"name": "roam_plugins", "description": "List the plugins (JSON workflows in hub/plugins) that roam_run_plugin can run.",
     "inputSchema": _obj({})},
    {"name": "roam_run_plugin", "description": "Run a plugin by id; 'params' fills the {{name}} placeholders in its steps.",
     "inputSchema": _obj({"id": {"type": "string"}, "params": {"type": "object"}}, ["id"])},
    {"name": "roam_agents", "description": "MANAGEMENT: list all agents (name, color, status, cursor position, "
     "current action, actions done, idle time) and whether the global pause is on.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "roam_control", "description": "MANAGEMENT: pause | resume | stop | remove | rename | color on one agent "
     "(target=name) or on all (target='all'). Agents stopped by the user can only be resumed from the dashboard.",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["pause", "resume", "stop", "remove", "rename", "color"]},
         "target": {"type": "string"}, "value": {"type": "string"}}, "required": ["action", "target"]}},
    {"name": "roam_journal", "description": "Latest recorded actions (all agents or one).",
     "inputSchema": {"type": "object", "properties": {"limit": {"type": "number", "default": 30}, "agent": {"type": "string"}}}},
]
TOOL_NAMES = {t["name"] for t in TOOLS}


def text(obj):
    return {"content": [{"type": "text", "text": json.dumps(obj, ensure_ascii=False)}]}


def _center(rect):
    l, t, r, b = rect
    return (l + r) // 2, (t + b) // 2


def _hwnd(args):
    return desktop.find_hwnd(args.get("hwnd"), args.get("title"))


# ------------------------------------------------------------- handlers
# Each runs on the agent's own worker thread: fn(agent, hub, args) -> result


def h_windows(a, hub, args):
    a.doing = "listing windows"
    return {"windows": desktop.list_windows()}


def h_ui_tree(a, hub, args):
    hwnd = _hwnd(args)
    a.doing = f"reading {desktop.window_title(hwnd)[:30]}"
    a.flash(desktop.window_rect(hwnd), 0.8)
    res, controls = desktop.ui_tree(hwnd, args.get("max_depth", 6), args.get("max_items", 80), args.get("include_text", False))
    a.cache_hwnd, a.cache = hwnd, controls
    return res


def _resolve_control(a, args):
    eid = args.get("id")
    if eid is not None and not args.get("name"):
        eid = int(eid)
        wanted = args.get("hwnd") or (desktop.find_hwnd(None, args["title"]) if args.get("title") else None)
        if a.cache_hwnd is None or (wanted and int(wanted) != a.cache_hwnd):
            raise RuntimeError("No recent roam_ui_tree for this window: call it before using ids.")
        ctrl = a.cache.get(eid)
        if ctrl is None:
            raise RuntimeError(f"Id {eid} is not in the last roam_ui_tree.")
        return ctrl
    if not args.get("name"):
        raise RuntimeError("Give 'id' (from roam_ui_tree) or 'name'.")
    return desktop.find_control(_hwnd(args), args["name"], args.get("control_type"))


def h_ui_action(a, hub, args):
    ctrl = _resolve_control(a, args)
    info = desktop.describe(ctrl)
    action = (args.get("action") or "invoke").lower()
    a.doing = f"{action} '{info['name'][:30]}'"
    a.flash(info["rect"], 1.0)
    a.glide(*_center(info["rect"]), speed=hub.registry.speed)
    method = desktop.act_on_control(ctrl, action, args.get("value"))
    if action != "hover":
        a.ripple()
        a.actions += 1
    hub.store.log(a.name, "ui_action", {"action": action, "element": info["name"], "method": method})
    return {"ok": True, "action": action, "method": method, "element": info}


def h_move(a, hub, args):
    a.doing = "pointing"
    a.glide(float(args["x"]), float(args["y"]), speed=hub.registry.speed)
    return {"ok": True, "cursor": [int(args["x"]), int(args["y"])]}


def h_click(a, hub, args):
    x, y = int(args["x"]), int(args["y"])
    a.doing = f"click {x},{y}"
    a.glide(x, y, speed=hub.registry.speed)
    desktop.click(x, y, args.get("button", "left"), args.get("count", 1))
    a.ripple(x, y)
    a.actions += 1
    hub.store.log(a.name, "click", {"x": x, "y": y, "button": args.get("button", "left")})
    return {"ok": True, "clicked": [x, y]}


def _focus(a, hub, args):
    """Bring the target window forward (if named). Call under INPUT_LOCK."""
    if args.get("hwnd") or args.get("title"):
        res = desktop.focus_window(_hwnd(args))
        if not res["foreground"]:
            raise RuntimeError(f"Cannot bring '{res['title']}' to the front: for safety no keys are sent "
                               "(they would land in another window). Use roam_ui_action set_value.")
        return res["focused"]
    return None


def _point(a, hub):
    """Glide to the focused control. Never touches real input, so it runs outside INPUT_LOCK."""
    try:
        rect = desktop.control_rect(auto.GetFocusedControl())
        if rect[2] > rect[0]:
            a.flash(rect, 1.0)
            a.glide(*_center(rect), speed=hub.registry.speed)
    except Exception:
        pass


def _require_foreground(hwnd):
    if hwnd is not None and not desktop.is_foreground(hwnd):
        raise RuntimeError("The target window is no longer in the foreground: for safety no keys are sent "
                           "(they would land in another window). Use roam_ui_action set_value.")


def _focused_send(a, hub, args, sender, payload):
    """Focus the window, glide outside INPUT_LOCK, re-check the foreground, send."""
    with desktop.INPUT_LOCK:
        hwnd = _focus(a, hub, args)
    _point(a, hub)
    with desktop.INPUT_LOCK:
        _require_foreground(hwnd)
        sender(payload)


def h_type(a, hub, args):
    txt = str(args.get("text", ""))
    a.doing = f"typing \"{txt[:20]}\""
    _focused_send(a, hub, args, desktop.type_text, txt)
    a.actions += 1
    hub.store.log(a.name, "type", {"length": len(txt)})
    return {"ok": True, "typed": len(txt)}


def h_press(a, hub, args):
    keys = str(args.get("keys", "")).strip()
    a.doing = f"pressing {keys}"
    _focused_send(a, hub, args, desktop.send_keys, keys)
    a.actions += 1
    hub.store.log(a.name, "press", {"keys": keys})
    return {"ok": True, "pressed": keys}


def h_scroll(a, hub, args):
    dy = float(args.get("dy", 0))
    if args.get("x") is not None and args.get("y") is not None:
        x, y = int(args["x"]), int(args["y"])
    elif args.get("hwnd") or args.get("title"):
        x, y = _center(desktop.window_rect(_hwnd(args)))
    else:
        x, y = desktop.real_cursor()
    a.doing = "scrolling " + ("down" if dy > 0 else "up")
    a.glide(x, y, speed=hub.registry.speed)
    desktop.scroll(dy, x, y)
    a.actions += 1
    return {"ok": True, "scrolled": dy}


def h_open(a, hub, args):
    a.doing = f"opening {str(args.get('target'))[:30]}"
    res = desktop.open_target(args.get("target"))
    a.actions += 1
    hub.store.log(a.name, "open", res)
    time.sleep(0.1)
    return res


def h_say(a, hub, args):
    a.speak(args.get("text", ""), float(args.get("seconds", 4)))
    hub.store.log(a.name, "say", {"text": str(args.get("text", ""))[:160]})
    return {"ok": True}


def h_screenshot(a, hub, args):
    rect = desktop.window_rect(_hwnd(args)) if (args.get("hwnd") or args.get("title")) else None
    a.doing = "looking (screenshot)"
    max_side = max(320, min(3840, int(args.get("max_side", 1280))))
    quality = max(20, min(95, int(args.get("quality", 75))))
    shot = desktop.capture(rect, max_side=max_side, quality=quality)
    hub.store.log(a.name, "screenshot", {"rect": shot["rect"]})
    meta = {k: v for k, v in shot.items() if k not in ("data", "mimeType")}
    return {"content": [{"type": "image", "data": shot["data"], "mimeType": shot["mimeType"]},
                        {"type": "text", "text": json.dumps(meta)}]}


def h_focus_window(a, hub, args):
    with desktop.INPUT_LOCK:
        return desktop.focus_window(_hwnd(args))


def h_wait(a, hub, args):
    ms = max(0, min(10000, float(args.get("ms", 500))))
    end = time.time() + ms / 1000.0
    while True:
        hub.registry.check(a)
        left = end - time.time()
        if left <= 0:
            break
        time.sleep(min(0.02, left))
    return {"ok": True, "ms": ms}


def h_wait_for(a, hub, args):
    """Wait until a window or a control appears (or disappears), polling UIA
    server-side so the client saves round trips."""
    name = str(args.get("name") or "").strip()
    ctype = args.get("control_type")
    state = (args.get("state") or "appear").lower()
    if state not in ("appear", "disappear"):
        raise RuntimeError("state must be 'appear' or 'disappear'.")
    timeout_ms = max(0, min(30000, float(args.get("timeout_ms", 5000))))
    poll = max(0.02, min(1.0, float(args.get("poll_ms", 120)) / 1000.0))
    a.doing = f"waiting for {name or 'window'}"
    t0 = time.time()
    end = t0 + timeout_ms / 1000.0
    label = f"'{name}'" if name else "window"
    while True:
        hub.registry.check(a)
        found = False
        ctrl = None
        hwnd = None
        try:
            hwnd = _hwnd(args)
            if name:
                ctrl = desktop.find_control(hwnd, name, ctype)
            found = True
        except Exception:
            found = False
        ok = found if state == "appear" else not found
        if ok:
            out = {"ok": True, "state": state, "elapsed_ms": int((time.time() - t0) * 1000)}
            if found and name:
                out["element"] = desktop.describe(ctrl)
            elif found:
                out["window"] = {"hwnd": hwnd, "title": desktop.window_title(hwnd)}
            return out
        left = end - time.time()
        if left <= 0:
            raise RuntimeError(f"Timed out after {int(timeout_ms)} ms waiting for {label} to {state}.")
        time.sleep(min(poll, left, 0.05))


BATCH_OPS = {
    "open": h_open, "focus_window": h_focus_window, "ui_action": h_ui_action, "move": h_move, "click": h_click,
    "type": h_type, "press": h_press, "scroll": h_scroll, "wait": h_wait, "wait_for": h_wait_for, "say": h_say,
}


def h_batch(a, hub, args, steps=None):
    steps = steps if steps is not None else args.get("steps") or []
    results = []
    for i, step in enumerate(steps):
        op = step.get("op")
        sargs = dict(step.get("args") or {})
        try:
            hub.registry.check(a)  # a pause or stop takes effect between steps
            fn = BATCH_OPS.get(op)
            if not fn:
                raise RuntimeError(f"unknown op: {op}")
            results.append({"step": i, "op": op, "ok": True, "result": fn(a, hub, sargs)})
        except Exception as exc:
            results.append({"step": i, "op": op, "ok": False, "error": str(exc)})
            if not args.get("continue_on_error"):
                break
    out = {"executed": len(results), "results": results}
    if args.get("return_ui_tree", True):
        try:
            out["ui_tree"] = h_ui_tree(a, hub, {"hwnd": args.get("hwnd"), "title": args.get("title"),
                                                 "max_depth": 5, "max_items": 60})
        except Exception as exc:
            out["ui_tree_error"] = str(exc)
    return out


def list_plugins():
    PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for p in sorted(PLUGINS_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            out.append({"id": data.get("id", p.stem), "name": data.get("name"), "description": data.get("description"),
                        "params": data.get("params", []), "steps": len(data.get("steps", []))})
        except Exception as exc:
            out.append({"id": p.stem, "error": str(exc)})
    return out


def h_plugins(a, hub, args):
    return {"plugins": list_plugins()}


def h_run_plugin(a, hub, args):
    pid = str(args.get("id", ""))
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", pid):
        raise RuntimeError("invalid plugin id.")
    path = PLUGINS_DIR / f"{pid}.json"
    if not path.exists():
        matches = [p for p in PLUGINS_DIR.glob("*.json") if json.loads(p.read_text(encoding="utf-8")).get("id") == pid]
        if not matches:
            raise RuntimeError(f"Plugin '{pid}' not found.")
        path = matches[0]
    plugin = json.loads(path.read_text(encoding="utf-8"))
    params = args.get("params") or {}
    raw = json.dumps(plugin.get("steps", []), ensure_ascii=False)
    for k, v in params.items():
        raw = raw.replace("{{" + str(k) + "}}", json.dumps(str(v), ensure_ascii=False)[1:-1])
    a.speak(f"Plugin: {plugin.get('name', pid)}", 3)
    hub.store.log(a.name, "plugin", {"id": pid, "params": params})
    opts = {"return_ui_tree": plugin.get("return_ui_tree", True), "continue_on_error": plugin.get("continue_on_error", False),
            "hwnd": args.get("hwnd"), "title": args.get("title")}
    return h_batch(a, hub, opts, steps=json.loads(raw))


AGENT_HANDLERS = {
    "roam_windows": h_windows, "roam_ui_tree": h_ui_tree, "roam_ui_action": h_ui_action, "roam_move": h_move,
    "roam_click": h_click, "roam_type": h_type, "roam_press": h_press, "roam_scroll": h_scroll, "roam_open": h_open,
    "roam_say": h_say, "roam_screenshot": h_screenshot, "roam_wait_for": h_wait_for, "roam_batch": h_batch,
    "roam_plugins": h_plugins, "roam_run_plugin": h_run_plugin,
}
# Read-only tools keep working while an agent is paused.
UNGATED = {"roam_windows", "roam_plugins", "roam_say"}


def call(hub, name, args, client):
    """Dispatch one MCP tool call. Returns an MCP tool result."""
    args = dict(args or {})
    reg = hub.registry
    if reg.killed and name not in ("roam_agents", "roam_journal"):
        raise AgentBlocked("KILLSWITCH is engaged: every agent is frozen. Only the user can re-arm it "
                           "from the dashboard.")
    if name == "roam_join":
        agent = reg.resolve(args.get("name"), client)
        if args.get("color"):
            reg.control("color", agent.name, args["color"])
        reg.run(agent, lambda a: a.speak(f"Hi, I'm {a.name}", 3), gate=False)
        return text({"agent": agent.name, "color": agent.color,
                     "note": f"Pass agent='{agent.name}' in every roam_* call: it is your cursor."})
    if name == "roam_agents":
        return text(reg.state())
    if name == "roam_control":
        return text(reg.control(args.get("action"), args.get("target"), args.get("value"), source="mcp"))
    if name == "roam_journal":
        return text(hub.store.journal(args.get("limit", 30), args.get("agent")))
    handler = AGENT_HANDLERS.get(name)
    if not handler:
        raise RuntimeError(f"Unknown tool: {name}")
    agent = reg.resolve(args.pop("agent", None), client)
    res = reg.run(agent, handler, hub, args, gate=name not in UNGATED)
    if isinstance(res, dict) and "content" in res:
        return res
    if isinstance(res, dict):
        res.setdefault("agent", agent.name)
    return text(res)
