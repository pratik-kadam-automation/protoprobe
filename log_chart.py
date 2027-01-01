"""log_chart.py -- the chart of the Log lab: one lane per signal on a shared time axis, hover, zoom, points and marks; and the scatter of two signals. Plain Tk canvas."""
import bisect
import tkinter as tk

import log_data as ld
import themes
import ui_style

LEFT, RIGHT, TOP, AXIS, STRIP = 78, 12, 20, 20, 30
SMALL = (ui_style.FONT, 8)


class TimeChart(tk.Canvas):
    """signals: [Signal]. on_points(list of picked (time, {name: value})) and on_view() tell the screen about changes."""

    def __init__(self, parent, on_points=lambda p: None, on_view=lambda: None):
        super().__init__(parent, highlightthickness=0, borderwidth=0, background=themes.colour("field"), height=320)
        self.on_points, self.on_view = on_points, on_view
        self.signals, self.start, self.end, self.history = [], 0.0, 1.0, []
        self.points, self.marks, self.chosen = [], [], []                 # picked times (two at most), [(time, label)], times chosen in the scatter
        self._drag, self._later, self._menu = None, None, None
        for event, handler in (("<Configure>", lambda e: self.redraw_soon()), ("<Motion>", self._hover), ("<Leave>", lambda e: self.delete("hover")), ("<ButtonPress-1>", self._press),
                               ("<B1-Motion>", self._move), ("<ButtonRelease-1>", self._release), ("<MouseWheel>", self._wheel), ("<Button-3>", self._right),
                               ("<Double-Button-1>", lambda e: self.full()), ("<Left>", lambda e: self.pan(-0.25)), ("<Right>", lambda e: self.pan(0.25)),
                               ("<plus>", lambda e: self.zoom(0.5)), ("<minus>", lambda e: self.zoom(2))):
            self.bind(event, handler)

    # ---- the view ----
    def limits(self):
        full = [s for s in self.signals if s.t]
        if not full:
            return 0.0, 1.0
        a, b = min(s.t[0] for s in full), max(s.t[-1] for s in full)
        return (a, b) if b > a else (a - 1, a + 1)

    def show_signals(self, signals, keep=False):
        before = bool(self.signals)
        self.signals = list(signals)
        if not (keep and before):
            self.history = []
            self.start, self.end = self.limits()
        self.redraw()
        self.on_view()

    def view(self, a, b, remember=True):
        low, high = self.limits()
        size = max(2.0, min(b - a, high - low))
        a = max(low, min(a, high - size))
        if remember and (not self.history or self.history[-1] != (self.start, self.end)):
            self.history = self.history[-30:] + [(self.start, self.end)]
        self.start, self.end = a, a + size
        self.redraw_soon()
        self.on_view()

    def full(self):
        self.view(*self.limits())

    def back(self):
        if self.history:
            self.view(*self.history.pop(), remember=False)

    def zoom(self, factor, at=None):
        at = (self.start + self.end) / 2 if at is None else at
        self.view(at - (at - self.start) * factor, at + (self.end - at) * factor)

    def pan(self, part):
        d = (self.end - self.start) * part
        self.view(self.start + d, self.end + d, remember=False)

    def around(self, t, seconds=300):
        self.view(t - seconds, t + seconds)

    # ---- geometry ----
    def _right_edge(self):
        return max(LEFT + 20, self.winfo_width() - RIGHT)

    def _bottom(self):
        return max(TOP + 30, self.winfo_height() - AXIS - STRIP - 6)

    def x_of(self, t):
        return LEFT + (t - self.start) / (self.end - self.start) * (self._right_edge() - LEFT)

    def t_of(self, x):
        return self.start + (x - LEFT) / (self._right_edge() - LEFT) * (self.end - self.start)

    def lanes(self):
        """[(signal, top, bottom, low, high)] for what is on screen; the value range fits what is visible."""
        out, n = [], max(1, len(self.signals))
        height = (self._bottom() - TOP) / n
        for i, s in enumerate(self.signals):
            a, b = s.span(self.start, self.end)
            part = s.v[max(0, a - 1):b + 1]
            low, high = (min(part), max(part)) if part else (0.0, 1.0)
            if low == high:
                low, high = low - 0.5, high + 0.5
            out.append((s, TOP + i * height + 16, TOP + (i + 1) * height - 5, low, high))
        return out

    # ---- drawing ----
    def redraw_soon(self):
        if self._later is None:
            self._later = self.after(15, self.redraw)

    def redraw(self):
        if self._later is not None:
            self.after_cancel(self._later)
            self._later = None
        self.delete("all")
        c = themes.colour
        self.configure(background=c("field"))
        if not any(s.t for s in self.signals):
            self.create_text(self.winfo_width() / 2, self.winfo_height() / 2, text="Open a log, then tick signals or press Auto draw.", fill=c("muted"), font=(ui_style.FONT, 11))
            return
        right, bottom, width = self._right_edge(), self._bottom(), self._right_edge() - LEFT
        marks, step = ld.ticks(self.start, self.end)
        for t in marks:
            x = self.x_of(t)
            self.create_line(x, TOP, x, bottom, fill=c("border"), dash=(1, 4))
            self.create_text(x, bottom + 10, text=ld.clock(t, step < 60)[7:] if step < 86400 else ld.clock(t)[:6], fill=c("muted"), font=SMALL)
        self.create_text(LEFT, 9, anchor="w", text=ld.clock(self.start, True), fill=c("muted"), font=SMALL)
        self.create_text(right, 9, anchor="e", text=f"{ld.clock(self.end, True)}   ({ld.length(self.end - self.start)})", fill=c("muted"), font=SMALL)
        for s, top, low_y, low, high in self.lanes():
            self.create_line(LEFT, low_y + 4, right, low_y + 4, fill=c("border"))
            self.create_text(LEFT + 4, top - 8, anchor="w", text=s.name, fill=c("fg"), font=(ui_style.FONT, 9, "bold"))
            self.create_text(LEFT - 6, top, anchor="e", text=ld.show(high), fill=c("muted"), font=SMALL)
            self.create_text(LEFT - 6, low_y, anchor="e", text=ld.show(low), fill=c("muted"), font=SMALL)
            stairs, scale = s.two_state(), (low_y - top) / (high - low)
            for line in ld.columns(s, self.start, self.end, width):
                xy, last = [], None
                for t, v in line:
                    x, y = self.x_of(t), low_y - (v - low) * scale
                    if stairs and last is not None:
                        xy += (x, last)
                    xy += (x, y)
                    last = y
                if len(xy) == 2:
                    self.create_oval(xy[0] - 1, xy[1] - 1, xy[0] + 1, xy[1] + 1, outline=c("accent"))
                else:
                    self.create_line(*xy, fill=c("accent"))
                if len(line) < width / 8:                                  # zoomed in: every reading is a dot
                    for t, v in line:
                        x, y = self.x_of(t), low_y - (v - low) * scale
                        self.create_oval(x - 2, y - 2, x + 2, y + 2, fill=c("accent"), outline="")
        self.create_rectangle(0, TOP, LEFT - 72, bottom, fill=c("field"), outline="")
        for t in self.chosen[:3000]:
            if self.start <= t <= self.end:
                x = self.x_of(t)
                self.create_line(x, TOP, x, TOP + 6, fill=c("ok"), width=2)
        for t, label in self.marks:
            if self.start <= t <= self.end:
                x = self.x_of(t)
                self.create_line(x, TOP, x, bottom, fill=c("ok"), width=2)
                self.create_text(x + 3, bottom - 7, anchor="w", text=label, fill=c("ok"), font=SMALL)
        for n, t in enumerate(self.points):
            if self.start <= t <= self.end:
                x = self.x_of(t)
                self.create_line(x, TOP, x, bottom, fill=c("fail"), dash=(4, 2))
                self.create_text(x + 3, TOP + 6, anchor="w", text="AB"[n], fill=c("fail"), font=(ui_style.FONT, 9, "bold"))
        self._strip()

    def _strip(self):
        """The whole log in small, with the visible part framed."""
        c, (low_t, high_t) = themes.colour, self.limits()
        top, base, right = self.winfo_height() - STRIP, self.winfo_height() - 4, self._right_edge()
        self.create_rectangle(LEFT, top, right, base, outline=c("border"), fill=c("panel"))
        s = next(s for s in self.signals if s.t)
        low, high = min(s.v), max(s.v)
        k = (right - LEFT) / (high_t - low_t)
        for line in ld.columns(s, low_t, high_t, (right - LEFT) // 2):
            xy = [p for t, v in line for p in (LEFT + (t - low_t) * k, base - 3 - (v - low) / ((high - low) or 1) * (base - top - 6))]
            if len(xy) > 2:
                self.create_line(*xy, fill=c("muted"))
        self.create_rectangle(LEFT + (self.start - low_t) * k, top, max(LEFT + (self.end - low_t) * k, LEFT + (self.start - low_t) * k + 3), base, outline=c("accent"), width=2)

    # ---- hover ----
    def reading(self, t):
        """{name: value or None} at a time; None inside a gap."""
        out = {}
        for s in self.signals:
            i = s.nearest(t)
            out[s.name] = None if i is None else s.v[i]
        return out

    def _hover(self, event):
        self.delete("hover")
        if not any(s.t for s in self.signals) or not LEFT <= event.x <= self._right_edge() or not TOP <= event.y <= self._bottom():
            return
        c, t = themes.colour, self.t_of(event.x)
        self.create_line(event.x, TOP, event.x, self._bottom(), fill=c("fg"), tags="hover")
        self._tag(event.x, 9, ld.clock(t, True), middle=True)
        for s, top, low_y, low, high in self.lanes():
            i = s.nearest(t)
            if i is None:
                self._tag(event.x + 8, (top + low_y) / 2, "no data")
                continue
            x, y = self.x_of(s.t[i]), low_y - (s.v[i] - low) * (low_y - top) / (high - low)
            self.create_oval(x - 4, y - 4, x + 4, y + 4, outline=c("fg"), width=2, tags="hover")
            self._tag(x + 8, min(max(y, top + 4), low_y - 4), ld.show(s.v[i]))

    def _tag(self, x, y, text, middle=False):
        c = themes.colour
        item = self.create_text(x, y, text=text, anchor="center" if middle else "w", fill=c("accent_fg"), font=(ui_style.FONT, 9, "bold"), tags="hover")
        box = self.bbox(item)
        shift = min(0, self.winfo_width() - 4 - box[2])
        if shift:
            self.move(item, shift if middle else -(box[2] - box[0]) - 16, 0)
            box = self.bbox(item)
        self.tag_raise(item, self.create_rectangle(box[0] - 3, box[1] - 1, box[2] + 3, box[3] + 1, fill=c("accent"), outline="", tags="hover"))

    # ---- mouse ----
    def _press(self, event):
        self.focus_set()
        self._drag = ("strip" if event.y >= self.winfo_height() - STRIP else "box", event.x)
        if self._drag[0] == "strip":
            self._to_strip(event.x)

    def _to_strip(self, x):
        low, high = self.limits()
        t = low + (x - LEFT) / (self._right_edge() - LEFT) * (high - low)
        half = (self.end - self.start) / 2
        self.view(t - half, t + half, remember=False)

    def _move(self, event):
        if not self._drag:
            return
        if self._drag[0] == "strip":
            self._to_strip(event.x)
            return
        self.delete("hover", "drag")
        self.create_rectangle(self._drag[1], TOP, event.x, self._bottom(), outline=themes.colour("accent"), dash=(3, 3), tags="drag")
        a, b = self.t_of(self._drag[1]), self.t_of(event.x)
        self._tag((self._drag[1] + event.x) / 2, 9, ld.length(b - a), middle=True)

    def _release(self, event):
        drag, self._drag = self._drag, None
        self.delete("drag", "hover")
        if not drag or drag[0] == "strip" or not any(s.t for s in self.signals):
            return
        if abs(event.x - drag[1]) >= 6:
            a, b = sorted((self.t_of(max(LEFT, min(self._right_edge(), x))) for x in (drag[1], event.x)))
            self.view(a, b)
        elif LEFT <= event.x <= self._right_edge():
            self.pick(self.t_of(event.x))

    def pick(self, t):
        """First click A, second click B, third starts again. A point sits on a real reading of the first signal when there is one."""
        i = self.signals[0].nearest(t) if self.signals else None
        t = self.signals[0].t[i] if i is not None else t
        self.points = self.points + [t] if len(self.points) == 1 else [t]
        self.redraw()
        self.on_points([(p, self.reading(p)) for p in self.points])

    def _wheel(self, event):
        x = min(max(event.x, LEFT), self._right_edge())
        self.zoom(0.8 if event.delta > 0 else 1.25, self.t_of(x))
        return "break"

    def _right(self, event):
        if not any(s.t for s in self.signals) or not LEFT <= event.x <= self._right_edge():
            return
        t = self.t_of(event.x)
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Mark this moment", command=lambda: self.mark(t))
        menu.add_command(label="Zoom to 5 minutes each side", command=lambda: self.around(t))
        menu.add_command(label="Remove the nearest mark", command=lambda: self.unmark(t), state="normal" if self.marks else "disabled")
        menu.add_command(label="Clear A and B", command=self.clear_points, state="normal" if self.points else "disabled")
        self._menu = menu
        menu.tk_popup(event.x_root, event.y_root)

    def mark(self, t, label=None):
        bisect.insort(self.marks, (t, label or f"mark {len(self.marks) + 1}"))
        self.redraw()
        self.on_view()

    def unmark(self, t):
        if self.marks:
            self.marks.remove(min(self.marks, key=lambda m: abs(m[0] - t)))
            self.redraw()
            self.on_view()

    def clear_points(self):
        self.points = []
        self.redraw()
        self.on_points([])


class Scatter(tk.Canvas):
    """One dot per moment: a across, b up. Hover names the moment; a dragged box gives the chosen times to on_choose; a click goes to that moment."""
    MOST = 4000

    def __init__(self, parent, on_choose=lambda times: None, on_go=lambda t: None):
        super().__init__(parent, highlightthickness=0, borderwidth=0, background=themes.colour("field"), width=420)
        self.on_choose, self.on_go, self.names, self.data, self.shown, self._from = on_choose, on_go, ("", ""), [], [], None
        for event, handler in (("<Configure>", lambda e: self.redraw()), ("<Motion>", self._hover), ("<Leave>", lambda e: self.delete("hover")), ("<ButtonPress-1>", self._press),
                               ("<B1-Motion>", self._move), ("<ButtonRelease-1>", self._release)):
            self.bind(event, handler)

    def show(self, a, b, start, end):
        self.names = (a.name, b.name)
        self.data = ld.pairs(a, b, start, end)
        self.redraw()

    def redraw(self):
        self.delete("all")
        c = themes.colour
        self.configure(background=c("field"))
        w, h = self.winfo_width(), self.winfo_height()
        self.shown = []
        if not self.data:
            self.create_text(w / 2, h / 2, text="No readings at the same moment in this view.", fill=c("muted"))
            return
        xs, ys = [p[1] for p in self.data], [p[2] for p in self.data]
        box = (64, 12, max(90, w - 12), max(40, h - 40))
        lx, hx, ly, hy = min(xs), max(xs), min(ys), max(ys)
        hx, hy = hx if hx > lx else lx + 1, hy if hy > ly else ly + 1
        self.create_rectangle(*box, outline=c("border"))
        for text, x, y, anchor in ((ld.show(lx), box[0], box[3] + 10, "w"), (ld.show(hx), box[2], box[3] + 10, "e"), (ld.show(ly), box[0] - 4, box[3], "e"), (ld.show(hy), box[0] - 4, box[1], "e")):
            self.create_text(x, y, text=text, anchor=anchor, fill=c("muted"), font=SMALL)
        self.create_text((box[0] + box[2]) / 2, h - 12, text=self.names[0], fill=c("fg"), font=SMALL)
        self.create_text(12, (box[1] + box[3]) / 2, text=self.names[1], angle=90, fill=c("fg"), font=SMALL)
        for t, a, b in self.data[::len(self.data) // self.MOST + 1]:
            x, y = box[0] + (a - lx) / (hx - lx) * (box[2] - box[0]), box[3] - (b - ly) / (hy - ly) * (box[3] - box[1])
            self.shown.append((x, y, t, a, b))
            self.create_rectangle(x - 1, y - 1, x + 1, y + 1, outline=c("accent"), fill=c("accent"))
        self._scale = (box, lx, hx, ly, hy)

    def _near(self, x, y, reach=8):
        if not self.shown:
            return None
        p = min(self.shown, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)
        return p if (p[0] - x) ** 2 + (p[1] - y) ** 2 <= reach ** 2 else None

    def _hover(self, event):
        self.delete("hover")
        p = self._near(event.x, event.y)
        if p:
            c = themes.colour
            self.create_oval(p[0] - 4, p[1] - 4, p[0] + 4, p[1] + 4, outline=c("fg"), width=2, tags="hover")
            item = self.create_text(self.winfo_width() - 14, 16, anchor="ne", justify="right", tags="hover", fill=c("accent_fg"), font=(ui_style.FONT, 9, "bold"),
                                    text=f"{ld.clock(p[2], True)}\n{self.names[0]} = {ld.show(p[3])}\n{self.names[1]} = {ld.show(p[4])}")
            b = self.bbox(item)
            self.tag_raise(item, self.create_rectangle(b[0] - 4, b[1] - 2, b[2] + 4, b[3] + 2, fill=c("accent"), outline="", tags="hover"))

    def _press(self, event):
        self._from = (event.x, event.y)

    def _move(self, event):
        if self._from:
            self.delete("hover", "drag")
            self.create_rectangle(*self._from, event.x, event.y, outline=themes.colour("ok"), dash=(3, 3), tags="drag")

    def _release(self, event):
        start, self._from = self._from, None
        if not start or not self.data:
            return
        if abs(event.x - start[0]) + abs(event.y - start[1]) < 8:
            self.delete("drag")
            p = self._near(event.x, event.y)
            if p:
                self.on_go(p[2])
            return
        box, lx, hx, ly, hy = self._scale
        ax, bx = sorted((lx + (x - box[0]) / (box[2] - box[0]) * (hx - lx) for x in (start[0], event.x)))
        ay, by = sorted((ly + (box[3] - y) / (box[3] - box[1]) * (hy - ly) for y in (start[1], event.y)))
        self.on_choose([t for t, a, b in self.data if ax <= a <= bx and ay <= b <= by])
