"""Transparent, click-through, always-on-top window drawing every agent's cursor.

The overlay never takes focus or mouse input: clicks pass through to the
windows below (WS_EX_TRANSPARENT). It covers the whole virtual desktop.
"""

import ctypes
import time
import tkinter as tk
import tkinter.font as tkfont

from . import desktop

KEY = "#010203"  # color keyed out as fully transparent
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
HWND_TOPMOST = -1
SWP_FLAGS = 0x0001 | 0x0002 | 0x0010 | 0x0020  # NOSIZE | NOMOVE | NOACTIVATE | FRAMECHANGED

# Modern Figma-style pointer, tip at (0, 0)
ARROW = [0, 0, 1, 23, 6.5, 17.5, 10.5, 25.5, 14, 23.5, 10, 15.5, 17.5, 14.5]

user32 = ctypes.windll.user32


class _Sprite:
    def __init__(self, canvas, font, small):
        c = canvas
        self.canvas = c
        self.hl = c.create_rectangle(0, 0, 0, 0, width=2, dash=(6, 4), state="hidden")
        self.ripples = [c.create_oval(0, 0, 0, 0, width=2, state="hidden") for _ in range(4)]
        self.arrow_sh = c.create_polygon(*ARROW, fill="#0d1117", outline="", state="hidden")
        self.arrow = c.create_polygon(*ARROW, outline="#ffffff", width=1.6, state="hidden")
        self.tag_bg = c.create_rectangle(0, 0, 0, 0, outline="#0d1117", width=1, state="hidden")
        self.tag = c.create_text(0, 0, anchor="nw", font=font, fill="#0d1117", state="hidden")
        self.bub_bg = c.create_rectangle(0, 0, 0, 0, fill="#161b22", outline="", state="hidden")
        self.bub_bar = c.create_rectangle(0, 0, 0, 0, outline="", state="hidden")
        self.bub = c.create_text(0, 0, anchor="nw", font=small, fill="#e6edf3", width=320, state="hidden")
        self._last = {}

    def _set(self, item, **kw):
        changed = {k: v for k, v in kw.items() if self._last.get((item, k)) != v}
        if changed:
            self.canvas.itemconfigure(item, **changed)
            for k, v in changed.items():
                self._last[(item, k)] = v

    def hide(self):
        for item in (self.hl, self.arrow_sh, self.arrow, self.tag_bg, self.tag, self.bub_bg, self.bub_bar, self.bub, *self.ripples):
            self._set(item, state="hidden")

    def _fit(self, bg, fg, x, w, h):
        """Keep a label inside the screen: flip it left of the cursor near the
        right edge, lift it above near the bottom."""
        bb = self.canvas.bbox(bg)
        if not bb:
            return
        dx = -(bb[2] - bb[0]) - 30 if bb[2] > w - 4 else 0
        dy = -(bb[3] - bb[1]) - 50 if bb[3] > h - 4 else 0
        if bb[0] + dx < 0:
            dx = -bb[0] + 4
        if dx or dy:
            self.canvas.move(bg, dx, dy)
            self.canvas.move(fg, dx, dy)

    def _label(self, fg, bg, x, y, w, h, pad_x, pad_y, **style):
        """Place a text item, size its background box and keep both on screen."""
        c = self.canvas
        c.coords(fg, x + 18, y)
        bb = c.bbox(fg)
        if bb:
            c.coords(bg, bb[0] - pad_x, bb[1] - pad_y, bb[2] + pad_x, bb[3] + pad_y)
        self._set(bg, **style)
        self._fit(bg, fg, x, w, h)

    def draw(self, s, ox, oy, now):
        c = self.canvas
        w, h = int(c.cget("width")), int(c.cget("height"))
        x, y = s["x"] - ox, s["y"] - oy
        paused = s["status"] != "active"
        color = "#8b949e" if paused else s["color"]

        if s["highlight"]:
            l, t, r, b = s["highlight"]
            c.coords(self.hl, l - ox - 2, t - oy - 2, r - ox + 2, b - oy + 2)
            self._set(self.hl, outline=s["color"], state="normal")
        else:
            self._set(self.hl, state="hidden")

        for i, item in enumerate(self.ripples):
            if i < len(s["ripples"]):
                rx, ry, age = s["ripples"][i]
                rad = 6 + age * 64
                rw = 3.0 if age < 0.18 else (2.0 if age < 0.38 else 1.0)
                c.coords(item, rx - ox - rad, ry - oy - rad, rx - ox + rad, ry - oy + rad)
                self._set(item, outline=s["color"], width=rw, state="normal")
            else:
                self._set(item, state="hidden")

        c.coords(self.arrow_sh, *[v + (x + 2 if i % 2 == 0 else y + 3) for i, v in enumerate(ARROW)])
        self._set(self.arrow_sh, state="normal")
        c.coords(self.arrow, *[v + (x if i % 2 == 0 else y) for i, v in enumerate(ARROW)])
        self._set(self.arrow, fill=color, state="normal")

        status_icon = "⏸ " if s["status"] == "paused" else "● "
        label = status_icon + s["name"]
        if s["doing"]:
            label += "  ·  " + s["doing"][:48]
        self._set(self.tag, text=label, state="normal")
        self._label(self.tag, self.tag_bg, x, y + 22, w, h, 8, 3, fill=color, state="normal")

        if s["say"]:
            self._set(self.bub, text=s["say"], state="normal")
            self._label(self.bub, self.bub_bg, x, y + 50, w, h, 10, 6, outline=s["color"], width=1.5, state="normal")
            bb = c.bbox(self.bub_bg)
            if bb:
                c.coords(self.bub_bar, bb[0], bb[1], bb[0] + 4, bb[3])
            self._set(self.bub_bar, fill=s["color"], state="normal")
        else:
            self._set(self.bub, state="hidden")
            self._set(self.bub_bg, state="hidden")
            self._set(self.bub_bar, state="hidden")

        # keep z-order: highlight under, then shadow + cursor, then labels
        c.tag_raise(self.arrow_sh)
        c.tag_raise(self.arrow)
        c.tag_raise(self.tag_bg)
        c.tag_raise(self.tag)
        c.tag_raise(self.bub_bg)
        c.tag_raise(self.bub_bar)
        c.tag_raise(self.bub)


class Overlay:
    def __init__(self, registry):
        self.registry = registry
        self.ox, self.oy, w, h = desktop.virtual_screen()
        root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)
        root.configure(bg=KEY)
        root.geometry(f"{w}x{h}+{self.ox}+{self.oy}")
        root.attributes("-topmost", True)
        root.attributes("-transparentcolor", KEY)
        self.canvas = tk.Canvas(root, width=w, height=h, bg=KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.font = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self.small = tkfont.Font(family="Segoe UI", size=10)
        self.banner_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#da3633", outline="", state="hidden")
        self.banner = self.canvas.create_text(w // 2, 18, font=tkfont.Font(family="Segoe UI", size=11, weight="bold"),
                                              fill="white", state="hidden",
                                              text="FreeRoam: agents PAUSED  (Ctrl+Alt+P to resume)")
        self.root = root
        self.sprites = {}
        root.deiconify()
        root.update_idletasks()
        self.hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
        ex = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE,
                              ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST)
        self._topmost()
        self._last_top = time.time()

    def _topmost(self):
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)

    def _tick(self):
        now = time.time()
        try:
            states, busy = self.registry.render_state(now)
            seen = set()
            for s in states:
                sp = self.sprites.get(s["name"])
                if sp is None:
                    sp = self.sprites[s["name"]] = _Sprite(self.canvas, self.font, self.small)
                sp.draw(s, self.ox, self.oy, now)
                seen.add(s["name"])
            for name, sp in self.sprites.items():
                if name not in seen:
                    sp.hide()
            if self.registry.global_pause:
                bx = self.canvas.bbox(self.banner)
                self.canvas.itemconfigure(self.banner, state="normal")
                if bx:
                    self.canvas.coords(self.banner_bg, bx[0] - 14, bx[1] - 6, bx[2] + 14, bx[3] + 6)
                self.canvas.itemconfigure(self.banner_bg, state="normal")
                self.canvas.tag_raise(self.banner_bg)
                self.canvas.tag_raise(self.banner)
            else:
                self.canvas.itemconfigure(self.banner, state="hidden")
                self.canvas.itemconfigure(self.banner_bg, state="hidden")
            if now - self._last_top > 2.0:
                self._topmost()
                self._last_top = now
        except Exception as exc:  # never let a drawing error kill the loop
            print(f"overlay: {exc}", flush=True)
            busy = False
        self.root.after(16 if busy else 50, self._tick)

    def run(self):
        self.root.after(50, self._tick)
        self.root.mainloop()

    def stop(self):
        try:
            self.root.after(0, self.root.destroy)
        except Exception:
            pass
