"""The MCP tools: definitions (served to the bridge) and handlers (run on the
calling agent's worker thread)."""

import json
import re
import time
from pathlib import Path

import uiautomation as auto

from . import desktop

PLUGINS_DIR = Path(__file__).resolve().parent.parent / "hub" / "plugins"

AGENT = {"type": "string", "description": "Il TUO nome agente (da roam_join). Passalo sempre: ogni nome ha il suo cursore."}
WIN = {
    "hwnd": {"type": "number", "description": "Finestra (da roam_windows)"},
    "title": {"type": "string", "description": "Sottostringa del titolo finestra"},
}


def _obj(props, required=()):
    p = {"agent": AGENT, **props}
    return {"type": "object", "properties": p, **({"required": list(required)} if required else {})}


TOOLS = [
    {"name": "roam_join", "description": "Entra in FreeRoam come agente con un cursore colorato tutto tuo sullo schermo. "
     "Chiamalo per primo, scegliendo un nome unico (es. 'Gemini-Ricerca'), e poi passa agent=<nome> in OGNI chiamata.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "color": {"type": "string", "description": "#RRGGBB opzionale"}}}},
    {"name": "roam_windows", "description": "Elenca le finestre visibili (hwnd, pid, titolo, classe, rect) senza screenshot.",
     "inputSchema": _obj({})},
    {"name": "roam_ui_tree", "description": "OSSERVAZIONE PRIMARIA: albero di accessibilità UIA compatto della finestra "
     "(pulsanti, campi, tab, link, valori, rect) con id numerici da usare in roam_ui_action.",
     "inputSchema": _obj({**WIN, "max_depth": {"type": "number", "default": 6}, "max_items": {"type": "number", "default": 80},
                          "include_text": {"type": "boolean", "default": False}})},
    {"name": "roam_ui_action", "description": "Azione semantica su un controllo (per id dall'ultimo roam_ui_tree, o per nome): "
     "invoke | click | set_value | focus | hover. invoke/set_value/focus NON usano il mouse reale, quindi più agenti "
     "lavorano in parallelo. Il tuo cursore vola sull'elemento.",
     "inputSchema": _obj({**WIN, "id": {"type": "number"}, "name": {"type": "string"}, "control_type": {"type": "string"},
                          "action": {"type": "string", "enum": ["invoke", "click", "set_value", "focus", "hover"], "default": "invoke"},
                          "value": {"type": "string"}})},
    {"name": "roam_move", "description": "Sposta SOLO il tuo cursore virtuale (indica qualcosa all'utente). Pixel schermo.",
     "inputSchema": _obj({"x": {"type": "number"}, "y": {"type": "number"}}, ["x", "y"])},
    {"name": "roam_click", "description": "Clic REALE in pixel schermo (serializzato con gli altri agenti; il mouse "
     "dell'utente torna dov'era). Preferisci roam_ui_action.",
     "inputSchema": _obj({"x": {"type": "number"}, "y": {"type": "number"},
                          "button": {"type": "string", "enum": ["left", "right"], "default": "left"},
                          "count": {"type": "number", "default": 1}}, ["x", "y"])},
    {"name": "roam_type", "description": "Digita testo nella finestra indicata (la porta in primo piano) o in quella attiva. "
     "Serializzato. Per i campi preferisci roam_ui_action set_value.",
     "inputSchema": _obj({**WIN, "text": {"type": "string"}}, ["text"])},
    {"name": "roam_press", "description": "Premi tasti/scorciatoie (enter, esc, tab, ctrl+s, alt+f4, ctrl+shift+t) "
     "nella finestra indicata o in quella attiva.",
     "inputSchema": _obj({**WIN, "keys": {"type": "string"}}, ["keys"])},
    {"name": "roam_scroll", "description": "Scorri (dy>0 giù, dy<0 su) sopra la finestra indicata o nel punto x,y.",
     "inputSchema": _obj({**WIN, "dy": {"type": "number"}, "x": {"type": "number"}, "y": {"type": "number"}}, ["dy"])},
    {"name": "roam_open", "description": "Apri una cartella nota (downloads, documents, desktop...), un file, un URL o un'app (notepad, calc, chrome...).",
     "inputSchema": _obj({"target": {"type": "string"}}, ["target"])},
    {"name": "roam_say", "description": "Mostra un fumetto accanto al tuo cursore (spiega all'utente cosa stai facendo).",
     "inputSchema": _obj({"text": {"type": "string"}, "seconds": {"type": "number", "default": 4}}, ["text"])},
    {"name": "roam_screenshot", "description": "FALLBACK solo se UIA non basta: JPEG della finestra (o di tutto il desktop se "
     "non indichi una finestra). Pixel schermo = rect[0] + x_img/scale, rect[1] + y_img/scale.",
     "inputSchema": _obj({**WIN})},
    {"name": "roam_batch", "description": "Esegui più passi in UN round-trip e ricevi l'albero UIA finale. op: open, "
     "focus_window, ui_action, move, click, type, press, scroll, wait, say (args come i tool omonimi; wait usa ms).",
     "inputSchema": _obj({**WIN, "steps": {"type": "array", "items": {"type": "object", "properties": {
         "op": {"type": "string", "enum": ["open", "focus_window", "ui_action", "move", "click", "type", "press", "scroll", "wait", "say"]},
         "args": {"type": "object"}}, "required": ["op"]}},
         "return_ui_tree": {"type": "boolean", "default": True},
         "continue_on_error": {"type": "boolean", "default": False}}, ["steps"])},
    {"name": "roam_plugins", "description": "Elenca i plugin (workflow JSON in hub/plugins) eseguibili con roam_run_plugin.",
     "inputSchema": _obj({})},
    {"name": "roam_run_plugin", "description": "Esegui un plugin per id; 'params' sostituisce i segnaposto {{nome}} nei suoi passi.",
     "inputSchema": _obj({"id": {"type": "string"}, "params": {"type": "object"}}, ["id"])},
    {"name": "roam_agents", "description": "GESTIONE: elenca tutti gli agenti (nome, colore, stato, posizione cursore, "
     "azione in corso, azioni fatte, inattività) e se c'è la pausa globale.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "roam_control", "description": "GESTIONE: pause | resume | stop | remove | rename | color su un agente "
     "(target=nome) o su tutti (target='all'). Gli agenti fermati dall'utente si riattivano solo dalla dashboard.",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["pause", "resume", "stop", "remove", "rename", "color"]},
         "target": {"type": "string"}, "value": {"type": "string"}}, "required": ["action", "target"]}},
    {"name": "roam_journal", "description": "Ultime azioni registrate (tutti gli agenti o uno).",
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
    a.doing = "elenca finestre"
    return {"windows": desktop.list_windows()}


def h_ui_tree(a, hub, args):
    hwnd = _hwnd(args)
    a.doing = f"legge {desktop.window_title(hwnd)[:30]}"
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
            raise RuntimeError("Nessun roam_ui_tree recente per questa finestra: chiamalo prima di usare gli id.")
        ctrl = a.cache.get(eid)
        if ctrl is None:
            raise RuntimeError(f"Id {eid} non presente nell'ultimo roam_ui_tree.")
        return ctrl
    if not args.get("name"):
        raise RuntimeError("Indica 'id' (da roam_ui_tree) oppure 'name'.")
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
    a.doing = "indica"
    a.glide(float(args["x"]), float(args["y"]), speed=hub.registry.speed)
    return {"ok": True, "cursor": [int(args["x"]), int(args["y"])]}


def h_click(a, hub, args):
    x, y = int(args["x"]), int(args["y"])
    a.doing = f"clic {x},{y}"
    a.glide(x, y, speed=hub.registry.speed)
    desktop.click(x, y, args.get("button", "left"), args.get("count", 1))
    a.ripple(x, y)
    a.actions += 1
    hub.store.log(a.name, "click", {"x": x, "y": y, "button": args.get("button", "left")})
    return {"ok": True, "clicked": [x, y]}


def _focus_and_point(a, hub, args):
    """Bring the target window forward (if named) and glide to the focused control."""
    if args.get("hwnd") or args.get("title"):
        res = desktop.focus_window(_hwnd(args))
        if not res["foreground"]:
            raise RuntimeError(f"Non riesco a portare in primo piano '{res['title']}': per sicurezza non invio tasti "
                               "(finirebbero in un'altra finestra). Usa roam_ui_action set_value.")
    try:
        rect = desktop.control_rect(auto.GetFocusedControl())
        if rect[2] > rect[0]:
            a.flash(rect, 1.0)
            a.glide(*_center(rect), speed=hub.registry.speed)
    except Exception:
        pass


def h_type(a, hub, args):
    txt = str(args.get("text", ""))
    a.doing = f"scrive \"{txt[:20]}\""
    with desktop.INPUT_LOCK:
        _focus_and_point(a, hub, args)
        desktop.type_text(txt)
    a.actions += 1
    hub.store.log(a.name, "type", {"length": len(txt)})
    return {"ok": True, "typed": len(txt)}


def h_press(a, hub, args):
    keys = str(args.get("keys", "")).strip()
    a.doing = f"preme {keys}"
    with desktop.INPUT_LOCK:
        _focus_and_point(a, hub, args)
        desktop.send_keys(keys)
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
    a.doing = "scorre " + ("giù" if dy > 0 else "su")
    a.glide(x, y, speed=hub.registry.speed)
    desktop.scroll(dy, x, y)
    a.actions += 1
    return {"ok": True, "scrolled": dy}


def h_open(a, hub, args):
    a.doing = f"apre {str(args.get('target'))[:30]}"
    res = desktop.open_target(args.get("target"))
    a.actions += 1
    hub.store.log(a.name, "open", res)
    time.sleep(0.4)
    return res


def h_say(a, hub, args):
    a.speak(args.get("text", ""), float(args.get("seconds", 4)))
    hub.store.log(a.name, "say", {"text": str(args.get("text", ""))[:160]})
    return {"ok": True}


def h_screenshot(a, hub, args):
    rect = desktop.window_rect(_hwnd(args)) if (args.get("hwnd") or args.get("title")) else None
    a.doing = "guarda (screenshot)"
    shot = desktop.capture(rect)
    hub.store.log(a.name, "screenshot", {"rect": shot["rect"]})
    meta = {k: v for k, v in shot.items() if k not in ("data", "mimeType")}
    return {"content": [{"type": "image", "data": shot["data"], "mimeType": shot["mimeType"]},
                        {"type": "text", "text": json.dumps(meta)}]}


def h_focus_window(a, hub, args):
    with desktop.INPUT_LOCK:
        return desktop.focus_window(_hwnd(args))


def h_wait(a, hub, args):
    ms = max(0, min(10000, float(args.get("ms", 500))))
    time.sleep(ms / 1000.0)
    return {"ok": True, "ms": ms}


BATCH_OPS = {
    "open": h_open, "focus_window": h_focus_window, "ui_action": h_ui_action, "move": h_move, "click": h_click,
    "type": h_type, "press": h_press, "scroll": h_scroll, "wait": h_wait, "say": h_say,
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
                raise RuntimeError(f"op sconosciuta: {op}")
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
        raise RuntimeError("id plugin non valido.")
    path = PLUGINS_DIR / f"{pid}.json"
    if not path.exists():
        matches = [p for p in PLUGINS_DIR.glob("*.json") if json.loads(p.read_text(encoding="utf-8")).get("id") == pid]
        if not matches:
            raise RuntimeError(f"Plugin '{pid}' non trovato.")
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
    "roam_say": h_say, "roam_screenshot": h_screenshot, "roam_batch": h_batch, "roam_plugins": h_plugins,
    "roam_run_plugin": h_run_plugin,
}
# Read-only tools keep working while an agent is paused.
UNGATED = {"roam_windows", "roam_plugins", "roam_say"}


def call(hub, name, args, client):
    """Dispatch one MCP tool call. Returns an MCP tool result."""
    args = dict(args or {})
    reg = hub.registry
    if name == "roam_join":
        agent = reg.resolve(args.get("name"), client)
        if args.get("color"):
            reg.control("color", agent.name, args["color"])
        reg.run(agent, lambda a: a.speak(f"Ciao, sono {a.name}", 3), gate=False)
        return text({"agent": agent.name, "color": agent.color,
                     "note": f"Passa agent='{agent.name}' in ogni chiamata roam_*: è il tuo cursore."})
    if name == "roam_agents":
        return text(reg.state())
    if name == "roam_control":
        return text(reg.control(args.get("action"), args.get("target"), args.get("value"), source="mcp"))
    if name == "roam_journal":
        return text(hub.store.journal(args.get("limit", 30), args.get("agent")))
    handler = AGENT_HANDLERS.get(name)
    if not handler:
        raise RuntimeError(f"Tool sconosciuto: {name}")
    agent = reg.resolve(args.pop("agent", None), client)
    res = reg.run(agent, handler, hub, args, gate=name not in UNGATED)
    if isinstance(res, dict) and "content" in res:
        return res
    if isinstance(res, dict):
        res.setdefault("agent", agent.name)
    return text(res)
