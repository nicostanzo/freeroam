"""The FreeRoam hub: one per person and machine (like a Pi). Owns the agents,
their cursors (overlay), the desktop, the journal; serves the API the MCP
bridge calls and the live dashboard."""

import ctypes
import json
import os
import random
import secrets
import sys
import threading
import time
import traceback
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import desktop, tools
from .agents import AgentBlocked, Registry
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("FREEROAM_DATA", ROOT / "data"))
HUB_FILE = DATA / "hub.json"
DASHBOARD = Path(__file__).resolve().parent / "dashboard.html"
DEFAULT_PORT = int(os.environ.get("FREEROAM_PORT", "3857"))
VERSION = "0.2.0"


class ExclusiveHTTPServer(ThreadingHTTPServer):
    """On Windows SO_REUSEADDR lets a second process bind the same port and
    steal requests; take the port exclusively instead."""

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        import socket

        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Hub:
    def __init__(self, port, speed):
        DATA.mkdir(parents=True, exist_ok=True)
        self.port = port
        self.token = secrets.token_urlsafe(24)
        self.store = Store(DATA / "state.db")
        self.registry = Registry(self.store, speed=speed)
        self.started = time.time()
        self.overlay = None
        self.server = None
        self.stopping = threading.Event()

    def write_hub_file(self):
        tmp = HUB_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"port": self.port, "pid": os.getpid(), "token": self.token, "version": VERSION}),
                       encoding="utf-8")
        os.replace(tmp, HUB_FILE)

    def _persist_all(self):
        for a in list(self.registry.agents.values()):
            try:
                self.registry.persist(a)
            except Exception:
                pass

    def _remove_hub_file(self):
        try:
            if json.loads(HUB_FILE.read_text(encoding="utf-8")).get("pid") == os.getpid():
                HUB_FILE.unlink()
        except Exception:
            pass

    def kill_process(self):
        """Hard kill: terminate the hub process right now, no clean shutdown. The
        killswitch stays engaged on disk, so a restarted hub is still frozen."""
        try:
            self.store.log(None, "hub_kill", {"pid": os.getpid()})
        except Exception:
            pass
        self._persist_all()
        self._remove_hub_file()
        os._exit(0)

    def shutdown(self):
        if self.stopping.is_set():
            return
        self.stopping.set()
        self.store.log(None, "hub_stop", {"pid": os.getpid()})
        self._persist_all()
        if self.overlay:
            self.overlay.stop()
        if self.server:
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        self._remove_hub_file()


def make_handler(hub):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _admit(self, need_token=True):
            # Host check blocks DNS rebinding; the token (never sent cross-origin) blocks CSRF.
            if self.headers.get("Host", "") not in (f"127.0.0.1:{hub.port}", f"localhost:{hub.port}"):
                self._send(403, {"error": "host not allowed"})
                return False
            if need_token and not secrets.compare_digest(self.headers.get("X-FreeRoam-Token", ""), hub.token):
                self._send(401, {"error": "missing or wrong token"})
                return False
            return True

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/api/health":
                if self._admit(need_token=False):
                    self._send(200, {"ok": True, "version": VERSION, "pid": os.getpid(), "port": hub.port,
                                     "uptime_s": int(time.time() - hub.started)})
                return
            if url.path in ("/", "/index.html"):
                if self._admit(need_token=False):
                    html = DASHBOARD.read_text(encoding="utf-8").replace("__TOKEN__", hub.token)
                    self._send(200, html, "text/html; charset=utf-8")
                return
            if not self._admit():
                return
            q = parse_qs(url.query)
            try:
                if url.path == "/api/tools":
                    return self._send(200, {"tools": tools.TOOLS})
                if url.path == "/api/state":
                    return self._send(200, hub.registry.state())
                if url.path == "/api/windows":
                    return self._send(200, {"windows": desktop.list_windows()})
                if url.path == "/api/journal":
                    return self._send(200, hub.store.journal(int(q.get("limit", ["50"])[0]), q.get("agent", [None])[0]))
                if url.path == "/api/plugins":
                    return self._send(200, {"plugins": tools.list_plugins()})
                if url.path == "/api/privacy/audit":
                    return self._send(200, hub.store.verify_chain())
                if url.path == "/api/privacy/export":
                    data = hub.store.export_data()
                    hub.store.log(None, "privacy_export", {"rows": len(data["journal"])})
                    return self._send(200, data)
                self._send(404, {"error": "not found"})
            except Exception as exc:
                self._send(500, {"error": str(exc)})

        def do_POST(self):
            url = urlparse(self.path)
            if not self._admit():
                return
            try:
                body = self._body()
            except Exception:
                return self._send(400, {"error": "invalid JSON"})
            try:
                if url.path == "/api/call":
                    name = body.get("tool")
                    if name not in tools.TOOL_NAMES:
                        return self._send(200, {"isError": True, "content": [{"type": "text", "text": f"Unknown tool: {name}"}]})
                    try:
                        result = tools.call(hub, name, body.get("args") or {}, body.get("client") or "anon")
                    except AgentBlocked as exc:
                        result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
                    except Exception as exc:
                        hub.store.log(None, "error", {"tool": name, "error": str(exc)})
                        result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
                    return self._send(200, result)
                if url.path == "/api/control":
                    if body.get("action") == "kill_hub":
                        hub.registry.control("kill", "all", source="user")
                        threading.Timer(0.2, hub.kill_process).start()
                        return self._send(200, {**hub.registry.state(), "hub_killing": True})
                    return self._send(200, hub.registry.control(body.get("action"), body.get("target"), body.get("value"),
                                                                source="user"))
                if url.path == "/api/privacy/purge":
                    days = body.get("days")
                    return self._send(200, hub.store.purge_old(int(days) if days is not None else None))
                if url.path == "/api/privacy/erase":
                    if body.get("confirm") is not True:
                        return self._send(400, {"error": "confirm: true is required"})
                    agent = body.get("agent")
                    if agent in ("", "*"):
                        agent = None
                    target = agent if isinstance(agent, str) and agent.strip() else None
                    if target and target in hub.registry.agents:
                        hub.registry.control("remove", target, source="user")
                    return self._send(200, hub.store.erase(target))
                if url.path == "/api/demo":
                    n = max(1, min(6, int(body.get("agents", 3))))
                    secs = max(5, min(300, int(body.get("seconds", 40))))
                    threading.Thread(target=run_demo, args=(hub, n, secs), daemon=True).start()
                    return self._send(200, {"ok": True, "agents": n, "seconds": secs})
                if url.path == "/api/shutdown":
                    self._send(200, {"ok": True})
                    threading.Timer(0.2, hub.shutdown).start()
                    return
                self._send(404, {"error": "not found"})
            except Exception as exc:
                self._send(500, {"error": str(exc)})

    return Handler


def run_demo(hub, n, seconds):
    """Simulated agents that read real windows through UIA and point at their
    controls in parallel. Read-only: they hover, never click or type."""
    prev = getattr(hub, "_demo_cancel", None)
    if prev is not None:
        prev.set()
    cancel = threading.Event()
    hub._demo_cancel = cancel

    names = [f"Demo-{i + 1}" for i in range(n)]
    lines = ["Reading the buttons of this window", "This field looks interesting", "Checking the menu",
             "OK, moving to the next window", "Found it!"]

    def _alive(name):
        if cancel.is_set() or hub.stopping.is_set() or hub.registry.killed:
            return False
        a = hub.registry.agents.get(name)
        return a is not None and a.status != "stopped"

    def _active(name):
        if not _alive(name) or hub.registry.global_pause:
            return False
        a = hub.registry.agents.get(name)
        return a is not None and a.status == "active"

    def one(name):
        deadline = time.time() + seconds
        if cancel.is_set() or hub.stopping.is_set() or hub.registry.killed:
            return
        tools.call(hub, "roam_join", {"name": name}, client=f"demo-{name}")
        while time.time() < deadline and _alive(name):
            if not _active(name):
                time.sleep(0.25)
                continue
            try:
                wins = [w for w in desktop.list_windows()
                        if not w["minimized"] and w["rect"][0] > -5000 and w["class"] not in ("Progman", "WorkerW")]
                if not wins:
                    time.sleep(0.5)
                    continue
                w = random.choice(wins)
                if not _active(name):
                    continue
                tree = json.loads(tools.call(hub, "roam_ui_tree", {"agent": name, "hwnd": w["hwnd"], "max_items": 40},
                                             client="demo")["content"][0]["text"])
                elements = tree.get("elements") or []
                if not _active(name):
                    continue
                tools.call(hub, "roam_say", {"agent": name, "text": f"{random.choice(lines)}: {w['title'][:40]}",
                                             "seconds": 2.5}, client="demo")
                for el in random.sample(elements, min(len(elements), random.randint(2, 5))):
                    if time.time() > deadline or not _active(name):
                        break
                    tools.call(hub, "roam_ui_action", {"agent": name, "id": el["id"], "action": "hover"}, client="demo")
                    time.sleep(random.uniform(0.3, 0.9))
            except Exception:
                time.sleep(0.3)
        if _alive(name):
            try:
                tools.call(hub, "roam_say", {"agent": name, "text": "Demo over, bye!", "seconds": 2}, client="demo")
                time.sleep(2.2)
                if name in hub.registry.agents:
                    hub.registry.control("remove", name, source="user")
            except Exception:
                pass

    threads = [threading.Thread(target=one, args=(nm,), daemon=True) for nm in names]
    for t in threads:
        if cancel.is_set():
            return
        t.start()
        time.sleep(0.4)


MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x4000


def hotkey_loop(hub):
    """Ctrl+Alt+P: pause / resume every agent (the user's emergency brake).
    Ctrl+Alt+K: engage the killswitch (freeze everything).
    Ctrl+Alt+Shift+K: engage the killswitch and kill the hub process now."""
    user32 = ctypes.windll.user32
    hotkeys = (
        (1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("P"), "Ctrl+Alt+P"),
        (2, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("K"), "Ctrl+Alt+K"),
        (3, MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, ord("K"), "Ctrl+Alt+Shift+K"),
    )
    for hid, mods, vk, label in hotkeys:
        if not user32.RegisterHotKey(None, hid, mods, vk):
            print(f"{label} hotkey unavailable (already used by another app)", flush=True)
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == 0x0312:
            hid = int(msg.wParam)
            if hid == 1:
                if hub.registry.killed:
                    continue
                st = hub.registry.toggle_global_pause()
                hub.store.log(None, "hotkey", {"global_pause": st["global_pause"]})
            elif hid == 2:
                hub.registry.control("kill", "all", source="user")
            elif hid == 3:
                hub.registry.control("kill", "all", source="user")
                threading.Timer(0.2, hub.kill_process).start()


def serve(port=DEFAULT_PORT, speed=1.0, overlay=True):
    DATA.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or os.path.basename(sys.executable).lower().startswith("pythonw"):
        log = open(DATA / "hub.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    try:
        info = json.loads(HUB_FILE.read_text(encoding="utf-8"))
        import urllib.request

        with urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/api/health", timeout=1.5) as res:
            if json.loads(res.read()).get("pid") == info["pid"]:
                print(f"FreeRoam is already running (pid {info['pid']}, port {info['port']}).", flush=True)
                return 0
    except Exception:
        pass
    hub = Hub(port, speed)
    # Try port..port+9 first; if Windows reserved that range (WinError 10013),
    # fall back to port 0 so the OS assigns any free port. hub.json tells clients which.
    handler = make_handler(hub)
    for p in (*range(port, port + 10), 0):
        try:
            hub.server = ExclusiveHTTPServer(("127.0.0.1", p), handler)
            hub.port = hub.server.server_address[1]
            break
        except OSError:
            hub.server = None
    if hub.server is None:
        print(f"No free port available (tried {port}..{port + 9} and OS auto-assign).", flush=True)
        return 1
    port = hub.port
    hub.write_hub_file()
    hub.store.log(None, "hub_start", {"pid": os.getpid(), "port": port})
    print(f"FreeRoam hub {VERSION} on http://127.0.0.1:{port}  (pid {os.getpid()})", flush=True)
    threading.Thread(target=hub.server.serve_forever, name="http", daemon=True).start()
    threading.Thread(target=hotkey_loop, args=(hub,), name="hotkey", daemon=True).start()

    if overlay:
        try:
            from .overlay import Overlay

            hub.overlay = Overlay(hub.registry)
            hub.overlay.run()  # blocks until shutdown
        except Exception:
            traceback.print_exc()
            print("Overlay unavailable: running without on-screen cursors.", flush=True)
            hub.overlay = None
    if not hub.stopping.is_set():
        try:
            while not hub.stopping.wait(1.0):
                pass
        except KeyboardInterrupt:
            pass
    hub.shutdown()
    return 0
