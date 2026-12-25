"""MCP tool definitions (returned to the bridge) and their Python handlers.

Every handler runs inside the calling agent's private worker thread with signature:
    handler(agent, hub, args) -> dict
"""

import json
import re
import time
from pathlib import Path

import uiautomation as auto

from . import desktop
from .agents import AgentBlocked

PLUGINS_DIR = Path(__file__).resolve().parent.parent / "hub" / "plugins"

# Reusable JSON Schema snippets for tool definitions.
AGENT_FIELD = {
    "type": "string",
    "description": "YOUR agent name (from roam_join). Always pass it: each name has its own cursor.",
}
WINDOW_FIELDS = {
    "hwnd": {"type": "number", "description": "Window (from roam_windows)"},
    "title": {"type": "string", "description": "Substring of the window title"},
}


def _schema(properties, required=()):
    """Build a JSON Schema object that always includes the optional `agent` parameter."""
    schema = {"type": "object", "properties": {"agent": AGENT_FIELD, **properties}}
    if required:
        schema["required"] = list(required)
    return schema


TOOLS = [
    {
        "name": "roam_join",
        "description": "Join FreeRoam as an agent with your own colored cursor on screen. "
        "Call it first with a unique name (e.g. 'Gemini-Research'), then pass agent=<name> in EVERY call.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "color": {"type": "string", "description": "optional #RRGGBB"}},
        },
    },
    {
        "name": "roam_windows",
        "description": "List visible windows (hwnd, pid, title, class, rect) without a screenshot.",
        "inputSchema": _schema({}),
    },
    {
        "name": "roam_ui_tree",
        "description": "PRIMARY OBSERVATION: compact UIA accessibility tree of the window "
        "(buttons, fields, tabs, links, values, rects) with numeric ids for roam_ui_action.",
        "inputSchema": _schema({
            **WINDOW_FIELDS,
            "max_depth": {"type": "number", "default": 6},
            "max_items": {"type": "number", "default": 80},
            "include_text": {"type": "boolean", "default": False},
        }),
    },
    {
        "name": "roam_ui_action",
        "description": "Semantic action on a control (by id from the last roam_ui_tree, or by name): "
        "invoke | click | set_value | focus | hover. invoke/set_value/focus do NOT use the real mouse, so several agents "
        "work in parallel. Your cursor flies to the element.",
        "inputSchema": _schema({
            **WINDOW_FIELDS,
            "id": {"type": "number"},
            "name": {"type": "string"},
            "control_type": {"type": "string"},
            "action": {"type": "string", "enum": ["invoke", "click", "set_value", "focus", "hover"], "default": "invoke"},
            "value": {"type": "string"},
        }),
    },
    {
        "name": "roam_move",
        "description": "Move ONLY your virtual cursor (point something out to the user). Screen pixels.",
        "inputSchema": _schema({"x": {"type": "number"}, "y": {"type": "number"}}, ["x", "y"]),
    },
    {
        "name": "roam_click",
        "description": "REAL click in screen pixels (serialized with the other agents; the user's mouse "
        "goes back where it was). Prefer roam_ui_action.",
        "inputSchema": _schema({
            "x": {"type": "number"},
            "y": {"type": "number"},
            "button": {"type": "string", "enum": ["left", "right"], "default": "left"},
            "count": {"type": "number", "default": 1},
        }, ["x", "y"]),
    },
    {
        "name": "roam_type",
        "description": "Type text into the given window (brought to the front) or the active one. "
        "Serialized. For fields prefer roam_ui_action set_value.",
        "inputSchema": _schema({**WINDOW_FIELDS, "text": {"type": "string"}}, ["text"]),
    },
    {
        "name": "roam_press",
        "description": "Press keys/shortcuts (enter, esc, tab, ctrl+s, alt+f4, ctrl+shift+t) "
        "in the given window or the active one.",
        "inputSchema": _schema({**WINDOW_FIELDS, "keys": {"type": "string"}}, ["keys"]),
    },
    {
        "name": "roam_scroll",
        "description": "Scroll (dy>0 down, dy<0 up) over the given window or at point x,y.",
        "inputSchema": _schema({"dy": {"type": "number"}, "x": {"type": "number"}, "y": {"type": "number"}}, ["dy"]),
    },
    {
        "name": "roam_open",
        "description": "Open a known folder (downloads, documents, desktop...), a file, a URL or an app (notepad, calc, chrome...).",
        "inputSchema": _schema({"target": {"type": "string"}}, ["target"]),
    },
    {
        "name": "roam_say",
        "description": "Show a speech bubble next to your cursor (tell the user what you are doing).",
        "inputSchema": _schema({"text": {"type": "string"}, "seconds": {"type": "number", "default": 4}}, ["text"]),
    },
    {
        "name": "roam_screenshot",
        "description": "FALLBACK only when UIA is not enough: JPEG of the window (or the whole desktop if "
        "no window is given). Screen pixels = rect[0] + x_img/scale, rect[1] + y_img/scale.",
        "inputSchema": _schema({
            **WINDOW_FIELDS,
            "max_side": {"type": "number", "default": 1280},
            "quality": {"type": "number", "default": 75},
        }),
    },
    {
        "name": "roam_wait_for",
        "description": "Wait until a window or a control appears (or disappears) instead of polling "
        "roam_ui_tree in a loop. Polls UIA every poll_ms; a pause, stop or killswitch interrupts it.",
        "inputSchema": _schema({
            **WINDOW_FIELDS,
            "name": {"type": "string", "description": "Control name (omit to wait for the window)"},
            "control_type": {"type": "string"},
            "state": {"type": "string", "enum": ["appear", "disappear"], "default": "appear"},
            "timeout_ms": {"type": "number", "default": 5000},
            "poll_ms": {"type": "number", "default": 120},
        }),
    },
    {
        "name": "roam_batch",
        "description": "Run several steps in ONE round trip and get the final UIA tree. op: open, "
        "focus_window, ui_action, move, click, type, press, scroll, wait, wait_for, say (args as in the tools of the same "
        "name; wait uses ms). Prefer this over many separate calls.",
        "inputSchema": _schema({
            **WINDOW_FIELDS,
            "steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": ["open", "focus_window", "ui_action", "move", "click", "type", "press", "scroll", "wait", "wait_for", "say"],
                        },
                        "args": {"type": "object"},
                    },
                    "required": ["op"],
                },
            },
            "return_ui_tree": {"type": "boolean", "default": True},
            "continue_on_error": {"type": "boolean", "default": False},
        }, ["steps"]),
    },
    {
        "name": "roam_plugins",
        "description": "List the plugins (JSON workflows in hub/plugins) that roam_run_plugin can run.",
        "inputSchema": _schema({}),
    },
    {
        "name": "roam_run_plugin",
        "description": "Run a plugin by id; 'params' fills the {{name}} placeholders in its steps.",
        "inputSchema": _schema({"id": {"type": "string"}, "params": {"type": "object"}}, ["id"]),
    },
    {
        "name": "roam_agents",
        "description": "MANAGEMENT: list all agents (name, color, status, cursor position, "
        "current action, actions done, idle time) and whether the global pause is on.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "roam_control",
        "description": "MANAGEMENT: pause | resume | stop | remove | rename | color on one agent "
        "(target=name) or on all (target='all'). Agents stopped by the user can only be resumed from the dashboard.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["pause", "resume", "stop", "remove", "rename", "color"]},
                "target": {"type": "string"},
                "value": {"type": "string"},
            },
            "required": ["action", "target"],
        },
    },
    {
        "name": "roam_journal",
        "description": "Latest recorded actions (all agents or one).",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "number", "default": 30}, "agent": {"type": "string"}},
        },
    },
]

TOOL_NAMES = {tool["name"] for tool in TOOLS}


# ------------------------------------------------------------ small helpers

def as_mcp_text(obj):
    """Wrap any Python object as a standard MCP text response."""
    return {"content": [{"type": "text", "text": json.dumps(obj, ensure_ascii=False)}]}


def _rect_center(rect):
    left, top, right, bottom = rect
    return (left + right) // 2, (top + bottom) // 2


def _target_hwnd(args):
    return desktop.find_hwnd(args.get("hwnd"), args.get("title"))


def _resolve_control(agent, args):
    """Look up a UIA control either by cached `id` or by searching by `name`."""
    element_id = args.get("id")
    if element_id is not None and not args.get("name"):
        element_id = int(element_id)
        wanted_hwnd = args.get("hwnd") or (desktop.find_hwnd(None, args["title"]) if args.get("title") else None)
        if agent.cache_hwnd is None or (wanted_hwnd and int(wanted_hwnd) != agent.cache_hwnd):
            raise RuntimeError("No recent roam_ui_tree for this window: call it before using ids.")
        control = agent.cache.get(element_id)
        if control is None:
            raise RuntimeError(f"Id {element_id} is not in the last roam_ui_tree.")
        return control

    if not args.get("name"):
        raise RuntimeError("Give 'id' (from roam_ui_tree) or 'name'.")
    return desktop.find_control(_target_hwnd(args), args["name"], args.get("control_type"))


def _focus_target_window(args):
    """Bring the requested window forward and confirm it is actually in front."""
    if not (args.get("hwnd") or args.get("title")):
        return None
    result = desktop.focus_window(_target_hwnd(args))
    if not result["foreground"]:
        raise RuntimeError(
            f"Cannot bring '{result['title']}' to the front: for safety no keys are sent "
            "(they would land in another window). Use roam_ui_action set_value."
        )
    return result["focused"]


def _glide_to_focused_control(agent, hub):
    """Point the agent's virtual cursor at the currently focused control (best effort)."""
    try:
        rect = desktop.control_rect(auto.GetFocusedControl())
        if rect[2] > rect[0]:
            agent.flash(rect, 1.0)
            agent.glide(*_rect_center(rect), speed=hub.registry.speed)
    except Exception:
        pass


def _ensure_still_foreground(hwnd):
    """Safety check before typing or pressing keys: abort if the user switched windows."""
    if hwnd is not None and not desktop.is_foreground(hwnd):
        raise RuntimeError(
            "The target window is no longer in the foreground: for safety no keys are sent "
            "(they would land in another window). Use roam_ui_action set_value."
        )


def _send_in_foreground(agent, hub, args, sender, payload):
    """Shared flow for h_type and h_press: focus -> point -> re-check focus -> send."""
    with desktop.INPUT_LOCK:
        hwnd = _focus_target_window(args)
    _glide_to_focused_control(agent, hub)
    with desktop.INPUT_LOCK:
        _ensure_still_foreground(hwnd)
        sender(payload)


# ------------------------------------------------------------ tool handlers

def h_windows(agent, hub, args):
    agent.doing = "listing windows"
    return {"windows": desktop.list_windows()}


def h_ui_tree(agent, hub, args):
    hwnd = _target_hwnd(args)
    agent.doing = f"reading {desktop.window_title(hwnd)[:30]}"
    agent.flash(desktop.window_rect(hwnd), 0.8)
    result, controls = desktop.ui_tree(
        hwnd,
        args.get("max_depth", 6),
        args.get("max_items", 80),
        args.get("include_text", False),
    )
    agent.cache_hwnd = hwnd
    agent.cache = controls
    return result


def h_ui_action(agent, hub, args):
    control = _resolve_control(agent, args)
    info = desktop.describe(control)
    action = (args.get("action") or "invoke").lower()

    agent.doing = f"{action} '{info['name'][:30]}'"
    agent.flash(info["rect"], 1.0)
    agent.glide(*_rect_center(info["rect"]), speed=hub.registry.speed)

    method = desktop.act_on_control(control, action, args.get("value"))
    if action != "hover":
        agent.ripple()
        agent.actions += 1
    hub.store.log(agent.name, "ui_action", {"action": action, "element": info["name"], "method": method})
    return {"ok": True, "action": action, "method": method, "element": info}


def h_move(agent, hub, args):
    x, y = float(args["x"]), float(args["y"])
    agent.doing = "pointing"
    agent.glide(x, y, speed=hub.registry.speed)
    return {"ok": True, "cursor": [int(x), int(y)]}


def h_click(agent, hub, args):
    x, y = int(args["x"]), int(args["y"])
    button = args.get("button", "left")
    count = args.get("count", 1)

    agent.doing = f"click {x},{y}"
    agent.glide(x, y, speed=hub.registry.speed)
    desktop.click(x, y, button, count)
    agent.ripple(x, y)
    agent.actions += 1
    hub.store.log(agent.name, "click", {"x": x, "y": y, "button": button})
    return {"ok": True, "clicked": [x, y]}


def h_type(agent, hub, args):
    text_value = str(args.get("text", ""))
    agent.doing = f'typing "{text_value[:20]}"'
    _send_in_foreground(agent, hub, args, desktop.type_text, text_value)
    agent.actions += 1
    hub.store.log(agent.name, "type", {"length": len(text_value)})
    return {"ok": True, "typed": len(text_value)}


def h_press(agent, hub, args):
    keys = str(args.get("keys", "")).strip()
    agent.doing = f"pressing {keys}"
    _send_in_foreground(agent, hub, args, desktop.send_keys, keys)
    agent.actions += 1
    hub.store.log(agent.name, "press", {"keys": keys})
    return {"ok": True, "pressed": keys}


def h_scroll(agent, hub, args):
    dy = float(args.get("dy", 0))
    if args.get("x") is not None and args.get("y") is not None:
        x, y = int(args["x"]), int(args["y"])
    elif args.get("hwnd") or args.get("title"):
        x, y = _rect_center(desktop.window_rect(_target_hwnd(args)))
    else:
        x, y = desktop.real_cursor()

    agent.doing = "scrolling " + ("down" if dy > 0 else "up")
    agent.glide(x, y, speed=hub.registry.speed)
    desktop.scroll(dy, x, y)
    agent.actions += 1
    return {"ok": True, "scrolled": dy}


def h_open(agent, hub, args):
    target = args.get("target")
    agent.doing = f"opening {str(target)[:30]}"
    result = desktop.open_target(target)
    agent.actions += 1
    hub.store.log(agent.name, "open", result)
    time.sleep(0.1)
    return result


def h_say(agent, hub, args):
    message = args.get("text", "")
    seconds = float(args.get("seconds", 4))
    agent.speak(message, seconds)
    hub.store.log(agent.name, "say", {"text": str(message)[:160]})
    return {"ok": True}


def h_screenshot(agent, hub, args):
    has_window = bool(args.get("hwnd") or args.get("title"))
    rect = desktop.window_rect(_target_hwnd(args)) if has_window else None
    max_side = max(320, min(3840, int(args.get("max_side", 1280))))
    quality = max(20, min(95, int(args.get("quality", 75))))

    agent.doing = "looking (screenshot)"
    shot = desktop.capture(rect, max_side=max_side, quality=quality)
    hub.store.log(agent.name, "screenshot", {"rect": shot["rect"]})

    meta = {"rect": shot["rect"], "scale": shot["scale"]}
    return {
        "content": [
            {"type": "image", "data": shot["data"], "mimeType": shot["mimeType"]},
            {"type": "text", "text": json.dumps(meta)},
        ]
    }


def h_focus_window(agent, hub, args):
    with desktop.INPUT_LOCK:
        return desktop.focus_window(_target_hwnd(args))


def h_wait(agent, hub, args):
    """Sleep for `ms` milliseconds, checking pause/stop/killswitch regularly."""
    ms = max(0, min(10000, float(args.get("ms", 500))))
    deadline = time.time() + ms / 1000.0
    while True:
        hub.registry.check(agent)
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        time.sleep(min(0.02, remaining))
    return {"ok": True, "ms": ms}


def h_wait_for(agent, hub, args):
    """Poll UIA server-side until a window or control appears (or disappears)."""
    control_name = str(args.get("name") or "").strip()
    control_type = args.get("control_type")
    desired_state = (args.get("state") or "appear").lower()
    if desired_state not in ("appear", "disappear"):
        raise RuntimeError("state must be 'appear' or 'disappear'.")

    timeout_ms = max(0, min(30000, float(args.get("timeout_ms", 5000))))
    poll_seconds = max(0.02, min(1.0, float(args.get("poll_ms", 120)) / 1000.0))
    label = f"'{control_name}'" if control_name else "window"

    agent.doing = f"waiting for {control_name or 'window'}"
    started_at = time.time()
    deadline = started_at + timeout_ms / 1000.0

    while True:
        hub.registry.check(agent)
        found = False
        found_ctrl = None
        found_hwnd = None
        try:
            found_hwnd = _target_hwnd(args)
            if control_name:
                found_ctrl = desktop.find_control(found_hwnd, control_name, control_type)
            found = True
        except Exception:
            found = False

        condition_met = found if desired_state == "appear" else not found
        if condition_met:
            elapsed_ms = int((time.time() - started_at) * 1000)
            output = {"ok": True, "state": desired_state, "elapsed_ms": elapsed_ms}
            if found and control_name:
                output["element"] = desktop.describe(found_ctrl)
            elif found:
                output["window"] = {"hwnd": found_hwnd, "title": desktop.window_title(found_hwnd)}
            return output

        remaining = deadline - time.time()
        if remaining <= 0:
            raise RuntimeError(f"Timed out after {int(timeout_ms)} ms waiting for {label} to {desired_state}.")
        time.sleep(min(poll_seconds, remaining, 0.05))


BATCH_OPS = {
    "open": h_open,
    "focus_window": h_focus_window,
    "ui_action": h_ui_action,
    "move": h_move,
    "click": h_click,
    "type": h_type,
    "press": h_press,
    "scroll": h_scroll,
    "wait": h_wait,
    "wait_for": h_wait_for,
    "say": h_say,
}


def h_batch(agent, hub, args, steps=None):
    """Run multiple desktop steps in one round trip and optionally return the UIA tree."""
    step_list = steps if steps is not None else args.get("steps") or []
    results = []

    for index, step in enumerate(step_list):
        op = step.get("op")
        step_args = dict(step.get("args") or {})
        try:
            # Allow pause, stop, or killswitch to take effect between steps.
            hub.registry.check(agent)
            handler = BATCH_OPS.get(op)
            if handler is None:
                raise RuntimeError(f"unknown op: {op}")
            step_result = handler(agent, hub, step_args)
            results.append({"step": index, "op": op, "ok": True, "result": step_result})
        except Exception as exc:
            results.append({"step": index, "op": op, "ok": False, "error": str(exc)})
            if not args.get("continue_on_error"):
                break

    output = {"executed": len(results), "results": results}
    if args.get("return_ui_tree", True):
        try:
            tree_args = {
                "hwnd": args.get("hwnd"),
                "title": args.get("title"),
                "max_depth": 5,
                "max_items": 60,
            }
            output["ui_tree"] = h_ui_tree(agent, hub, tree_args)
        except Exception as exc:
            output["ui_tree_error"] = str(exc)
    return output


def list_plugins():
    """List JSON workflow files stored in hub/plugins."""
    PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    plugins = []
    for path in sorted(PLUGINS_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            plugins.append({
                "id": data.get("id", path.stem),
                "name": data.get("name"),
                "description": data.get("description"),
                "params": data.get("params", []),
                "steps": len(data.get("steps", [])),
            })
        except Exception as exc:
            plugins.append({"id": path.stem, "error": str(exc)})
    return plugins


def h_plugins(agent, hub, args):
    return {"plugins": list_plugins()}


def h_run_plugin(agent, hub, args):
    """Load a JSON plugin workflow, substitute {{params}}, and run it via h_batch."""
    plugin_id = str(args.get("id", ""))
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", plugin_id):
        raise RuntimeError("invalid plugin id.")

    path = PLUGINS_DIR / f"{plugin_id}.json"
    if not path.exists():
        matches = [p for p in PLUGINS_DIR.glob("*.json") if json.loads(p.read_text(encoding="utf-8")).get("id") == plugin_id]
        if not matches:
            raise RuntimeError(f"Plugin '{plugin_id}' not found.")
        path = matches[0]

    plugin = json.loads(path.read_text(encoding="utf-8"))
    params = args.get("params") or {}

    # Replace {{param_name}} placeholders safely inside the JSON string.
    raw_steps = json.dumps(plugin.get("steps", []), ensure_ascii=False)
    for key, value in params.items():
        escaped_value = json.dumps(str(value), ensure_ascii=False)[1:-1]
        raw_steps = raw_steps.replace("{{" + str(key) + "}}", escaped_value)

    agent.speak(f"Plugin: {plugin.get('name', plugin_id)}", 3)
    hub.store.log(agent.name, "plugin", {"id": plugin_id, "params": params})

    options = {
        "return_ui_tree": plugin.get("return_ui_tree", True),
        "continue_on_error": plugin.get("continue_on_error", False),
        "hwnd": args.get("hwnd"),
        "title": args.get("title"),
    }
    return h_batch(agent, hub, options, steps=json.loads(raw_steps))


AGENT_HANDLERS = {
    "roam_windows": h_windows,
    "roam_ui_tree": h_ui_tree,
    "roam_ui_action": h_ui_action,
    "roam_move": h_move,
    "roam_click": h_click,
    "roam_type": h_type,
    "roam_press": h_press,
    "roam_scroll": h_scroll,
    "roam_open": h_open,
    "roam_say": h_say,
    "roam_screenshot": h_screenshot,
    "roam_wait_for": h_wait_for,
    "roam_batch": h_batch,
    "roam_plugins": h_plugins,
    "roam_run_plugin": h_run_plugin,
}

# Read-only tools that keep working even while an agent is paused.
UNGATED_TOOLS = {"roam_windows", "roam_plugins", "roam_say"}


def call(hub, name, args, client):
    """Dispatch one MCP tool call and return an MCP-formatted result."""
    args = dict(args or {})
    registry = hub.registry

    # Step 1: While the killswitch is engaged, only status/journal reads are allowed.
    if registry.killed and name not in ("roam_agents", "roam_journal"):
        raise AgentBlocked(
            "KILLSWITCH is engaged: every agent is frozen. "
            "Only the user can re-arm it from the dashboard."
        )

    # Step 2: Handle special management tools directly.
    if name == "roam_join":
        agent = registry.resolve(args.get("name"), client)
        if args.get("color"):
            registry.control("color", agent.name, args["color"])
        registry.run(agent, lambda a: a.speak(f"Hi, I'm {a.name}", 3), gate=False)
        return as_mcp_text({
            "agent": agent.name,
            "color": agent.color,
            "note": f"Pass agent='{agent.name}' in every roam_* call: it is your cursor.",
        })

    if name == "roam_agents":
        return as_mcp_text(registry.state())

    if name == "roam_control":
        return as_mcp_text(registry.control(args.get("action"), args.get("target"), args.get("value"), source="mcp"))

    if name == "roam_journal":
        return as_mcp_text(hub.store.journal(args.get("limit", 30), args.get("agent")))

    # Step 3: Route normal desktop tools to the calling agent's private worker thread.
    handler = AGENT_HANDLERS.get(name)
    if handler is None:
        raise RuntimeError(f"Unknown tool: {name}")

    agent = registry.resolve(args.pop("agent", None), client)
    result = registry.run(agent, handler, hub, args, gate=(name not in UNGATED_TOOLS))

    # Screenshot results already return MCP content blocks.
    if isinstance(result, dict) and "content" in result:
        return result
    if isinstance(result, dict):
        result.setdefault("agent", agent.name)
    return as_mcp_text(result)
