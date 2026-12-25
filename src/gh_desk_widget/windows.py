"""The few Windows-only calls the widget needs. Each does nothing on other systems."""

from __future__ import annotations

import sys
import tkinter as tk

ON_WINDOWS = sys.platform == "win32"

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2
GA_ROOT = 2
GW_HWNDPREV = 3
HWND_TOP = 0
HWND_BOTTOM = 1
SWP_NOSIZE_NOMOVE_NOACTIVATE = 0x0001 | 0x0002 | 0x0010
DESKTOP_CLASSES = ("Progman", "WorkerW")

if ON_WINDOWS:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
    user32.GetWindow.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT)


def enable_dpi_awareness() -> None:
    """Draw sharp text on scaled displays. Must run before the first window exists."""
    if ON_WINDOWS:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # system DPI aware


def round_corners(root: tk.Tk) -> None:
    """Ask Windows 11 for its rounded corners. Older versions ignore the request."""
    if not ON_WINDOWS:
        return
    preference = ctypes.c_int(DWMWCP_ROUND)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(
        wintypes.HWND(_handle(root)),
        wintypes.DWORD(DWMWA_WINDOW_CORNER_PREFERENCE),
        ctypes.byref(preference),
        wintypes.DWORD(ctypes.sizeof(preference)),
    )


def _handle(root: tk.Tk) -> int:
    return user32.GetAncestor(root.winfo_id(), GA_ROOT)


class DesktopLayer:
    """Keeps the widget on the desktop: behind other windows, but still there after Win+D."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.last: int | None = None

    def reset(self) -> None:
        self.last = None

    def update(self) -> None:
        """Act when another window comes to the front. Cheap enough to call often."""
        if not ON_WINDOWS:
            return
        front = user32.GetForegroundWindow()
        if not front or front == self.last:
            return
        self.last = front
        own = _handle(self.root)
        if front == own:
            return
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(front, name, 64)
        after = HWND_BOTTOM
        if name.value in DESKTOP_CLASSES:
            # "Show desktop" lifts the desktop over every window, so go just above it.
            after = user32.GetWindow(front, GW_HWNDPREV) or HWND_TOP
            if after == own:
                return
        user32.SetWindowPos(own, after, 0, 0, 0, 0, SWP_NOSIZE_NOMOVE_NOACTIVATE)
