"""The FreeRoam hub: one local server per user and machine.

Owns:
- the agent registry (names, colors, worker threads, pause/stop/killswitch)
- the transparent on-screen cursor overlay
- the SQLite state and journal store
- the local HTTP API used by the MCP bridge and the live dashboard
"""

import ctypes
import json
import os
import random
import secrets
import socket
import sys
import threading
import time
import traceback
import urllib.request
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

# Global hotkey modifier flags for Windows RegisterHotKey.
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312


class ExclusiveHTTPServer(ThreadingHTTPServer):
    """Bind the port exclusively so no other Windows process can hijack it."""

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Hub:
    """Holds all shared state for one running FreeRoam server instance."""

    def __init__(self, port, speed):
        DATA.mkdir(parents=True, exist_ok=True)
        self.port = port
        self.token = secrets.token_urlsafe(24)  # Fresh secret per hub run.
        self.store = Store(DATA / "state.db")
        self.registry = Registry(self.store, speed=speed)
        self.started = time.time()
        self.overlay = None
        self.server = None
        self.stopping = threading.Event()
        self._demo_cancel = None

    def write_hub_file(self):
        """Atomically write data/hub.json so clients know our port and token."""
        tmp_file = HUB_FILE.with_suffix(".tmp")
        info = {"port": self.port, "pid": os.getpid(), "token": self.token, "version": VERSION}
        tmp_file.write_text(json.dumps(info), encoding="utf-8")
        os.replace(tmp_file, HUB_FILE)

    def _save_agents_and_remove_hub_file(self):
        """Persist every agent to SQLite and delete hub.json if it still points to us."""
        for agent in list(self.registry.agents.values()):
            try:
                self.registry.persist(agent)
            except Exception:
                pass
        try:
            current_pid = json.loads(HUB_FILE.read_text(encoding="utf-8")).get("pid")
            if current_pid == os.getpid():
                HUB_FILE.unlink()
        except Exception:
            pass

    def kill_process(self):
        """Hard kill: exit immediately while leaving the killswitch engaged on disk."""
        try:
            self.store.log(None, "hub_kill", {"pid": os.getpid()})
        except Exception:
            pass
        self._save_agents_and_remove_hub_file()
        os._exit(0)

    def shutdown(self):
        """Clean shutdown: save agents, close overlay, stop HTTP server, remove hub.json."""
        if self.stopping.is_set():
            return
        self.stopping.set()
        self.store.log(None, "hub_stop", {"pid": os.getpid()})
        if self.overlay:
            self.overlay.stop()
        if self.server:
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        self._save_agents_and_remove_hub_file()


def make_handler(hub):
    """Build the HTTP request handler class bound to `hub`."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            # Silence default stderr access logs.
            pass

        def _send(self, code, body, content_type="application/json; charset=utf-8"):
            if isinstance(body, bytes):
                data = body
            elif isinstance(body, str):
                data = body.encode("utf-8")
            else:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _allow_request(self, need_token=True):
            # Host check blocks DNS rebinding attacks from random websites.
            allowed_hosts = (f"127.0.0.1:{hub.port}", f"localhost:{hub.port}")
            if self.headers.get("Host", "") not in allowed_hosts:
                self._send(403, {"error": "host not allowed"})
                return False

            # Secret token header blocks CSRF attacks from browser tabs.
            if need_token:
                sent_token = self.headers.get("X-FreeRoam-Token", "")
                if not secrets.compare_digest(sent_token, hub.token):
                    self._send(401, {"error": "missing or wrong token"})
                    return False
            return True

        def _read_json_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            return json.loads(self.rfile.read(length) or b"{}")

        def do_GET(self):
            url = urlparse(self.path)

            # Public local endpoints (still protected by the Host check).
            if url.path == "/api/health":
                if self._allow_request(need_token=False):
                    self._send(200, {
                        "ok": True,
                        "version": VERSION,
                        "pid": os.getpid(),
                        "port": hub.port,
                        "uptime_s": int(time.time() - hub.started),
                    })
                return

            if url.path in ("/", "/index.html"):
                if self._allow_request(need_token=False):
                    html = DASHBOARD.read_text(encoding="utf-8").replace("__TOKEN__", hub.token)
                    self._send(200, html, "text/html; charset=utf-8")
                return

            # All other endpoints require the secret token.
            if not self._allow_request(need_token=True):
                return

            query = parse_qs(url.query)
            try:
                if url.path == "/api/tools":
                    return self._send(200, {"tools": tools.TOOLS})
                if url.path == "/api/state":
                    return self._send(200, hub.registry.state())
                if url.path == "/api/windows":
                    return self._send(200, {"windows": desktop.list_windows()})
                if url.path == "/api/journal":
                    limit = int(query.get("limit", ["50"])[0])
                    agent_filter = query.get("agent", [None])[0]
                    return self._send(200, hub.store.journal(limit, agent_filter))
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
            if not self._allow_request(need_token=True):
                return

            try:
                body = self._read_json_body()
            except Exception:
                return self._send(400, {"error": "invalid JSON"})

            try:
                if url.path == "/api/call":
                    tool_name = body.get("tool")
                    if tool_name not in tools.TOOL_NAMES:
                        return self._send(200, {"isError": True, "content": [{"type": "text", "text": f"Unknown tool: {tool_name}"}]})
                    try:
                        result = tools.call(hub, tool_name, body.get("args") or {}, body.get("client") or "anon")
                    except AgentBlocked as exc:
                        result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
                    except Exception as exc:
                        hub.store.log(None, "error", {"tool": tool_name, "error": str(exc)})
                        result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
                    return self._send(200, result)

                if url.path == "/api/control":
                    action = body.get("action")
                    if action == "kill_hub":
                        hub.registry.control("kill", "all", source="user")
                        threading.Timer(0.2, hub.kill_process).start()
                        return self._send(200, {**hub.registry.state(), "hub_killing": True})
                    result = hub.registry.control(action, body.get("target"), body.get("value"), source="user")
                    return self._send(200, result)

                if url.path == "/api/privacy/purge":
                    days = body.get("days")
                    return self._send(200, hub.store.purge_old(int(days) if days is not None else None))

                if url.path == "/api/privacy/erase":
                    if body.get("confirm") is not True:
                        return self._send(400, {"error": "confirm: true is required"})
                    raw_agent = body.get("agent")
                    if raw_agent in ("", "*"):
                        raw_agent = None
                    target = raw_agent if isinstance(raw_agent, str) and raw_agent.strip() else None
                    if target and target in hub.registry.agents:
                        hub.registry.control("remove", target, source="user")
                    return self._send(200, hub.store.erase(target))

                if url.path == "/api/demo":
                    agent_count = max(1, min(6, int(body.get("agents", 3))))
                    seconds = max(5, min(300, int(body.get("seconds", 40))))
                    threading.Thread(target=run_demo, args=(hub, agent_count, seconds), daemon=True).start()
                    return self._send(200, {"ok": True, "agents": agent_count, "seconds": seconds})

                if url.path == "/api/shutdown":
                    self._send(200, {"ok": True})
                    threading.Timer(0.2, hub.shutdown).start()
                    return

                self._send(404, {"error": "not found"})
            except Exception as exc:
                self._send(500, {"error": str(exc)})

    return Handler


def run_demo(hub, agent_count, seconds):
    """Spawn simulated agents that inspect real windows and hover over controls.

    Read-only: demo agents never click or type.
    Stopping or removing a demo agent immediately ends its thread (never respawns).
    """
    # Cancel any previous demo run so threads never pile up on the same names.
    previous_cancel = hub._demo_cancel
    if previous_cancel is not None:
        previous_cancel.set()
    cancel = threading.Event()
    hub._demo_cancel = cancel

    names = [f"Demo-{i + 1}" for i in range(agent_count)]
    phrases = [
        "Reading the buttons of this window",
        "This field looks interesting",
        "Checking the menu",
        "OK, moving to the next window",
        "Found it!",
    ]

    def is_alive(name):
        if cancel.is_set() or hub.stopping.is_set() or hub.registry.killed:
            return False
        agent = hub.registry.agents.get(name)
        return agent is not None and agent.status != "stopped"

    def is_active(name):
        if not is_alive(name) or hub.registry.global_pause:
            return False
        agent = hub.registry.agents.get(name)
        return agent is not None and agent.status == "active"

    def run_one_agent(name):
        deadline = time.time() + seconds
        if cancel.is_set() or hub.stopping.is_set() or hub.registry.killed:
            return

        tools.call(hub, "roam_join", {"name": name}, client=f"demo-{name}")

        while time.time() < deadline and is_alive(name):
            # Wait quietly while paused.
            if not is_active(name):
                time.sleep(0.25)
                continue
            try:
                # Pick a random visible, non-desktop window.
                windows = [
                    w for w in desktop.list_windows()
                    if not w["minimized"] and w["rect"][0] > -5000 and w["class"] not in ("Progman", "WorkerW")
                ]
                if not windows:
                    time.sleep(0.5)
                    continue

                window = random.choice(windows)
                if not is_active(name):
                    continue

                raw_tree = tools.call(hub, "roam_ui_tree", {"agent": name, "hwnd": window["hwnd"], "max_items": 40}, client="demo")
                elements = json.loads(raw_tree["content"][0]["text"]).get("elements") or []
                if not is_active(name):
                    continue

                message = f"{random.choice(phrases)}: {window['title'][:40]}"
                tools.call(hub, "roam_say", {"agent": name, "text": message, "seconds": 2.5}, client="demo")

                sample_size = min(len(elements), random.randint(2, 5))
                for element in random.sample(elements, sample_size):
                    if time.time() > deadline or not is_active(name):
                        break
                    tools.call(hub, "roam_ui_action", {"agent": name, "id": element["id"], "action": "hover"}, client="demo")
                    time.sleep(random.uniform(0.3, 0.9))
            except Exception:
                time.sleep(0.3)

        # Say goodbye and clean up ONLY if the user did not already remove/stop this agent.
        if is_alive(name):
            try:
                tools.call(hub, "roam_say", {"agent": name, "text": "Demo over, bye!", "seconds": 2}, client="demo")
                time.sleep(2.2)
                if name in hub.registry.agents:
                    hub.registry.control("remove", name, source="user")
            except Exception:
                pass

    for name in names:
        if cancel.is_set():
            return
        threading.Thread(target=run_one_agent, args=(name,), daemon=True).start()
        time.sleep(0.4)


def hotkey_loop(hub):
    """Listen for global Windows safety shortcuts:
    - Ctrl+Alt+P       : pause or resume all agents
    - Ctrl+Alt+K       : engage persistent killswitch
    - Ctrl+Alt+Shift+K : engage killswitch and terminate the hub immediately
    """
    user32 = ctypes.windll.user32
    shortcuts = (
        (1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("P"), "Ctrl+Alt+P"),
        (2, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("K"), "Ctrl+Alt+K"),
        (3, MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, ord("K"), "Ctrl+Alt+Shift+K"),
    )
    for hotkey_id, modifiers, vk_code, label in shortcuts:
        if not user32.RegisterHotKey(None, hotkey_id, modifiers, vk_code):
            print(f"{label} hotkey unavailable (already used by another app)", flush=True)

    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message != WM_HOTKEY:
            continue
        hotkey_id = int(msg.wParam)
        if hotkey_id == 1:
            if hub.registry.killed:
                continue
            state = hub.registry.toggle_global_pause()
            hub.store.log(None, "hotkey", {"global_pause": state["global_pause"]})
        elif hotkey_id == 2:
            hub.registry.control("kill", "all", source="user")
        elif hotkey_id == 3:
            hub.registry.control("kill", "all", source="user")
            threading.Timer(0.2, hub.kill_process).start()


def _already_running():
    """Return True if data/hub.json points to a live FreeRoam hub process."""
    try:
        info = json.loads(HUB_FILE.read_text(encoding="utf-8"))
        with urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/api/health", timeout=1.5) as res:
            if json.loads(res.read()).get("pid") == info["pid"]:
                print(f"FreeRoam is already running (pid {info['pid']}, port {info['port']}).", flush=True)
                return True
    except Exception:
        pass
    return False


def serve(port=DEFAULT_PORT, speed=1.0, overlay=True):
    """Start the FreeRoam hub, HTTP API, hotkeys, and optional cursor overlay."""
    DATA.mkdir(parents=True, exist_ok=True)

    # Under pythonw.exe there is no console, so write logs to data/hub.log instead.
    if sys.stdout is None or os.path.basename(sys.executable).lower().startswith("pythonw"):
        log_file = open(DATA / "hub.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log_file

    if _already_running():
        return 0

    hub = Hub(port, speed)
    handler = make_handler(hub)

    # Try port..port+9 first; if Windows reserved that range (WinError 10013),
    # fall back to port 0 so the OS assigns any free port.
    for candidate_port in (*range(port, port + 10), 0):
        try:
            hub.server = ExclusiveHTTPServer(("127.0.0.1", candidate_port), handler)
            hub.port = hub.server.server_address[1]
            break
        except OSError:
            hub.server = None

    if hub.server is None:
        print(f"No free port available (tried {port}..{port + 9} and OS auto-assign).", flush=True)
        return 1

    hub.write_hub_file()
    hub.store.log(None, "hub_start", {"pid": os.getpid(), "port": hub.port})
    print(f"FreeRoam hub {VERSION} on http://127.0.0.1:{hub.port}  (pid {os.getpid()})", flush=True)

    threading.Thread(target=hub.server.serve_forever, name="http", daemon=True).start()
    threading.Thread(target=hotkey_loop, args=(hub,), name="hotkey", daemon=True).start()

    if overlay:
        try:
            from .overlay import Overlay

            hub.overlay = Overlay(hub.registry)
            hub.overlay.run()  # Blocks on the Tkinter loop until shutdown.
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
