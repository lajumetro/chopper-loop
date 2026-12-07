"""Tk widgets: theming, crosshair plots, gauge, icons, and live buck circuit diagram."""
from __future__ import annotations

import math
import tkinter as tk

FONT = "Bahnschrift"
MONO = "Consolas"

# Chart series: slots 1-3 validated categorical palette (CVD dE >= 12.6 in both themes).
PALETTES = {
    "dark": {
        "bg": "#0e0f10", "panel": "#17181a", "panel2": "#1f2023", "line": "#2c2e31",
        "grid": "#202225", "field": "#6b6f75",
        "text": "#ececea", "muted": "#a1a39f", "accent": "#ffc20e",
        "on_accent": "#0e0f10", "accent_ink": "#ffc20e",
        "danger": "#ff7a6b", "on_danger": "#0e0f10", "ok": "#7fd49b", "warn": "#ffb04a",
        "btn_active": "#26282c", "primary_active": "#ffd23f", "danger_active": "#ff9a8e",
        "s1": "#338ced", "s2": "#e76624", "s3": "#00a888",
    },
    "light": {
        "bg": "#f4f4f1", "panel": "#e7e7e3", "panel2": "#dcdcd6", "line": "#cbcbc5",
        "grid": "#e2e2dd", "field": "#7d7f83",
        "text": "#17181a", "muted": "#55575a", "accent": "#ffc20e",
        "on_accent": "#17181a", "accent_ink": "#8f6200",
        "danger": "#c4321f", "on_danger": "#ffffff", "ok": "#1d7a3c", "warn": "#9a5b00",
        "btn_active": "#d6d6d0", "primary_active": "#ffd23f", "danger_active": "#a8291a",
        "s1": "#257de0", "s2": "#f47230", "s3": "#00b894",
    },
}


class UI:
    """Themed widget factory. Each widget registers its restyle callback so
    switching themes only needs apply()."""

    def __init__(self, root, theme="dark"):
        self.root = root
        self.theme = theme
        self._styles = []
        self.f_brand = (FONT, 20, "bold")
        self.f_h1 = (FONT, 20, "bold")
        self.f_h2 = (FONT, 12, "bold")
        self.f_sub = (FONT, 9, "bold")
        self.f_body = (FONT, 10)
        self.f_label = (FONT, 9)
        self.f_small = (FONT, 8)
        self.f_num_hero = (FONT, 34, "bold")
        self.f_num_big = (FONT, 22, "bold")
        self.f_num = (FONT, 13, "bold")
        self.f_nav = (FONT, 11)
        self.f_mono = (MONO, 9)

    def c(self, key):
        return PALETTES[self.theme][key]

    def style(self, widget, fn):
        self._styles.append((widget, fn))
        fn(widget)
        return widget

    def apply(self):
        alive = []
        for w, fn in self._styles:
            try:
                if w.winfo_exists():
                    fn(w)
                    alive.append((w, fn))
            except tk.TclError:
                pass
        self._styles = alive

    # ------------------------------------------------------------ primitives
    def frame(self, parent, bg="bg", **kw):
        return self.style(tk.Frame(parent, bd=0, **kw), lambda w: w.configure(bg=self.c(bg)))

    def label(self, parent, text="", fg="text", bg="bg", font=None, **kw):
        lb = tk.Label(parent, text=text, font=font or self.f_body, bd=0, **kw)
        return self.style(lb, lambda w: w.configure(bg=self.c(bg), fg=self.c(fg)))

    def dyn_label(self, parent, text="", bg="bg", font=None, **kw):
        """Label whose color is controlled by the caller via .role (palette key)."""
        lb = tk.Label(parent, text=text, font=font or self.f_body, bd=0, **kw)
        lb.role = "text"
        return self.style(lb, lambda w: w.configure(bg=self.c(bg), fg=self.c(w.role)))

    def set_role(self, lb, role, text=None):
        lb.role = role
        if text is None:
            lb.configure(fg=self.c(role))
        else:
            lb.configure(fg=self.c(role), text=text)

    def button(self, parent, text, command, kind="normal", bg="bg", **kw):
        b = tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                      padx=kw.pop("padx", 14), pady=kw.pop("pady", 7), font=kw.pop("font", self.f_body),
                      cursor="hand2", highlightthickness=2, **kw)
        b.kind = kind

        def st(w):
            k = w.kind
            if k == "primary":
                w.configure(bg=self.c("accent"), fg=self.c("on_accent"),
                            activebackground=self.c("primary_active"), activeforeground=self.c("on_accent"),
                            highlightbackground=self.c(bg), highlightcolor=self.c("text"))
            elif k == "danger":
                w.configure(bg=self.c("danger"), fg=self.c("on_danger"),
                            activebackground=self.c("danger_active"), activeforeground=self.c("on_danger"),
                            highlightbackground=self.c(bg), highlightcolor=self.c("text"))
            elif k == "ghost":
                w.configure(bg=self.c(bg), fg=self.c("muted"), activebackground=self.c("btn_active"),
                            activeforeground=self.c("text"), highlightbackground=self.c(bg),
                            highlightcolor=self.c("accent_ink"))
            elif k == "selected":
                w.configure(bg=self.c("panel2"), fg=self.c("accent_ink"), activebackground=self.c("btn_active"),
                            activeforeground=self.c("accent_ink"), highlightbackground=self.c(bg),
                            highlightcolor=self.c("accent_ink"))
            else:
                w.configure(bg=self.c("panel"), fg=self.c("text"), activebackground=self.c("btn_active"),
                            activeforeground=self.c("text"), disabledforeground=self.c("muted"),
                            highlightbackground=self.c(bg), highlightcolor=self.c("accent_ink"))
        b._restyle = lambda: st(b)
        return self.style(b, st)

    def set_kind(self, b, kind):
        b.kind = kind
        b._restyle()

    def entry(self, parent, width=9, bg="bg", justify="right"):
        box = self.frame(parent, "field")
        inner = self.frame(box, "panel")
        inner.pack(padx=1, pady=1)
        e = tk.Entry(inner, width=width, justify=justify, relief="flat", bd=0, font=self.f_body,
                     insertwidth=1)
        e.pack(padx=8, pady=5)
        self.style(e, lambda w: w.configure(bg=self.c("panel"), fg=self.c("text"),
                                            insertbackground=self.c("text"),
                                            disabledbackground=self.c("panel"),
                                            disabledforeground=self.c("muted"),
                                            selectbackground=self.c("line")))
        e.bind("<FocusIn>", lambda _e: box.configure(bg=self.c("accent_ink")))
        e.bind("<FocusOut>", lambda _e: box.configure(bg=self.c("field")))
        return box, e

    def slider(self, parent, lo, hi, step, length=170, command=None, bg="bg"):
        """Themed horizontal slider (no built-in readout; caller renders value)."""
        s = tk.Scale(parent, from_=lo, to=hi, resolution=step, orient="horizontal", length=length,
                     showvalue=False, sliderrelief="flat", sliderlength=16, width=12, bd=0,
                     highlightthickness=0, command=command, cursor="hand2")
        return self.style(s, lambda w: w.configure(bg=self.c("accent"), activebackground=self.c("primary_active"),
                                                   troughcolor=self.c("panel2"), highlightbackground=self.c(bg)))

    def hline(self, parent, color="line"):
        return self.style(tk.Frame(parent, height=1, bd=0), lambda w: w.configure(bg=self.c(color)))

    def vline(self, parent, color="line"):
        return self.style(tk.Frame(parent, width=1, bd=0), lambda w: w.configure(bg=self.c(color)))

    def section(self, parent, title, note=None, pady=(18, 0), right=None):
        """Top-ruled section with title. Returns (body_frame, header_row)."""
        outer = self.frame(parent)
        outer.pack(fill="x", pady=pady)
        self.hline(outer).pack(fill="x")
        head = self.frame(outer)
        head.pack(fill="x", pady=(10, 0))
        self.label(head, title, font=self.f_h2).pack(side="left")
        if note:
            self.label(outer, note, fg="muted", font=self.f_label, justify="left",
                       wraplength=860).pack(anchor="w", pady=(2, 0))
        body = self.frame(outer)
        body.pack(fill="both", expand=True, pady=(10, 0))
        return body, head

    def text(self, parent, height=8, font=None, **kw):
        t = tk.Text(parent, height=height, relief="flat", bd=0, font=font or self.f_mono, wrap="word",
                    highlightthickness=1, padx=8, pady=6, **kw)

        def st(w):
            w.configure(bg=self.c("bg"), fg=self.c("text"), insertbackground=self.c("text"),
                        selectbackground=self.c("line"), highlightbackground=self.c("line"),
                        highlightcolor=self.c("accent_ink"))
            for tag, role in (("muted", "muted"), ("ok", "ok"), ("err", "danger"), ("evt", "accent_ink"),
                              ("tx", "s1"), ("warn", "warn"), ("b", "text")):
                w.tag_configure(tag, foreground=self.c(role))
            w.tag_configure("b", font=(FONT, 10, "bold"))
        return self.style(t, st)


def nice_ticks(lo, hi, n=5):
    """Round ticks (1, 2, 2.5, 5 x 10^k) covering lo..hi."""
    if hi <= lo:
        hi = lo + 1.0
    raw = (hi - lo) / max(1, n)
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        step = m * mag
        if step >= raw:
            break
    start = math.floor(lo / step) * step
    ticks = []
    v = start
    while v <= hi + step * 0.5 and len(ticks) < 20:
        ticks.append(round(v, 10))
        v += step
    return ticks, step


def fmt_num(v, step=None):
    """Compact number formatting. With `step`, decimals follow tick spacing."""
    if step is not None:
        dec = math.ceil(-math.log10(step) - 1e-9)
        if abs(step / 10 ** math.floor(math.log10(step)) - 2.5) < 1e-6:
            dec += 1
        return "%.*f" % (max(0, dec), v)
    a = abs(v)
    return "%.0f" % v if a >= 100 else "%.1f" % v if a >= 10 else "%.2f" % v if a >= 1 else "%.3f" % v


class Plot(tk.Canvas):
    """Single y-axis line plot with legend, nice ticks, and crosshair.

    set_data(x, series): series = [dict(label, role, ys, unit, dash=None, width=2)].
    Plots in the same `group` share crosshair position (stacked scope plots).
    """

    PAD_L, PAD_R, PAD_T, PAD_B = 54, 16, 30, 24

    def __init__(self, master, ui: UI, height=200, title="", xfmt=None, xunit="",
                 ylim=None, include_zero=False, empty="Waiting for data...", bg="bg"):
        super().__init__(master, height=height, highlightthickness=0, bd=0, cursor="crosshair")
        self.ui = ui
        self.bgkey = bg
        self.title = title
        self.xfmt = xfmt or (lambda v: fmt_num(v))
        self.xunit = xunit
        self.ylim = ylim
        self.include_zero = include_zero
        self.empty = empty
        self.badge = ""
        self.x = []
        self.series = []
        self.group = [self]
        self.cursor_i = None
        self.marks = []                 # [(x, text)] vertical marker lines (e.g. trigger)
        self._geom = None
        ui.style(self, lambda w: w.configure(bg=ui.c(bg)))
        self.bind("<Configure>", lambda _e: self.redraw())
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda _e: self._set_cursor_all(None))

    def set_data(self, x, series):
        self.x = x
        self.series = series
        if self.cursor_i is not None and self.cursor_i >= len(x):
            self.cursor_i = None
        self.redraw()

    # ------------------------------------------------------------ drawing
    def _yrange(self):
        if self.ylim:
            return self.ylim
        vals = [v for s in self.series for v in s["ys"] if v is not None and v == v]
        if not vals:
            return 0.0, 1.0
        lo, hi = min(vals), max(vals)
        if self.include_zero:
            lo = min(lo, 0.0)
        span = hi - lo
        if span < 1e-6:
            span = max(abs(hi) * 0.1, 0.1)
            lo -= span / 2
            hi += span / 2
        return lo - span * 0.08, hi + span * 0.12

    def redraw(self):
        ui = self.ui
        c = ui.c
        self.delete("all")
        w = max(self.winfo_width(), 50)
        h = max(self.winfo_height(), 50)
        L, R, T, B = self.PAD_L, self.PAD_R, self.PAD_T, self.PAD_B
        pw, ph = max(10, w - L - R), max(10, h - T - B)
        lo, hi = self._yrange()
        ticks, step = nice_ticks(lo, hi, 4)
        ticks = [t for t in ticks if lo - 1e-9 <= t <= hi + 1e-9]

        def Y(v):
            return T + ph * (hi - v) / (hi - lo)
        for t in ticks:
            y = Y(t)
            self.create_line(L, y, L + pw, y, fill=c("grid"))
            self.create_text(L - 8, y, anchor="e", fill=c("muted"), font=ui.f_small, text=fmt_num(t, step))
        self.create_line(L, T + ph, L + pw, T + ph, fill=c("line"))
        # title + legend (text uses text ink, swatch carries series identity)
        tt = self.create_text(L, 12, anchor="w", fill=c("text"), font=ui.f_sub, text=self.title)
        if self.badge:
            bx = self.bbox(tt)[2] + 10
            bt = self.create_text(bx + 6, 12, anchor="w", fill=c("accent_ink"), font=ui.f_small, text=self.badge)
            bb = self.bbox(bt)
            self.tag_lower(self.create_rectangle(bb[0] - 6, bb[1] - 2, bb[2] + 6, bb[3] + 2, fill=c("panel2"),
                                                 outline=""), bt)
        xr = L + pw
        for s in reversed(self.series):
            last = next((v for v in reversed(s["ys"]) if v is not None), None) if s["ys"] else None
            ci = self.cursor_i
            if ci is not None and ci < len(s["ys"]) and s["ys"][ci] is not None:
                last = s["ys"][ci]
            txt = s["label"] + ("  %s %s" % (fmt_num(last), s.get("unit", "")) if last is not None else "")
            tid = self.create_text(xr, 12, anchor="e", fill=c("text"), font=ui.f_label, text=txt.rstrip())
            x0 = self.bbox(tid)[0]
            dash = s.get("dash")
            self.create_line(x0 - 22, 12, x0 - 6, 12, fill=c(s["role"]), width=2, dash=dash)
            xr = x0 - 34
        n = len(self.x)
        if n < 2:
            self.create_text(L + pw / 2, T + ph / 2, fill=c("muted"), font=ui.f_body, text=self.empty)
            self._geom = None
            return
        x0, x1 = self.x[0], self.x[-1]
        if x1 == x0:
            x1 = x0 + 1

        def X(v):
            return L + pw * (v - x0) / (x1 - x0)
        xt, xstep = nice_ticks(x0, x1, max(2, int(pw / 110)))
        for t in xt:
            if x0 <= t <= x1:
                xx = X(t)
                self.create_line(xx, T + ph, xx, T + ph + 4, fill=c("line"))
                self.create_text(xx, T + ph + 13, fill=c("muted"), font=ui.f_small,
                                 text=self.xfmt(t) + (self.xunit if t == xt[-1] or t + xstep > x1 else ""))
        for mx, mtxt in self.marks:
            if x0 <= mx <= x1:
                xx = X(mx)
                self.create_line(xx, T, xx, T + ph, fill=c("muted"), dash=(2, 3))
                self.create_text(xx + 4, T + 2, anchor="nw", fill=c("muted"), font=ui.f_small, text=mtxt)
        stride = max(1, int(n / (pw * 1.5)))
        for s in self.series:
            ys = s["ys"]
            pts = []
            for i in range(0, min(n, len(ys)), stride):
                v = ys[i]
                if v is None:
                    if len(pts) >= 4:
                        self.create_line(*pts, fill=c(s["role"]), width=s.get("width", 2), dash=s.get("dash"))
                    pts = []
                    continue
                pts += [X(self.x[i]), Y(min(max(v, lo), hi))]
            if len(pts) >= 4:
                self.create_line(*pts, fill=c(s["role"]), width=s.get("width", 2), dash=s.get("dash"),
                                 capstyle="round", joinstyle="round")
        self._geom = (L, T, pw, ph, x0, x1, lo, hi)
        self._draw_cursor()

    def _draw_cursor(self):
        self.delete("cur")
        if self._geom is None or self.cursor_i is None or self.cursor_i >= len(self.x):
            return
        c = self.ui.c
        L, T, pw, ph, x0, x1, lo, hi = self._geom
        i = self.cursor_i
        xx = L + pw * (self.x[i] - x0) / (x1 - x0)
        self.create_line(xx, T, xx, T + ph, fill=c("muted"), tags="cur")
        for s in self.series:
            if i < len(s["ys"]) and s["ys"][i] is not None:
                yy = T + ph * (hi - min(max(s["ys"][i], lo), hi)) / (hi - lo)
                self.create_oval(xx - 4, yy - 4, xx + 4, yy + 4, fill=c(s["role"]),
                                 outline=c(self.bgkey), width=2, tags="cur")
        lab = self.xfmt(self.x[i]) + self.xunit
        tid = self.create_text(xx, T + ph + 13, fill=c("text"), font=self.ui.f_small, text=lab, tags="cur")
        bb = self.bbox(tid)
        r = self.create_rectangle(bb[0] - 4, bb[1] - 1, bb[2] + 4, bb[3] + 1, fill=c("panel2"),
                                  outline="", tags="cur")
        self.tag_lower(r, tid)

    def _motion(self, e):
        if self._geom is None or not self.x:
            return
        L, T, pw, ph, x0, x1, lo, hi = self._geom
        xv = x0 + (e.x - L) / pw * (x1 - x0)
        # x is sorted: find nearest index via binary search
        lo_i, hi_i = 0, len(self.x) - 1
        while lo_i < hi_i:
            mid = (lo_i + hi_i) // 2
            if self.x[mid] < xv:
                lo_i = mid + 1
            else:
                hi_i = mid
        self._set_cursor_all(xv if 0 <= e.x - L <= pw else None, lo_i)

    def _set_cursor_all(self, xv, i=None):
        for p in self.group:
            if xv is None:
                p.cursor_i = None
            elif p is self:
                p.cursor_i = i
            elif p.x:
                p.cursor_i = min(range(len(p.x)), key=lambda k: abs(p.x[k] - xv)) if len(p.x) < 64 else \
                    p._nearest(xv)
            p.redraw()

    def _nearest(self, xv):
        lo_i, hi_i = 0, len(self.x) - 1
        while lo_i < hi_i:
            mid = (lo_i + hi_i) // 2
            if self.x[mid] < xv:
                lo_i = mid + 1
            else:
                hi_i = mid
        return lo_i


def link_plots(plots):
    for p in plots:
        p.group = plots


class Gauge(tk.Canvas):
    """240-degree arc gauge. Threshold above `warn` (full-scale fraction) is marked."""

    def __init__(self, master, ui: UI, label, maximum, unit, size=118, warn=None):
        super().__init__(master, width=size, height=size, highlightthickness=0, bd=0)
        self.ui, self.label, self.maximum, self.unit, self.size = ui, label, maximum, unit, size
        self.value = None
        self.limit = warn
        ui.style(self, lambda w: (w.configure(bg=ui.c("bg")), w.redraw()))

    def set(self, value, limit=None):
        self.value = value
        if limit is not None:
            self.limit = limit
        self.redraw()

    def redraw(self):
        c, s = self.ui.c, self.size
        self.delete("all")
        pad = 12
        box = (pad, pad, s - pad, s - pad)
        self.create_arc(*box, start=210, extent=-240, style="arc", outline=c("line"), width=7)
        if self.limit:
            r = max(0.0, min(1.0, self.limit / self.maximum))
            a = math.radians(210 - 240 * r)
            cx = cy = s / 2
            rr = (s - 2 * pad) / 2
            self.create_line(cx + math.cos(a) * (rr - 8), cy - math.sin(a) * (rr - 8),
                             cx + math.cos(a) * (rr + 8), cy - math.sin(a) * (rr + 8),
                             fill=c("danger"), width=2)
        if self.value is not None:
            r = max(0.0, min(1.0, self.value / self.maximum))
            over = self.limit is not None and self.value > self.limit
            self.create_arc(*box, start=210, extent=-240 * r, style="arc",
                            outline=c("danger") if over else c("accent_ink"), width=7)
            val = fmt_num(self.value)
        else:
            val = "--"
        self.create_text(s / 2, s / 2 - 6, text=val, fill=c("text"), font=(FONT, 17, "bold"))
        self.create_text(s / 2, s / 2 + 15, text=self.unit, fill=c("muted"), font=(FONT, 9))
        self.create_text(s / 2, s - 8, text=self.label, fill=c("muted"), font=(FONT, 9))


class IconButton(tk.Canvas):
    """Drawn icon button (theme, help)."""

    def __init__(self, master, ui: UI, icon, command, size=34, bg="bg", tip=""):
        super().__init__(master, width=size, height=size, highlightthickness=0, bd=0, takefocus=1,
                         cursor="hand2")
        self.ui, self.icon, self.command, self.size, self.bgkey = ui, icon, command, size, bg
        self.focused = self.hover = False
        for ev in ("<Button-1>", "<Return>", "<space>"):
            self.bind(ev, lambda _e: self.command())
        self.bind("<FocusIn>", lambda _e: self._flag("focused", True))
        self.bind("<FocusOut>", lambda _e: self._flag("focused", False))
        self.bind("<Enter>", lambda _e: self._flag("hover", True))
        self.bind("<Leave>", lambda _e: self._flag("hover", False))
        ui.style(self, lambda w: w.redraw())

    def _flag(self, k, v):
        setattr(self, k, v)
        self.redraw()

    def set_icon(self, icon):
        self.icon = icon
        self.redraw()

    def redraw(self):
        c, s = self.ui.c, self.size
        self.configure(bg=c(self.bgkey))
        self.delete("all")
        if self.hover:
            self.create_rectangle(1, 1, s - 1, s - 1, fill=c("btn_active"), outline="")
        ink = c("accent_ink") if self.focused else c("text")
        cx = cy = s / 2
        if self.icon == "sun":
            r = s * 0.15
            self.create_oval(cx - r, cy - r, cx + r, cy + r, outline=ink, width=2)
            for i in range(8):
                a = i * math.pi / 4
                self.create_line(cx + math.cos(a) * (r + 4), cy - math.sin(a) * (r + 4),
                                 cx + math.cos(a) * (r + 8), cy - math.sin(a) * (r + 8), fill=ink, width=2)
        elif self.icon == "moon":
            r = s * 0.22
            self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=ink, outline=ink)
            d = r * 0.95
            bg = c("btn_active") if self.hover else c(self.bgkey)
            self.create_oval(cx - d + r * 0.62, cy - d - r * 0.55, cx + d + r * 0.62, cy + d - r * 0.55,
                             fill=bg, outline=bg)
        elif self.icon == "help":
            self.create_oval(cx - 11, cy - 11, cx + 11, cy + 11, outline=ink, width=2)
            self.create_text(cx, cy, text="?", fill=ink, font=(FONT, 12, "bold"))
        if self.focused:
            self.create_rectangle(0, 0, s - 1, s - 1, outline=c("accent_ink"))


class StatusDot(tk.Canvas):
    def __init__(self, master, ui, size=10, bg="bg"):
        super().__init__(master, width=size, height=size, highlightthickness=0, bd=0)
        self.ui, self.size, self.role, self.bgkey = ui, size, "muted", bg
        ui.style(self, lambda w: w.redraw())

    def set(self, role):
        self.role = role
        self.redraw()

    def redraw(self):
        self.configure(bg=self.ui.c(self.bgkey))
        self.delete("all")
        s = self.size
        self.create_oval(1, 1, s - 1, s - 1, fill=self.ui.c(self.role), outline="")


class StatusMark(tk.Label):
    """Glyph-based status indicator colored from palette. Same API as StatusDot (.set(role))."""

    GLYPH = {"ok": "✓", "danger": "✕", "warn": "!", "accent_ink": "›", "muted": ""}

    def __init__(self, master, ui, bg="bg", font=None):
        super().__init__(master, bd=0, padx=0, font=font or (FONT, 11, "bold"), width=2, anchor="w")
        self.ui, self.role, self.bgkey = ui, "muted", bg
        ui.style(self, lambda w: w.redraw())

    def set(self, role):
        self.role = role
        self.redraw()

    def redraw(self):
        self.configure(bg=self.ui.c(self.bgkey), fg=self.ui.c(self.role),
                       text=self.GLYPH.get(self.role, "›"))


class ConnIcon(tk.Canvas):
    """Plug icon: mated when connected, separated when disconnected / failed / connecting."""

    W, H = 36, 18

    def __init__(self, master, ui, bg="bg"):
        super().__init__(master, width=self.W, height=self.H, highlightthickness=0, bd=0)
        self.ui, self.role, self.bgkey = ui, "muted", bg
        ui.style(self, lambda w: w.redraw())

    def set(self, role):
        if role != self.role:
            self.role = role
            self.redraw()

    def redraw(self):
        self.configure(bg=self.ui.c(self.bgkey))
        self.delete("all")
        col = self.ui.c(self.role)
        m = self.H / 2
        gap = {"ok": 0, "accent_ink": 4}.get(self.role, 8)
        # cable + plug body (left) with two prongs
        self.create_line(0, m, 6, m, fill=col, width=2)
        self.create_rectangle(6, m - 6, 13, m + 6, fill=col, outline="")
        for dy in (-3, 3):
            self.create_line(13, m + dy, 19, m + dy, fill=col, width=2)
        # socket (right): prongs halfway engaged when connected, pulled back otherwise
        x = 16 + gap
        self.create_rectangle(x, m - 6, x + 7, m + 6, fill=col, outline="")
        self.create_line(x + 7, m, self.W, m, fill=col, width=2)


class ScrollFrame(tk.Frame):
    """Vertically scrollable frame (mouse wheel active while cursor hovers over it)."""

    def __init__(self, master, ui: UI):
        super().__init__(master, bd=0)
        self.ui = ui
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0)
        self.bar = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview, width=10)
        self.inner = ui.frame(self.canvas)
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self._win = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.canvas.configure(yscrollcommand=self._yset)
        self.canvas.pack(side="left", fill="both", expand=True)
        ui.style(self, lambda w: (w.configure(bg=ui.c("bg")), w.canvas.configure(bg=ui.c("bg"))))
        self.bind_all("<MouseWheel>", self._wheel, add="+")

    def _yset(self, a, b):
        self.bar.set(a, b)
        if float(a) <= 0.0 and float(b) >= 1.0:
            self.bar.pack_forget()
        elif not self.bar.winfo_ismapped():
            self.bar.pack(side="right", fill="y")

    def _wheel(self, e):
        if not self.winfo_ismapped():
            return
        w = self.winfo_containing(e.x_root, e.y_root)
        while w is not None:
            if w is self:
                if self.bar.winfo_ismapped():
                    self.canvas.yview_scroll(int(-e.delta / 120) * 3, "units")
                return
            w = getattr(w, "master", None)


class BuckDiagram(tk.Canvas):
    """Live asynchronous buck schematic: switch reflects state, animated dashed flow
    scales with inductor current, node values update live."""

    def __init__(self, master, ui: UI, width=420, height=250):
        super().__init__(master, width=width, height=height, highlightthickness=0, bd=0)
        self.ui = ui
        self.d = dict(vin=None, vo=None, ia=None, duty=None, state=0, mode=0, fault="NONE", pout=None)
        self.phase = 0
        self._job = None
        ui.style(self, lambda w: (w.configure(bg=ui.c("bg")), w.redraw()))
        self.bind("<Configure>", lambda _e: self.redraw())

    def update_values(self, **kw):
        self.d.update(kw)
        self.redraw()

    def animate(self, on):
        if on and self._job is None:
            self._tick()
        elif not on and self._job is not None:
            self.after_cancel(self._job)
            self._job = None

    def _tick(self):
        ia = self.d.get("ia") or 0.0
        if self.d.get("state") == 2 and ia > 0.02:
            self.phase = (self.phase - min(6, 1 + ia * 3)) % 24
            self.itemconfigure("flow", dashoffset=int(self.phase))
        self._job = self.after(60, self._tick)

    def redraw(self):
        c, ui = self.ui.c, self.ui
        self.delete("all")
        w = max(self.winfo_width(), 380)
        h = max(self.winfo_height(), 220)
        d = self.d
        st = d.get("state", 0)
        run = st == 2
        fault = st == 3
        top, bot = 70, h - 46
        xs = 46                    # source
        xq = 150                   # switch
        xd = 210                   # sw node / diode
        xl0, xl1 = 232, 318        # inductor
        xc = 352                   # capacitor
        xr = w - 40                # load
        wire = c("line") if not run else c("muted")
        flow = c("accent_ink")
        lw = 2
        # bottom ground rail
        self.create_line(xs, bot, xr, bot, fill=wire, width=lw)
        # Vin source
        self.create_line(xs, bot, xs, top + 40, fill=wire, width=lw)
        self.create_line(xs - 14, top + 40, xs + 14, top + 40, fill=c("text"), width=2)
        self.create_line(xs - 8, top + 48, xs + 8, top + 48, fill=c("text"), width=2)
        self.create_line(xs, top + 48, xs, top, fill=wire, width=lw)
        self.create_line(xs, top, xq - 18, top, fill=wire, width=lw)
        self.create_text(xs - 18, top + 44, anchor="e", text="Vin", fill=c("muted"), font=ui.f_small)
        # MOSFET switch (drawn as switch)
        sw_col = c("danger") if fault else (c("accent_ink") if run else c("muted"))
        self.create_oval(xq - 20, top - 3, xq - 14, top + 3, outline=sw_col, width=2)
        self.create_oval(xq + 14, top - 3, xq + 20, top + 3, outline=sw_col, width=2)
        if run:
            self.create_line(xq - 14, top, xq + 14, top, fill=sw_col, width=3)
        else:
            self.create_line(xq - 14, top, xq + 12, top - 16, fill=sw_col, width=3)
        if fault:
            self.create_line(xq - 6, top - 24, xq + 6, top - 12, fill=sw_col, width=2)
            self.create_line(xq + 6, top - 24, xq - 6, top - 12, fill=sw_col, width=2)
        self.create_text(xq, top - 30, text="Q2  STP65NF06" if not fault else "Q2  OFF (FAULT)",
                         fill=c("muted") if not fault else c("danger"), font=ui.f_small)
        self.create_line(xq + 20, top, xl0, top, fill=wire, width=lw)
        # catch diode from ground to sw node
        self.create_line(xd, top, xd, top + 34, fill=wire, width=lw)
        self.create_polygon(xd - 9, bot - 30, xd + 9, bot - 30, xd, bot - 46, fill="", outline=c("text"), width=2)
        self.create_line(xd - 9, bot - 47, xd + 9, bot - 47, fill=c("text"), width=2)
        self.create_line(xd, bot - 47, xd, top + 34, fill=wire, width=lw)
        self.create_line(xd, bot - 30, xd, bot, fill=wire, width=lw)
        self.create_text(xd + 14, bot - 38, anchor="w", text="D1  MBR2045CT", fill=c("muted"), font=ui.f_small)
        # inductor
        n = 4
        seg = (xl1 - xl0) / n
        for i in range(n):
            self.create_arc(xl0 + i * seg, top - seg / 2, xl0 + (i + 1) * seg, top + seg / 2,
                            start=0, extent=180, style="arc", outline=c("text"), width=2)
        self.create_text((xl0 + xl1) / 2, top - 28, text="L1 47 uH", fill=c("muted"), font=ui.f_small)
        self.create_line(xl1, top, xr, top, fill=wire, width=lw)
        # capacitor
        self.create_line(xc, top, xc, top + 44, fill=wire, width=lw)
        self.create_line(xc - 14, top + 44, xc + 14, top + 44, fill=c("text"), width=2)
        self.create_line(xc - 14, top + 52, xc + 14, top + 52, fill=c("text"), width=2)
        self.create_line(xc, top + 52, xc, bot, fill=wire, width=lw)
        self.create_text(xc + 18, top + 48, anchor="w", text="C1 220 uF", fill=c("muted"), font=ui.f_small)
        # load
        self.create_line(xr, top, xr, top + 30, fill=wire, width=lw)
        zz = [xr, top + 30]
        for i in range(6):
            zz += [xr + (8 if i % 2 == 0 else -8), top + 36 + i * 8]
        zz += [xr, top + 30 + 6 * 8 + 6]
        self.create_line(*zz, fill=c("text"), width=2)
        self.create_line(xr, zz[-1], xr, bot, fill=wire, width=lw)
        self.create_text(xr - 14, top + 54, anchor="e", text="Load", fill=c("muted"), font=ui.f_small)
        # current flow
        ia = d.get("ia") or 0.0
        if run and ia > 0.02:
            wflow = 2 + min(4, ia * 1.5)
            self.create_line(xq + 22, top - 8, xr - 4, top - 8, fill=flow, width=wflow, dash=(8, 16),
                             tags="flow", arrow="last", arrowshape=(8, 10, 4))
            self.itemconfigure("flow", dashoffset=int(self.phase))
        # values
        def tag(x, y, txt, role="text", anchor="center"):
            tid = self.create_text(x, y, text=txt, fill=c(role), font=(FONT, 11, "bold"), anchor=anchor)
            return tid

        def f(v, fmt):
            return "--" if v is None else fmt % v
        tag(xs + 4, bot + 18, f(d.get("vin"), "%.2f V"), anchor="w")
        tag(xq, top + 22, "duty " + f(None if d.get("duty") is None else d["duty"], "%.1f %%"), "muted")
        tag((xl0 + xl1) / 2, top + 22, f(d.get("ia"), "%.3f A"))
        tag(xr - 4, bot + 18, f(d.get("vo"), "%.3f V"), anchor="e")
        mode = "CC" if d.get("mode") == 1 else "CV"
        if run:
            bx = xc + 40
            self.create_rectangle(bx, 16, bx + 44, 36, fill=c("panel2"), outline="")
            self.create_text(bx + 22, 26, text=mode, fill=c("warn") if mode == "CC" else c("ok"),
                             font=(FONT, 10, "bold"))
        if d.get("pout") is not None:
            self.create_text(w - 10, 26, anchor="e", text="%.2f W" % d["pout"], fill=c("text"),
                             font=(FONT, 10, "bold"))
