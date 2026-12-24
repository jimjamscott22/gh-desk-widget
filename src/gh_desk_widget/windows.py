"""The few Windows-only calls the widget needs. Each does nothing on other systems."""

from __future__ import annotations

import sys
import tkinter as tk

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2


def enable_dpi_awareness() -> None:
    """Draw sharp text on scaled displays. Must run before the first window exists."""
    if sys.platform != "win32":
        return
    import ctypes

    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # system DPI aware


def round_corners(root: tk.Tk) -> None:
    """Ask Windows 11 for its rounded corners. Older versions ignore the request."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    preference = ctypes.c_int(DWMWCP_ROUND)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(
        wintypes.HWND(int(root.wm_frame(), 16)),
        wintypes.DWORD(DWMWA_WINDOW_CORNER_PREFERENCE),
        ctypes.byref(preference),
        wintypes.DWORD(ctypes.sizeof(preference)),
    )
