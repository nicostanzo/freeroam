"""Win32 window style helpers used by the transparent cursor overlay."""

import ctypes

user32 = ctypes.windll.user32

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000      # Required for color-key transparency.
WS_EX_TRANSPARENT = 0x00000020  # Let mouse clicks pass straight through.
WS_EX_TOOLWINDOW = 0x00000080   # Hide from Alt+Tab and the taskbar.
WS_EX_NOACTIVATE = 0x08000000   # Never steal keyboard focus.
WS_EX_TOPMOST = 0x00000008      # Stay above normal windows.

HWND_TOPMOST = -1
SWP_KEEP_TOP = 0x0001 | 0x0002 | 0x0010 | 0x0020  # NOSIZE | NOMOVE | NOACTIVATE | FRAMECHANGED


def make_clickthrough(tk_root):
    """Apply Win32 flags so clicks pass through a Tkinter window, and return its hwnd."""
    hwnd = user32.GetParent(tk_root.winfo_id()) or tk_root.winfo_id()
    current_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    new_style = (
        current_style
        | WS_EX_LAYERED
        | WS_EX_TRANSPARENT
        | WS_EX_TOOLWINDOW
        | WS_EX_NOACTIVATE
        | WS_EX_TOPMOST
    )
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
    keep_on_top(hwnd)
    return hwnd


def keep_on_top(hwnd):
    """Re-assert always-on-top Z-order without stealing focus."""
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_KEEP_TOP)
