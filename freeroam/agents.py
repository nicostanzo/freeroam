"""Agents: identity, virtual cursor, pause/stop state, and a private worker thread each.

Every agent gets its own single-lane worker thread (needed by Windows UI Automation).
- Calls for the SAME agent run one after another, in order.
- Calls for DIFFERENT agents run in parallel.
- Only real mouse and keyboard input share a lock (desktop.INPUT_LOCK).
"""

import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import uiautomation as auto

from . import desktop

# Default colors assigned to new agents, one by one.
PALETTE = [
    "#4F8EF7", "#3FB950", "#C38BFF", "#FF7B72",
    "#F0B72F", "#39C5CF", "#FF9BCE", "#9BE36B",
]

# Hide an agent's cursor after 15 minutes with no calls.
HIDE_AFTER_IDLE_SECONDS = 15 * 60

# Maximum time (in seconds) a single tool call is allowed to run.
CALL_TIMEOUT_SECONDS = 120


class AgentBlocked(RuntimeError):
    """Raised when an agent tries to act while paused, stopped, or killed."""
    pass


def smooth_curve(progress):
    """Turn a straight 0..1 progress value into a smooth ease-in-out curve.

    The cursor starts slowly, speeds up in the middle, and slows down at the end.
    """
    progress = max(0.0, min(1.0, progress))
    if progress < 0.5:
        return 4 * progress * progress * progress
    return 1 - pow(-2 * progress + 2, 3) / 2


class Agent:
    """Represents one AI agent and its colored virtual cursor on screen."""

    def __init__(self, name, color, x, y, created_at=None, actions=0, status="active"):
        # Identity and status.
        self.name = name
        self.color = color
        self.status = status          # "active" | "paused" | "stopped"
        self.locked_by_user = False   # True when paused/stopped by the human (AI cannot undo it).
        self.created_at = created_at or time.time()
        self.last_seen = time.time()
        self.actions = actions

        # Current cursor trip plan (animated by overlay.py in the background).
        self.start_pos = (x, y)
        self.end_pos = (x, y)
        self.move_started_at = 0.0
        self.move_duration = 0.0

        # Speech bubble, current task text, highlight rectangle, and click ripples.
        self.say = ""
        self.say_until = 0.0
        self.doing = ""
        self.highlight = None         # [left, top, right, bottom] or None
        self.highlight_until = 0.0
        self.ripples = []             # list of (x, y, started_at)

        # Last UIA tree snapshot returned for this agent (used to look up elements by id).
        self.cache_hwnd = None
        self.cache = {}

        # Private single-lane worker thread for this agent.
        # Windows UIA must always run on the same thread where it was initialized.
        self.worker = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=f"agent-{name}",
            initializer=auto.InitializeUIAutomationInCurrentThread,
        )

    # ------------------------------------------------------------ cursor helpers

    def position(self, now=None):
        """Return the cursor's current (x, y) position at time `now`."""
        if now is None:
            now = time.time()

        # If no animation is running, just return the resting position.
        if self.move_duration <= 0:
            return self.end_pos

        # Compute how far along the trip we are: 0.0 = start, 1.0 = finished.
        elapsed = now - self.move_started_at
        raw_progress = elapsed / self.move_duration
        smooth_progress = smooth_curve(raw_progress)

        # Blend start and end coordinates using the smooth progress.
        start_x, start_y = self.start_pos
        end_x, end_y = self.end_pos
        current_x = start_x + (end_x - start_x) * smooth_progress
        current_y = start_y + (end_y - start_y) * smooth_progress
        return (current_x, current_y)

    def animating(self, now):
        """Return True if the cursor is still moving right now."""
        if self.move_duration <= 0:
            return False
        elapsed = now - self.move_started_at
        return elapsed < self.move_duration

    def glide(self, target_x, target_y, speed=1.0):
        """Schedule a smooth virtual cursor move (does NOT touch the real mouse)."""
        # Step 1: Start from wherever the cursor is right now.
        now = time.time()
        start_x, start_y = self.position(now)

        # Step 2: Measure travel distance in pixels.
        distance = math.hypot(target_x - start_x, target_y - start_y)

        # Step 3: Pick animation duration (always between 0.05s and 0.35s before speed factor).
        base_seconds = 0.06 + (distance / 5000.0)
        clamped_seconds = max(0.05, min(0.35, base_seconds))
        duration = clamped_seconds * max(0.1, speed)

        # Step 4: Save the trip plan so overlay.py can draw each frame.
        self.start_pos = (start_x, start_y)
        self.end_pos = (int(target_x), int(target_y))
        self.move_started_at = now
        self.move_duration = duration

    def ripple(self, x=None, y=None):
        """Add a click ring at (x, y) — keeping only the 4 most recent rings."""
        if x is None or y is None:
            x, y = self.position()
        self.ripples.append((x, y, time.time()))
        self.ripples = self.ripples[-4:]

    def flash(self, rect, seconds=1.2):
        """Highlight a UI rectangle on screen for a short time."""
        self.highlight = list(rect)
        self.highlight_until = time.time() + seconds

    def speak(self, text, seconds=4.0):
        """Show a short speech bubble next to the cursor (max 160 characters)."""
        self.say = str(text)[:160]
        self.say_until = time.time() + seconds

    def snapshot(self, now=None):
        """Return a plain dictionary describing this agent for the dashboard or overlay."""
        if now is None:
            now = time.time()
        x, y = self.position(now)
        idle_seconds = int(now - self.last_seen)
        is_visible = self.status != "stopped" and idle_seconds < HIDE_AFTER_IDLE_SECONDS
        active_say = self.say if now < self.say_until else ""

        return {
            "name": self.name,
            "color": self.color,
            "status": self.status,
            "locked_by_user": self.locked_by_user,
            "x": int(x),
            "y": int(y),
            "doing": self.doing,
            "say": active_say,
            "actions": self.actions,
            "last_seen": self.last_seen,
            "idle_s": idle_seconds,
            "visible": is_visible,
        }


class Registry:
    """Keeps track of all agents, runs their work, and enforces pause/stop/killswitch."""

    def __init__(self, store, speed=1.0):
        self.store = store
        self.speed = speed
        self.lock = threading.RLock()
        self.agents = {}          # agent_name -> Agent
        self.client_default = {}  # mcp_client_id -> default agent_name
        self.global_pause = False

        # The killswitch survives restarts: only the human user can re-arm it.
        self.killed = store.get_meta("killed") == "1"
        if self.killed:
            desktop.STOP.set()

        self._counter = 0
        self.screen = desktop.virtual_screen()
        self._load_saved_agents()

    def _load_saved_agents(self):
        """Restore agents stored in SQLite when the hub starts up."""
        vx, vy, vw, vh = self.screen
        center_x = vx + vw // 2
        center_y = vy + vh // 2

        for row in self.store.load_agents():
            start_x = row["x"] if row["x"] is not None else center_x
            start_y = row["y"] if row["y"] is not None else center_y
            agent = Agent(
                name=row["name"],
                color=row["color"],
                x=start_x,
                y=start_y,
                created_at=row["created_at"],
                actions=row["actions"],
                status=row["status"],
            )
            agent.last_seen = row["last_seen"]

            # On restart, clear temporary pauses, but keep explicit stops.
            if agent.status == "paused":
                agent.status = "active"

            self.agents[agent.name] = agent

            # Keep our auto-numbering counter ahead of existing "Agent-N" names.
            if agent.name.startswith("Agent-"):
                try:
                    number = int(agent.name.split("-", 1)[1])
                    self._counter = max(self._counter, number)
                except ValueError:
                    pass

    # ------------------------------------------------------------ identity

    def _pick_color(self):
        """Choose the first unused color in PALETTE (or wrap around if all are used)."""
        used_colors = {a.color for a in self.agents.values() if a.status != "stopped"}
        for color in PALETTE:
            if color not in used_colors:
                return color
        return PALETTE[len(self.agents) % len(PALETTE)]

    def get_or_create(self, name):
        """Return the existing agent with this name, or create and save a new one."""
        clean_name = str(name).strip()[:40]
        if not clean_name:
            raise RuntimeError("Empty agent name.")

        with self.lock:
            existing = self.agents.get(clean_name)
            if existing is not None:
                return existing, False

            # Place new agents in a neat grid around the center of the screen.
            vx, vy, vw, vh = self.screen
            index = len(self.agents)
            col_offset = ((index % 4) - 1.5) * 140
            row_offset = ((index // 4) % 3 - 1) * 120
            start_x = int(vx + vw // 2 + col_offset)
            start_y = int(vy + vh // 2 + row_offset)

            agent = Agent(clean_name, self._pick_color(), start_x, start_y)
            self.agents[clean_name] = agent

        self.persist(agent)
        self.store.log(clean_name, "join", {"color": agent.color})
        return agent, True

    def resolve(self, name, client):
        """Find the agent for a tool call, or assign a default 'Agent-N' to the client."""
        # Case 1: The caller passed an explicit agent name.
        if name:
            agent, _ = self.get_or_create(name)
            with self.lock:
                self.client_default.setdefault(client, agent.name)
            return agent

        # Case 2: No name passed — reuse this client's previous default, if it still exists.
        with self.lock:
            previous_name = self.client_default.get(client)
            if previous_name and previous_name in self.agents:
                return self.agents[previous_name]

            # Case 3: Pick a fresh auto-numbered name like "Agent-1", "Agent-2", ...
            self._counter += 1
            while f"Agent-{self._counter}" in self.agents:
                self._counter += 1
            new_name = f"Agent-{self._counter}"
            self.client_default[client] = new_name

        agent, _ = self.get_or_create(new_name)
        return agent

    def persist(self, agent):
        """Save the agent's current state and position to SQLite."""
        x, y = agent.position()
        self.store.save_agent({
            "name": agent.name,
            "color": agent.color,
            "status": agent.status,
            "created_at": agent.created_at,
            "last_seen": agent.last_seen,
            "actions": agent.actions,
            "x": int(x),
            "y": int(y),
        })

    # ------------------------------------------------------------ running work

    def check(self, agent):
        """Raise AgentBlocked if this agent is not allowed to act right now."""
        if self.killed:
            raise AgentBlocked(
                "KILLSWITCH is engaged: every agent is frozen. "
                "Only the user can re-arm it from the dashboard."
            )
        if self.global_pause:
            raise AgentBlocked(
                "All agents are paused (Ctrl+Alt+P or dashboard). "
                "Wait for the user to resume."
            )
        if agent.status == "paused":
            raise AgentBlocked(f"Agent {agent.name} is paused. Wait until it is resumed.")
        if agent.status == "stopped":
            raise AgentBlocked(f"Agent {agent.name} was stopped. Do not perform any more desktop actions.")

    def run(self, agent, fn, *args, gate=True, **kwargs):
        """Run `fn(agent, *args, **kwargs)` inside the agent's private worker thread."""
        if gate:
            self.check(agent)
        agent.last_seen = time.time()

        def job():
            try:
                return fn(agent, *args, **kwargs)
            finally:
                # Always clean up the status text and save to SQLite, even if `fn` raised an error.
                agent.doing = ""
                agent.last_seen = time.time()
                self.persist(agent)

        future = agent.worker.submit(job)
        return future.result(timeout=CALL_TIMEOUT_SECONDS)

    # ------------------------------------------------------------ management

    def _set_killswitch(self, enabled, source):
        """Turn the persistent killswitch ON or OFF (user only)."""
        with self.lock:
            self.killed = enabled
            self.global_pause = False
            self.store.set_meta("killed", "1" if enabled else "0")
            if enabled:
                desktop.STOP.set()
            else:
                desktop.STOP.clear()
            self.store.log(None, "killswitch", {"engaged": enabled, "source": source})
        return self.state()

    def _remove_agent(self, agent):
        """Remove an agent from memory, SQLite, and client defaults."""
        del self.agents[agent.name]
        self.store.delete_agent(agent.name)
        for client_id, mapped_name in list(self.client_default.items()):
            if mapped_name == agent.name:
                del self.client_default[client_id]
        agent.worker.shutdown(wait=False)

    def _rename_agent(self, agent, new_name):
        """Rename an agent if the new name is valid and unused."""
        clean_new = str(new_name or "").strip()[:40]
        if not clean_new or clean_new in self.agents:
            raise RuntimeError("New name missing or already taken.")

        old_name = agent.name
        del self.agents[old_name]
        self.store.rename_agent(old_name, clean_new)
        for client_id, mapped_name in list(self.client_default.items()):
            if mapped_name == old_name:
                self.client_default[client_id] = clean_new

        agent.name = clean_new
        self.agents[clean_new] = agent

    def _recolor_agent(self, agent, new_color):
        """Change an agent's cursor color (must be a #RRGGBB hex string)."""
        is_hex = isinstance(new_color, str) and new_color.startswith("#") and len(new_color) == 7
        if not is_hex:
            raise RuntimeError("Color must be #RRGGBB.")
        agent.color = new_color

    def control(self, action, target, value=None, source="mcp"):
        """Apply a management command (pause, resume, stop, remove, rename, color, kill, rearm)."""
        action = (action or "").lower()

        # Step 1: Only the human user (dashboard or hotkey) can touch the killswitch.
        if action in ("kill", "rearm"):
            if source != "user":
                raise RuntimeError(
                    f"'{action}' belongs to the user: the killswitch is engaged or re-armed "
                    "only from the dashboard or the hotkey."
                )
            return self._set_killswitch(enabled=(action == "kill"), source=source)

        with self.lock:
            # Step 2: While the killswitch is active, block AI commands and block resume.
            if self.killed and source != "user":
                raise RuntimeError("KILLSWITCH is engaged: no actions until the user re-arms it from the dashboard.")
            if self.killed and action in ("resume", "start"):
                raise RuntimeError("KILLSWITCH is engaged: only 'rearm' clears it (from the dashboard).")

            # Step 3: Decide which agent(s) this command applies to.
            is_all = target in (None, "", "all", "*")
            if is_all:
                if action not in ("pause", "resume", "stop"):
                    raise RuntimeError(f"Action '{action}' is not valid for all agents.")
                affected_agents = list(self.agents.values())
            else:
                agent = self.agents.get(target)
                if agent is None:
                    raise RuntimeError(f"Agent '{target}' not found.")
                affected_agents = [agent]

            # Step 4: Run the requested action using plain, easy-to-read if/elif branches.
            if action == "pause":
                if is_all and source == "user":
                    self.global_pause = True
                for agent in affected_agents:
                    if not is_all or agent.status == "active":
                        agent.status = "paused"
                        if source == "user":
                            agent.locked_by_user = True

            elif action in ("resume", "start"):
                if is_all and source == "user":
                    self.global_pause = False
                for agent in affected_agents:
                    # An AI agent cannot unpause an agent that the human locked.
                    if agent.locked_by_user and source != "user":
                        if not is_all:
                            raise RuntimeError(
                                f"{agent.name} was paused/stopped by the user: only the user can "
                                "resume it from the dashboard."
                            )
                        continue
                    if not is_all or agent.status == "paused":
                        agent.status = "active"
                        agent.locked_by_user = False

            elif action == "stop":
                for agent in affected_agents:
                    agent.status = "stopped"
                    if source == "user":
                        agent.locked_by_user = True

            elif action == "remove":
                self._remove_agent(affected_agents[0])
                affected_agents = []  # Already deleted from SQLite.

            elif action == "rename":
                self._rename_agent(affected_agents[0], new_name=value)

            elif action in ("color", "recolor"):
                self._recolor_agent(affected_agents[0], new_color=value)

            else:
                raise RuntimeError(f"Unknown action: {action}")

        # Step 5: Persist updated agents and record the event in the journal.
        for agent in affected_agents:
            self.persist(agent)
        log_target = None if is_all else target
        self.store.log(log_target, f"control:{action}", {"source": source, "value": value})
        return self.state()

    def toggle_global_pause(self):
        """Flip the global pause on or off (used by the Ctrl+Alt+P hotkey)."""
        if self.killed:
            return self.state()
        next_action = "resume" if self.global_pause else "pause"
        return self.control(next_action, "all", source="user")

    # ------------------------------------------------------------ snapshots

    def state(self):
        """Return full hub state for the dashboard API."""
        now = time.time()
        with self.lock:
            snapshots = [agent.snapshot(now) for agent in self.agents.values()]
        return {
            "global_pause": self.global_pause,
            "killed": self.killed,
            "screen": list(self.screen),
            "agents": snapshots,
        }

    def render_state(self, now):
        """Return only visible agents and whether anything is currently animating (~60 FPS)."""
        with self.lock:
            agents = list(self.agents.values())

        visible_agents = []
        is_busy = False

        for agent in agents:
            snap = agent.snapshot(now)
            if not snap["visible"]:
                continue

            if agent.animating(now):
                is_busy = True

            # Keep only ripples from the last 0.6 seconds.
            active_ripples = [(x, y, now - t0) for x, y, t0 in agent.ripples if now - t0 < 0.6]
            if active_ripples:
                is_busy = True

            snap["ripples"] = active_ripples
            snap["highlight"] = agent.highlight if agent.highlight and now < agent.highlight_until else None
            visible_agents.append(snap)

        return visible_agents, is_busy
