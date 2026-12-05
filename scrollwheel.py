"""scrollwheel.py -- mouse-wheel scrolling for a screen built on a Canvas. The old per-canvas binding stopped working as soon as the pointer moved over a button or
label inside the page (Tk reports that as leaving the canvas), so the page only scrolled over empty gaps. One global binding instead: scroll the canvas whenever the pointer
is anywhere inside it, except over a list, table or text box that has something of its own to scroll."""
import tkinter as tk
from tkinter import ttk

OWN_SCROLL = (tk.Listbox, ttk.Treeview)


def _inside(widget, ancestor):
    while widget is not None:
        if widget is ancestor:
            return True
        widget = getattr(widget, "master", None)
    return False


def _has_own_scroll(widget):
    if isinstance(widget, OWN_SCROLL):
        return True
    if isinstance(widget, tk.Text):
        try:
            first, last = widget.yview()
            return not (first <= 0.0 and last >= 1.0)             # a short note box has nothing to scroll: let the page move
        except tk.TclError:
            return False
    return False


def units(event):
    """-1 up / +1 down, for Windows / macOS (delta) and Linux (Button-4 / Button-5)."""
    if getattr(event, "num", 0) == 4 or event.delta > 0:
        return -1
    if getattr(event, "num", 0) == 5 or event.delta < 0:
        return 1
    return 0


def attach(canvas):
    """Make the wheel scroll `canvas` while it is on screen. Returns the handler (for tests)."""
    def on_wheel(event):
        try:
            if not canvas.winfo_ismapped():
                return None
            under = canvas.winfo_containing(event.x_root, event.y_root)
            if under is None or not _inside(under, canvas) or _has_own_scroll(under):
                return None
            step = units(event)
            if step:
                canvas.yview_scroll(step, "units")
        except tk.TclError:
            return None
        return None
    for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        canvas.bind_all(seq, on_wheel, add="+")
    return on_wheel
