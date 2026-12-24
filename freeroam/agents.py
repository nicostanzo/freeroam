"""Agents: identity, virtual cursor, pause/stop state and a worker thread each.

Like Pi Roam's "a worker per session", every agent gets its own worker thread
(with its own COM/UIA apartment): one agent's calls run in order, different
agents run in parallel. Only real mouse/keyboard input is serialized
(desktop.INPUT_LOCK).
"""

import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import uiautomation as auto

from . import desktop

PALETTE = ["#4F8EF7", "#3FB950", "#C38BFF", "#FF7B72", "#F0B72F", "#39C5CF", "#FF9BCE", "#9BE36B"]
HIDE_AFTER_IDLE = 15 * 60  # seconds without calls before a cursor disappears
CALL_TIMEOUT = 120


class AgentBlocked(RuntimeError):
    pass


def _ease(t):
    t = max(0.0, min(1.0, t))
    return 4 * t * t * t if t < 0.5 else 1 - pow(-2 * t + 2, 3) / 2


class Agent:
    def __init__(self, name, color, x, y, created_at=None, actions=0, status="active"):
        self.name = name
        self.color = color
        self.status = status  # active | paused | stopped
        self.locked_by_user = False  # paused/stopped from dashboard or hotkey: MCP can't undo it
        self.created_at = created_at or time.time()
        self.last_seen = time.time()
        self.actions = actions
        self._from = (x, y)
        self._to = (x, y)
        self._t0 = 0.0
        self._dur = 0.0
        self.say = ""
        self.say_until = 0.0
        self.doing = ""
        self.highlight = None  # [l, t, r, b]
        self.highlight_until = 0.0
        self.ripples = []  # (x, y, t0)
        self.cache_hwnd = None
        self.cache = {}
        self.is_blocked = None  # set by Registry: a pause, stop or the killswitch interrupts the glide
        self._pool = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=f"agent-{name}", initializer=auto.InitializeUIAutomationInCurrentThread
        )

    # ---- cursor
    def position(self, now=None):
        now = now or time.time()
        if self._dur <= 0:
            return self._to
        k = _ease((now - self._t0) / self._dur)
        return (self._from[0] + (self._to[0] - self._from[0]) * k, self._from[1] + (self._to[1] - self._from[1]) * k)

    def animating(self, now):
        return self._dur > 0 and now - self._t0 < self._dur

    def glide(self, x, y, speed=1.0):
        """Move the virtual cursor (never the real mouse) and wait until it arrives.
        A pause, stop or the killswitch cuts the glide short."""
        now = time.time()
        cur = self.position(now)
        dist = math.hypot(x - cur[0], y - cur[1])
        dur = max(0.12, min(0.75, 0.12 + dist / 2600.0)) * max(0.1, speed)
        self._from, self._to, self._t0, self._dur = cur, (int(x), int(y)), now, dur
        end = now + dur
        while True:
            if self.is_blocked and self.is_blocked():
                self._dur = 0.0
                raise AgentBlocked("Action interrupted: pause, stop or killswitch.")
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(0.03, left))

    def ripple(self, x=None, y=None):
        if x is None:
            x, y = self.position()
        self.ripples.append((x, y, time.time()))
        self.ripples = self.ripples[-4:]

    def flash(self, rect, seconds=1.2):
        self.highlight = list(rect)
        self.highlight_until = time.time() + seconds

    def speak(self, text, seconds=4.0):
        self.say = str(text)[:160]
        self.say_until = time.time() + seconds

    def snapshot(self, now=None):
        now = now or time.time()
        x, y = self.position(now)
        return {
            "name": self.name,
            "color": self.color,
            "status": self.status,
            "locked_by_user": self.locked_by_user,
            "x": int(x),
            "y": int(y),
            "doing": self.doing,
            "say": self.say if now < self.say_until else "",
            "actions": self.actions,
            "last_seen": self.last_seen,
            "idle_s": int(now - self.last_seen),
            "visible": self.status != "stopped" and now - self.last_seen < HIDE_AFTER_IDLE,
        }


class Registry:
    def __init__(self, store, speed=1.0):
        self.store = store
        self.speed = speed
        self.lock = threading.RLock()
        self.agents = {}
        self.client_default = {}
        self.global_pause = False
        self.killed = store.get_meta("killed") == "1"  # killswitch: survives restarts, only the user re-arms it
        if self.killed:
            desktop.STOP.set()
        self._counter = 0
        vx, vy, vw, vh = desktop.virtual_screen()
        self.screen = (vx, vy, vw, vh)
        for row in store.load_agents():
            a = Agent(row["name"], row["color"], row["x"] or vx + vw // 2, row["y"] or vy + vh // 2,
                      created_at=row["created_at"], actions=row["actions"], status=row["status"])
            self._wire(a)
            a.last_seen = row["last_seen"]
            if a.status == "paused":
                a.status = "active"  # a restart clears pauses, keeps stops
            self.agents[a.name] = a
            if a.name.startswith("Agent-"):
                try:
                    self._counter = max(self._counter, int(a.name.split("-", 1)[1]))
                except ValueError:
                    pass

    # ---- identity
    def _wire(self, a):
        a.is_blocked = lambda: self.killed or self.global_pause or a.status != "active"

    def _new_color(self):
        used = {a.color for a in self.agents.values() if a.status != "stopped"}
        for c in PALETTE:
            if c not in used:
                return c
        return PALETTE[len(self.agents) % len(PALETTE)]

    def get_or_create(self, name):
        name = str(name).strip()[:40]
        if not name:
            raise RuntimeError("Empty agent name.")
        with self.lock:
            a = self.agents.get(name)
            if a:
                return a, False
            vx, vy, vw, vh = self.screen
            i = len(self.agents)
            x = vx + vw // 2 + ((i % 4) - 1.5) * 140
            y = vy + vh // 2 + ((i // 4) % 3 - 1) * 120
            a = Agent(name, self._new_color(), int(x), int(y))
            self._wire(a)
            self.agents[name] = a
        self.persist(a)
        self.store.log(name, "join", {"color": a.color})
        return a, True

    def resolve(self, name, client):
        """The agent named in a call, or the default agent of the calling MCP client."""
        if name:
            agent, _ = self.get_or_create(name)
            with self.lock:
                self.client_default.setdefault(client, agent.name)
            return agent
        with self.lock:
            existing = self.client_default.get(client)
            if existing and existing in self.agents:
                return self.agents[existing]
            self._counter += 1
            while f"Agent-{self._counter}" in self.agents:
                self._counter += 1
            new_name = f"Agent-{self._counter}"
            self.client_default[client] = new_name
        agent, _ = self.get_or_create(new_name)
        return agent

    def persist(self, a):
        x, y = a.position()
        self.store.save_agent({"name": a.name, "color": a.color, "status": a.status, "created_at": a.created_at,
                               "last_seen": a.last_seen, "actions": a.actions, "x": int(x), "y": int(y)})

    # ---- running work on an agent's worker
    def check(self, a):
        if self.killed:
            raise AgentBlocked("KILLSWITCH is engaged: every agent is frozen. Only the user can re-arm it "
                               "from the dashboard.")
        if self.global_pause:
            raise AgentBlocked("All agents are paused (the user's global pause: Ctrl+Alt+P or the dashboard). "
                               "Wait for the user to resume.")
        if a.status == "paused":
            raise AgentBlocked(f"Agent {a.name} is paused. Wait until it is resumed.")
        if a.status == "stopped":
            raise AgentBlocked(f"Agent {a.name} was stopped. Do not perform any more desktop actions.")

    def run(self, a, fn, *args, gate=True, **kwargs):
        if gate:
            self.check(a)
        a.last_seen = time.time()

        def job():
            try:
                return fn(a, *args, **kwargs)
            finally:
                a.doing = ""
                a.last_seen = time.time()
                self.persist(a)

        return a._pool.submit(job).result(timeout=CALL_TIMEOUT)

    # ---- management
    def control(self, action, target, value=None, source="mcp"):
        action = (action or "").lower()
        if action in ("kill", "rearm") and source != "user":
            raise RuntimeError(f"'{action}' belongs to the user: the killswitch is engaged or re-armed only from "
                               "the dashboard or the hotkey.")
        with self.lock:
            if action == "kill":
                self.killed = True
                self.global_pause = False
                self.store.set_meta("killed", "1")
                desktop.STOP.set()
                self.store.log(None, "killswitch", {"engaged": True, "source": source})
                return self.state()
            if action == "rearm":
                self.killed = False
                self.global_pause = False
                self.store.set_meta("killed", "0")
                desktop.STOP.clear()
                self.store.log(None, "killswitch", {"engaged": False, "source": source})
                return self.state()
            if self.killed and source != "user":
                raise RuntimeError("KILLSWITCH is engaged: no actions until the user re-arms it from the dashboard.")
            if self.killed and action in ("resume", "start"):
                raise RuntimeError("KILLSWITCH is engaged: only 'rearm' clears it (from the dashboard).")
            if target in (None, "", "all", "*"):
                if action == "pause":
                    if source == "user":
                        self.global_pause = True
                    for a in self.agents.values():
                        if a.status == "active":
                            a.status = "paused"
                            a.locked_by_user = a.locked_by_user or source == "user"
                elif action == "resume":
                    if source == "user":
                        self.global_pause = False
                    for a in self.agents.values():
                        if a.status == "paused" and (source == "user" or not a.locked_by_user):
                            a.status = "active"
                            a.locked_by_user = False
                elif action == "stop":
                    for a in self.agents.values():
                        a.status = "stopped"
                        a.locked_by_user = a.locked_by_user or source == "user"
                else:
                    raise RuntimeError(f"Action '{action}' is not valid for all agents.")
                targets = list(self.agents.values())
            else:
                a = self.agents.get(target)
                if not a:
                    raise RuntimeError(f"Agent '{target}' not found.")
                targets = [a]
                if action in ("resume", "start") and a.locked_by_user and source != "user":
                    raise RuntimeError(f"{a.name} was paused/stopped by the user: only the user can "
                                       "resume it from the dashboard.")
                if action == "pause":
                    a.status = "paused"
                    a.locked_by_user = a.locked_by_user or source == "user"
                elif action in ("resume", "start"):
                    a.status = "active"
                    a.locked_by_user = False
                elif action == "stop":
                    a.status = "stopped"
                    a.locked_by_user = a.locked_by_user or source == "user"
                elif action == "remove":
                    del self.agents[a.name]
                    self.store.delete_agent(a.name)
                    for c, n in list(self.client_default.items()):
                        if n == a.name:
                            del self.client_default[c]
                    a._pool.shutdown(wait=False)
                    targets = []
                elif action == "rename":
                    new = str(value or "").strip()[:40]
                    if not new or new in self.agents:
                        raise RuntimeError("New name missing or already taken.")
                    del self.agents[a.name]
                    self.store.rename_agent(a.name, new)
                    for c, n in list(self.client_default.items()):
                        if n == a.name:
                            self.client_default[c] = new
                    a.name = new
                    self.agents[new] = a
                elif action in ("color", "recolor"):
                    if not (isinstance(value, str) and value.startswith("#") and len(value) == 7):
                        raise RuntimeError("Color must be #RRGGBB.")
                    a.color = value
                else:
                    raise RuntimeError(f"Unknown action: {action}")
        for a in targets:
            self.persist(a)
        self.store.log(None if target in (None, "", "all", "*") else target, f"control:{action}",
                       {"source": source, "value": value})
        return self.state()

    def toggle_global_pause(self):
        if self.killed:
            return self.state()
        return self.control("resume" if self.global_pause else "pause", "all", source="user")

    def state(self):
        now = time.time()
        with self.lock:
            agents = [a.snapshot(now) for a in self.agents.values()]
        return {"global_pause": self.global_pause, "killed": self.killed, "screen": list(self.screen),
                "agents": agents}

    def render_state(self, now):
        """What the overlay draws (called ~60 times a second)."""
        with self.lock:
            agents = list(self.agents.values())
        out = []
        busy = False
        for a in agents:
            s = a.snapshot(now)
            if not s["visible"]:
                continue
            if a.animating(now):
                busy = True
            ripples = [(x, y, now - t0) for x, y, t0 in a.ripples if now - t0 < 0.6]
            if ripples:
                busy = True
            s["ripples"] = ripples
            s["highlight"] = a.highlight if a.highlight and now < a.highlight_until else None
            out.append(s)
        return out, busy
