"""Transparent, click-through, always-on-top window drawing every agent's cursor.

Clicks pass straight through this window to the apps underneath (WS_EX_TRANSPARENT).
It covers the entire virtual desktop across all monitors.
"""

import ctypes
import time
import tkinter as tk
import tkinter.font as tkfont

from . import desktop

# Color key treated by Windows as 100% invisible/transparent.
TRANSPARENT_KEY = "#010203"

# Windows extended window style flags.
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000      # Required for color-key transparency.
WS_EX_TRANSPARENT = 0x00000020  # Let mouse clicks pass right through.
WS_EX_TOOLWINDOW = 0x00000080   # Hide from Alt+Tab and the taskbar.
WS_EX_NOACTIVATE = 0x08000000   # Never steal keyboard focus.
WS_EX_TOPMOST = 0x00000008      # Stay above normal windows.

HWND_TOPMOST = -1
SWP_KEEP_TOP = 0x0001 | 0x0002 | 0x0010 | 0x0020  # NOSIZE | NOMOVE | NOACTIVATE | FRAMECHANGED

# Modern pointer shape with tip at (0, 0).
POINTER_POINTS = [0, 0, 1, 23, 6.5, 17.5, 10.5, 25.5, 14, 23.5, 10, 15.5, 17.5, 14.5]

user32 = ctypes.windll.user32


def shift_polygon(points, offset_x, offset_y):
    """Move a flat [x1, y1, x2, y2, ...] polygon by (offset_x, offset_y)."""
    shifted = []
    for index, value in enumerate(points):
        if index % 2 == 0:
            shifted.append(value + offset_x)
        else:
            shifted.append(value + offset_y)
    return shifted


class CursorSprite:
    """All Tkinter canvas shapes belonging to a single agent cursor."""

    def __init__(self, canvas, name_font, bubble_font):
        self.canvas = canvas
        self.highlight = canvas.create_rectangle(0, 0, 0, 0, width=2, dash=(6, 4), state="hidden")
        self.ripples = [canvas.create_oval(0, 0, 0, 0, width=2, state="hidden") for _ in range(4)]
        self.shadow = canvas.create_polygon(*POINTER_POINTS, fill="#0d1117", outline="", state="hidden")
        self.arrow = canvas.create_polygon(*POINTER_POINTS, outline="#ffffff", width=1.6, state="hidden")
        self.tag_bg = canvas.create_rectangle(0, 0, 0, 0, outline="#0d1117", width=1, state="hidden")
        self.tag_text = canvas.create_text(0, 0, anchor="nw", font=name_font, fill="#0d1117", state="hidden")
        self.bubble_bg = canvas.create_rectangle(0, 0, 0, 0, fill="#161b22", outline="", state="hidden")
        self.bubble_bar = canvas.create_rectangle(0, 0, 0, 0, outline="", state="hidden")
        self.bubble_text = canvas.create_text(0, 0, anchor="nw", font=bubble_font, fill="#e6edf3", width=320, state="hidden")

        # Remember last configured attributes so we skip redundant Tkinter calls.
        self._last_style = {}

    def _set_style(self, item, **kwargs):
        """Apply only canvas properties that actually changed."""
        changed = {}
        for key, value in kwargs.items():
            cache_key = (item, key)
            if self._last_style.get(cache_key) != value:
                changed[key] = value
                self._last_style[cache_key] = value
        if changed:
            self.canvas.itemconfigure(item, **changed)

    def hide(self):
        """Hide every shape belonging to this cursor."""
        all_items = (
            self.highlight, self.shadow, self.arrow,
            self.tag_bg, self.tag_text,
            self.bubble_bg, self.bubble_bar, self.bubble_text,
            *self.ripples,
        )
        for item in all_items:
            self._set_style(item, state="hidden")

    def _keep_on_screen(self, bg_item, text_item, screen_w, screen_h):
        """Flip a label left or lift it up if it would spill off the screen edge."""
        box = self.canvas.bbox(bg_item)
        if not box:
            return
        left, top, right, bottom = box
        dx = -(right - left) - 30 if right > screen_w - 4 else 0
        dy = -(bottom - top) - 50 if bottom > screen_h - 4 else 0
        if left + dx < 0:
            dx = -left + 4
        if dx or dy:
            self.canvas.move(bg_item, dx, dy)
            self.canvas.move(text_item, dx, dy)

    def _place_label(self, text_item, bg_item, cursor_x, y, screen_w, screen_h, pad_x, pad_y, **style):
        """Position a text item, fit its background box around it, and keep both on screen."""
        self.canvas.coords(text_item, cursor_x + 18, y)
        box = self.canvas.bbox(text_item)
        if box:
            left, top, right, bottom = box
            self.canvas.coords(bg_item, left - pad_x, top - pad_y, right + pad_x, bottom + pad_y)
        self._set_style(bg_item, **style)
        self._keep_on_screen(bg_item, text_item, screen_w, screen_h)

    def draw(self, agent_state, origin_x, origin_y):
        """Redraw this cursor sprite from its latest snapshot."""
        c = self.canvas
        screen_w = int(c.cget("width"))
        screen_h = int(c.cget("height"))
        x = agent_state["x"] - origin_x
        y = agent_state["y"] - origin_y

        is_paused = agent_state["status"] != "active"
        color = "#8b949e" if is_paused else agent_state["color"]

        # Step 1: Highlight rectangle around the element the agent is inspecting.
        hl = agent_state["highlight"]
        if hl:
            left, top, right, bottom = hl
            c.coords(self.highlight, left - origin_x - 2, top - origin_y - 2, right - origin_x + 2, bottom - origin_y + 2)
            self._set_style(self.highlight, outline=agent_state["color"], state="normal")
        else:
            self._set_style(self.highlight, state="hidden")

        # Step 2: Expanding click ripple rings (thicker at start, thinner as they fade out).
        ripples = agent_state["ripples"]
        for index, ring in enumerate(self.ripples):
            if index < len(ripples):
                rx, ry, age = ripples[index]
                radius = 6 + age * 64
                if age < 0.18:
                    ring_width = 3.0
                elif age < 0.38:
                    ring_width = 2.0
                else:
                    ring_width = 1.0
                c.coords(ring, rx - origin_x - radius, ry - origin_y - radius, rx - origin_x + radius, ry - origin_y + radius)
                self._set_style(ring, outline=agent_state["color"], width=ring_width, state="normal")
            else:
                self._set_style(ring, state="hidden")

        # Step 3: Drop shadow + colored cursor arrow.
        c.coords(self.shadow, *shift_polygon(POINTER_POINTS, x + 2, y + 3))
        self._set_style(self.shadow, state="normal")
        c.coords(self.arrow, *shift_polygon(POINTER_POINTS, x, y))
        self._set_style(self.arrow, fill=color, state="normal")

        # Step 4: Name tag pill (with status icon and current task).
        status_icon = "⏸ " if agent_state["status"] == "paused" else "● "
        label = status_icon + agent_state["name"]
        if agent_state["doing"]:
            label += "  ·  " + agent_state["doing"][:48]
        self._set_style(self.tag_text, text=label, state="normal")
        self._place_label(self.tag_text, self.tag_bg, x, y + 22, screen_w, screen_h, 8, 3, fill=color, state="normal")

        # Step 5: Optional speech bubble with a thin colored accent bar on the left.
        speech = agent_state["say"]
        if speech:
            self._set_style(self.bubble_text, text=speech, state="normal")
            self._place_label(
                self.bubble_text, self.bubble_bg, x, y + 50, screen_w, screen_h, 10, 6,
                outline=agent_state["color"], width=1.5, state="normal",
            )
            box = c.bbox(self.bubble_bg)
            if box:
                left, top, _, bottom = box
                c.coords(self.bubble_bar, left, top, left + 4, bottom)
            self._set_style(self.bubble_bar, fill=agent_state["color"], state="normal")
        else:
            self._set_style(self.bubble_text, state="hidden")
            self._set_style(self.bubble_bg, state="hidden")
            self._set_style(self.bubble_bar, state="hidden")

        # Step 6: Keep visual layering tidy (highlight underneath, arrow, then labels).
        c.tag_raise(self.shadow)
        c.tag_raise(self.arrow)
        c.tag_raise(self.tag_bg)
        c.tag_raise(self.tag_text)
        c.tag_raise(self.bubble_bg)
        c.tag_raise(self.bubble_bar)
        c.tag_raise(self.bubble_text)


class Overlay:
    """Full-screen transparent overlay window managed on the main Tkinter thread."""

    def __init__(self, registry):
        self.registry = registry
        self.origin_x, self.origin_y, width, height = desktop.virtual_screen()

        # Build a borderless, transparent, always-on-top Tkinter window.
        root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)
        root.configure(bg=TRANSPARENT_KEY)
        root.geometry(f"{width}x{height}+{self.origin_x}+{self.origin_y}")
        root.attributes("-topmost", True)
        root.attributes("-transparentcolor", TRANSPARENT_KEY)

        self.canvas = tk.Canvas(root, width=width, height=height, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.name_font = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self.bubble_font = tkfont.Font(family="Segoe UI", size=10)
        self.root = root
        self.sprites = {}

        # Show the window and make it click-through using Win32 extended styles.
        root.deiconify()
        root.update_idletasks()
        self.hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
        current_style = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        new_style = (
            current_style
            | WS_EX_LAYERED
            | WS_EX_TRANSPARENT
            | WS_EX_TOOLWINDOW
            | WS_EX_NOACTIVATE
            | WS_EX_TOPMOST
        )
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, new_style)
        self._keep_on_top()
        self._last_topmost_check = time.time()

    def _keep_on_top(self):
        """Re-assert always-on-top Z-order without stealing focus."""
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_KEEP_TOP)

    def _tick(self):
        """Redraw all visible cursors (~60 FPS when moving, ~20 FPS when idle)."""
        now = time.time()
        try:
            visible_agents, is_busy = self.registry.render_state(now)
            drawn_names = set()

            for agent_state in visible_agents:
                name = agent_state["name"]
                sprite = self.sprites.get(name)
                if sprite is None:
                    sprite = CursorSprite(self.canvas, self.name_font, self.bubble_font)
                    self.sprites[name] = sprite
                sprite.draw(agent_state, self.origin_x, self.origin_y)
                drawn_names.add(name)

            # Hide sprites for agents that disappeared or went idle.
            for name, sprite in self.sprites.items():
                if name not in drawn_names:
                    sprite.hide()

            # Periodically keep the overlay above newly opened windows.
            if now - self._last_topmost_check > 2.0:
                self._keep_on_top()
                self._last_topmost_check = now
        except Exception as exc:
            # Never let a single drawing glitch kill the overlay loop.
            print(f"overlay: {exc}", flush=True)
            is_busy = False

        delay_ms = 16 if is_busy else 50
        self.root.after(delay_ms, self._tick)

    def run(self):
        """Start the redraw loop and block until stop() is called."""
        self.root.after(50, self._tick)
        self.root.mainloop()

    def stop(self):
        """Safely close the overlay window from any thread."""
        try:
            self.root.after(0, self.root.destroy)
        except Exception:
            pass
