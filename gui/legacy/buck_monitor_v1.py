import math
import queue
import threading
import time
import tkinter as tk
from collections import deque

try:
    import serial
    from serial.tools import list_ports
    HAVE_SERIAL = True
except Exception:
    HAVE_SERIAL = False

FONT = "Bahnschrift"
MONO = "Consolas"
BAUD = 115200

PALETTES = {
    "dark": {
        "bg": "#0e0f10", "panel": "#17181a", "line": "#2c2e31", "field": "#6b6f75",
        "text": "#ececea", "muted": "#a1a39f", "accent": "#ffc20e",
        "on_accent": "#0e0f10", "accent_ink": "#ffc20e",
        "danger": "#ff7a6b", "ok": "#7fd49b",
        "btn_active": "#222428", "primary_active": "#ffd23f",
        "sky": "#2f7fc1", "ground": "#7a4f2a",
    },
    "light": {
        "bg": "#f4f4f1", "panel": "#e7e7e3", "line": "#cbcbc5", "field": "#7d7f83",
        "text": "#17181a", "muted": "#55575a", "accent": "#ffc20e",
        "on_accent": "#17181a", "accent_ink": "#8f6200",
        "danger": "#c4321f", "ok": "#1d7a3c",
        "btn_active": "#dadad4", "primary_active": "#ffd23f",
        "sky": "#2f7fc1", "ground": "#7a4f2a",
    },
}

STATE_NAMES = ["IDLE", "PRECHARGE", "RUN", "FAULT"]
STATE_KEY = ["muted", "accent_ink", "ok", "danger"]
MODE_NAMES = ["CV", "CC"]
FAULT_NAMES = ["NONE", "OVP_OUT", "OCP_PEAK", "OCP_AVG", "UVLO_IN", "OVP_IN",
               "SENSOR", "SENSE_MISMATCH", "COMM_TIMEOUT", "STALL", "BOOTSTRAP"]
TABS = [("monitor", "Monitor"), ("kontrol", "Kontrol"),
        ("kalibrasi", "Kalibrasi"), ("log", "Log")]


class Gauge(tk.Canvas):
    def __init__(self, master, app, label, maximum, unit, size=100):
        super().__init__(master, width=size, height=size, bg=app.c("bg"),
                         highlightthickness=0, bd=0)
        self.app = app
        self.label = label
        self.maximum = maximum
        self.unit = unit
        self.size = size
        self.value = None

    def set(self, value):
        self.value = value
        self.redraw()

    def redraw(self):
        c = PALETTES[self.app.theme]
        s = self.size
        self.delete("all")
        pad = 13
        box = (pad, pad, s - pad, s - pad)
        self.create_arc(*box, start=210, extent=-240, style="arc",
                        outline=c["line"], width=6)
        if self.value is not None and self.maximum:
            ratio = max(0.0, min(1.0, self.value / self.maximum))
            self.create_arc(*box, start=210, extent=-240 * ratio, style="arc",
                            outline=c["accent_ink"], width=6)
            val = f"{self.value:.2f}"
        else:
            val = "--"
        self.create_text(s / 2, s / 2 - 8, text=val, fill=c["text"],
                         font=(FONT, 15, "bold"))
        self.create_text(s / 2, s / 2 + 12, text=self.unit, fill=c["muted"],
                         font=(FONT, 9))
        self.create_text(s / 2, s - 7, text=self.label, fill=c["muted"],
                         font=(FONT, 9))


class Chart(tk.Canvas):
    def __init__(self, master, app, height=260, series=None, ymin=None, ymax=None):
        super().__init__(master, bg=app.c("bg"), height=height,
                         highlightthickness=2, highlightbackground=app.c("bg"),
                         highlightcolor=app.c("accent_ink"), bd=0)
        self.app = app
        self.series = series or [("vs", "muted", 1, (5, 4)), ("vo", "accent_ink", 2, None)]
        self.fixed_lo = ymin
        self.fixed_hi = ymax
        self.caption = ""
        self.empty_text = "Menunggu data..."
        self.bind("<Configure>", lambda e: self.redraw())

    def redraw(self):
        c = PALETTES[self.app.theme]
        self.delete("all")
        w = max(self.winfo_width(), 2)
        h = max(self.winfo_height(), 2)
        padL, padR, padT, padB = 48, 14, 14, 22
        pw = max(10, w - padL - padR)
        ph = max(10, h - padT - padB)
        hist = list(self.app.hist)
        keys = [s[0] for s in self.series]
        vals = [d[k] for d in hist for k in keys if k in d]
        if self.fixed_lo is not None and self.fixed_hi is not None:
            lo, hi = self.fixed_lo, self.fixed_hi
        elif vals:
            lo = min(0.0, min(vals))
            mx = max(vals)
            span = (mx - lo) or 1.0
            hi = lo + span * 1.12
        else:
            lo, hi = 0.0, 1.0
        for i in range(5):
            y = padT + ph * i / 4.0
            self.create_line(padL, y, padL + pw, y, fill=c["line"])
            self.create_text(padL - 8, y, anchor="e", fill=c["muted"],
                             font=(FONT, 9), text=self._axis(hi - (hi - lo) * i / 4.0))
        if len(hist) > 1:
            dur = (hist[-1]["t"] - hist[0]["t"]) / 1000.0
            self.create_text(padL, h - 8, anchor="w", fill=c["muted"],
                             font=(FONT, 9), text=f"-{dur:.0f} s")
        self.create_text(padL + pw, h - 8, anchor="e", fill=c["muted"],
                         font=(FONT, 9), text="sekarang")

        def poly(key, color, width, dash=None):
            if len(hist) < 2:
                return
            n = len(hist)
            pts = []
            for i, d in enumerate(hist):
                if key not in d:
                    return
                x = padL + pw * i / (n - 1)
                y = padT + ph * ((hi - d[key]) / (hi - lo))
                pts.extend([x, y])
            self.create_line(*pts, fill=color, width=width, dash=dash,
                             capstyle="round")

        for key, color, width, dash in self.series:
            poly(key, c[color], width, dash)

        if not vals:
            self.create_text(padL + pw / 2, padT + ph / 2, fill=c["muted"],
                             font=(FONT, 11), text=self.empty_text)
        if self.caption:
            self.create_text(padL + 6, padT + 2, anchor="nw", fill=c["muted"],
                             font=(FONT, 9, "bold"), text=self.caption)
        if self.app.demo:
            self.create_text(padL + pw, padT + 2, anchor="ne", fill=c["accent_ink"],
                             font=(FONT, 9, "bold"), text="DEMO")

    @staticmethod
    def _axis(v):
        a = abs(v)
        if a >= 100:
            return f"{v:.0f}"
        if a >= 10:
            return f"{v:.1f}"
        return f"{v:.2f}"


class IconCanvas(tk.Canvas):
    def __init__(self, master, app, icon, command=None, size=36):
        super().__init__(master, width=size, height=size, highlightthickness=0,
                         bd=0, takefocus=1 if command else 0,
                         cursor="hand2" if command else "arrow")
        self.app = app
        self.icon = icon
        self.command = command
        self.size = size
        self.focused = False
        if command:
            self.bind("<Button-1>", lambda _e: self.command())
            self.bind("<Return>", lambda _e: self.command())
            self.bind("<space>", lambda _e: self.command())
            self.bind("<FocusIn>", self._focus)
            self.bind("<FocusOut>", self._blur)
        self.redraw()

    def set_icon(self, icon):
        self.icon = icon
        self.redraw()

    def _focus(self, _e):
        self.focused = True
        self.redraw()

    def _blur(self, _e):
        self.focused = False
        self.redraw()

    def redraw(self):
        c = PALETTES[self.app.theme]
        self.configure(bg=c["panel"] if self.icon == "usb" else c["bg"])
        self.delete("all")
        s = self.size
        ink = c["accent_ink"] if self.focused else c["text"]
        if self.icon == "usb":
            self._draw_usb(c, s)
        elif self.icon == "sun":
            self._draw_sun(ink, s)
        elif self.icon == "moon":
            self._draw_moon(c, s)
        if self.focused:
            self.create_rectangle(0, 0, s - 1, s - 1, outline=c["accent_ink"])

    def _draw_usb(self, c, s):
        col = c["text"]
        x = s / 2
        self.create_line(x, s - 7, x, 11, fill=col, width=2)
        self.create_polygon(x - 4, 12, x + 4, 12, x, 6, fill=col)
        self.create_line(x, s * 0.58, x + 9, s * 0.58 - 6, fill=col, width=2)
        self.create_rectangle(x + 7, s * 0.58 - 12, x + 13, s * 0.58 - 6,
                              outline=col, width=1)
        self.create_line(x, s * 0.70, x - 9, s * 0.70 - 6, fill=col, width=2)
        self.create_oval(x - 14, s * 0.70 - 11, x - 8, s * 0.70 - 5,
                         outline=col, width=1)
        self.create_oval(x - 3, s - 10, x + 3, s - 4, outline=col, width=1)

    def _draw_sun(self, ink, s):
        cx = cy = s / 2
        r = s * 0.16
        self.create_oval(cx - r, cy - r, cx + r, cy + r, outline=ink, width=2)
        for i in range(8):
            a = i * math.pi / 4
            self.create_line(cx + math.cos(a) * (r + 4), cy + math.sin(a) * (r + 4),
                             cx + math.cos(a) * (r + 8), cy + math.sin(a) * (r + 8),
                             fill=ink, width=2)

    def _draw_moon(self, c, s):
        r = s * 0.22
        cx = cy = s / 2
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=c["text"],
                         outline=c["text"], width=1)
        d = r * 0.95
        self.create_oval(cx - d + r * 0.62, cy - d - r * 0.55,
                         cx + d + r * 0.62, cy + d - r * 0.55,
                         fill=c["bg"], outline=c["bg"], width=1)


class BuckMonitor(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Buck Monitor")
        self.geometry("1160x860")
        self.minsize(1140, 840)
        self.theme = "dark"
        self.current_tab = "monitor"
        self.reg = []
        self.charts = []
        self.gauges = []
        self.nav_items = {}
        self.cmd_buttons = []
        self.cmd_inputs = []
        self.inp = {}
        self.hist = deque(maxlen=420)
        self.last = None
        self.par = {}
        self.connected = False
        self.connecting = False
        self._port_snapshot = []
        self._ports_dirty = False
        self._draw_job = None
        self._ports_last = None
        self.demo = False
        self.demo_job = None
        self.ser = None
        self.reader = None
        self.demo_ms = 120000
        self.stop_event = threading.Event()
        self.rx_q = queue.Queue()
        self.analysis_key = None
        self.trip = None
        self.port_text = tk.StringVar(value="Pilih port")
        self.status_err = False

        self.f_brand = (FONT, 21, "bold")
        self.f_sub = (FONT, 9, "bold")
        self.f_h1 = (FONT, 21, "bold")
        self.f_lead = (FONT, 10)
        self.f_body = (FONT, 10)
        self.f_label = (FONT, 9)
        self.f_num_big = (FONT, 26, "bold")
        self.f_num = (FONT, 12, "bold")
        self.f_nav = (FONT, 11)
        self.f_mono = (MONO, 9)

        self.configure(bg=self.c("bg"))
        self._build()
        self.apply_theme()
        self.refresh_ports()
        self.set_connected(False)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if HAVE_SERIAL:
            threading.Thread(target=self._watch_ports, daemon=True).start()
        self.after(30, self._poll)

    def c(self, key):
        return PALETTES[self.theme][key]

    def _reg(self, widget, kind, bg=None, extra=None):
        self.reg.append((widget, kind, bg, extra))
        return widget

    def mkframe(self, parent, bg="bg", **kw):
        f = tk.Frame(parent, bg=self.c(bg), **kw)
        return self._reg(f, "frame", bg)

    def mklabel(self, parent, text, fg="text", bg="bg", font=None, **kw):
        lb = tk.Label(parent, text=text, fg=self.c(fg), bg=self.c(bg),
                      font=font or self.f_body, **kw)
        return self._reg(lb, "label", bg, fg)

    def mkbutton(self, parent, text, command, kind="normal", bg="bg", **kw):
        b = tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                      padx=14, pady=7, font=self.f_body, cursor="hand2",
                      highlightthickness=2, highlightbackground=self.c(bg),
                      highlightcolor=self.c("accent_ink"), **kw)
        return self._reg(b, "button", bg, kind)

    def mkfield(self, parent, width=10):
        box = self.mkframe(parent, "field")
        inner = self.mkframe(box, "panel")
        inner.pack(padx=1, pady=1)
        e = tk.Entry(inner, width=width, justify="right", relief="flat", bd=0,
                     font=self.f_body, bg=self.c("panel"), fg=self.c("text"),
                     insertbackground=self.c("text"), insertwidth=1,
                     disabledbackground=self.c("panel"),
                     disabledforeground=self.c("muted"))
        e.pack(padx=9, pady=6)
        self.cmd_inputs.append(e)
        self._reg(e, "entry", None)
        e.bind("<FocusIn>", lambda _e: box.configure(bg=self.c("accent_ink")))
        e.bind("<FocusOut>", lambda _e: box.configure(bg=self.c("field")))
        return box, e

    def hline(self, parent):
        ln = tk.Frame(parent, height=1, bg=self.c("line"))
        return self._reg(ln, "frame", "line")

    def h1(self, parent, text):
        return self.mklabel(parent, text, fg="text", font=self.f_h1)

    def lead(self, parent, text):
        return self.mklabel(parent, text, fg="muted", font=self.f_lead,
                            justify="left", wraplength=760)

    def card(self, parent, pady=(18, 0)):
        outer = self.mkframe(parent, "bg")
        outer.pack(fill="x", pady=pady)
        ln = self.hline(outer)
        ln.pack(fill="x")
        inner = self.mkframe(outer, "bg")
        inner.pack(fill="both", expand=True, pady=(12, 0))
        return inner

    def _build(self):
        header = self.mkframe(self, "bg")
        header.pack(fill="x", side="top")
        self._build_header(header)
        self._build_converters()
        self.hline(self).pack(fill="x")

        body = self.mkframe(self, "bg")
        body.pack(fill="both", expand=True)

        nav = self.mkframe(body, "bg", width=196)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        self._build_nav(nav)
        self.hline_vertical = self.mkframe(body, "line", width=1)
        self.hline_vertical.pack(side="left", fill="y")

        self.main = self.mkframe(body, "bg")
        self.main.pack(side="left", fill="both", expand=True)
        self.main.grid_rowconfigure(0, weight=1)
        self.main.grid_columnconfigure(0, weight=1)

        self.tabs = {}
        self.tabs["monitor"] = self._build_monitor(self.main)
        self.tabs["kontrol"] = self._build_kontrol(self.main)
        self.tabs["kalibrasi"] = self._build_kalibrasi(self.main)
        self.tabs["log"] = self._build_log(self.main)
        for frame in self.tabs.values():
            frame.grid(row=0, column=0, sticky="nsew")
        self.select_tab("monitor")

    def _build_converters(self):
        strip = self.mkframe(self, "bg")
        strip.pack(fill="x", padx=22, pady=(0, 10))
        self.mklabel(strip, "Converter", fg="muted",
                     font=self.f_sub).pack(side="left", padx=(0, 12))
        self.conv_slot = tk.Frame(strip, bd=0, bg=self.c("bg"),
                                  highlightthickness=1,
                                  highlightbackground=self.c("line"))
        self.conv_slot.pack(side="left", fill="x", expand=True)
        self._reg(self.conv_slot, "card", "bg")
        self.conv_chips = self.mkframe(self.conv_slot, "bg")
        self.conv_chips.pack(side="left", padx=8, pady=6)
        chip = tk.Frame(self.conv_chips, bd=0, bg=self.c("panel"),
                        highlightthickness=1,
                        highlightbackground=self.c("accent_ink"))
        chip.pack(side="left")
        self._reg(chip, "chip")
        self.mklabel(chip, "Buck converter", fg="accent_ink", bg="panel",
                     font=self.f_body).pack(padx=12, pady=3)

    def _build_header(self, header):
        brand = self.mkframe(header, "bg")
        brand.pack(side="left", padx=(22, 12), pady=12)
        word = self.mkframe(brand, "bg")
        word.pack(anchor="w")
        self.mklabel(word, "POWER", fg="text", font=self.f_brand).pack(side="left")
        self.mklabel(word, "ELECTRONICS", fg="accent_ink",
                     font=self.f_brand).pack(side="left", padx=(8, 0))


        right = self.mkframe(header, "bg")
        right.pack(side="right", padx=(12, 22), pady=10)

        conn_card = tk.Frame(right, bg=self.c("panel"), highlightthickness=1,
                             highlightbackground=self.c("line"), bd=0)
        conn_card.pack(side="left", padx=(0, 10))
        self._reg(conn_card, "card", "panel")
        conn = self.mkframe(conn_card, "panel")
        conn.pack(padx=10, pady=8)

        self.icon_usb = IconCanvas(conn, self, "usb", size=34)
        self.icon_usb.pack(side="left", padx=(0, 10))

        conn_txt = self.mkframe(conn, "panel")
        conn_txt.pack(side="left", padx=(0, 14))
        self.mklabel(conn_txt, "Koneksi", fg="muted", bg="panel",
                     font=self.f_sub).pack(anchor="w")
        self.status = self.mklabel(conn_txt, "Terputus", fg="muted", bg="panel",
                                   font=self.f_body)
        self.status.pack(anchor="w", pady=(1, 0))

        self.port_btn = tk.Menubutton(conn, textvariable=self.port_text,
                                      relief="flat", bd=0, padx=12, pady=6,
                                      width=9, anchor="w",
                                      font=self.f_body, cursor="hand2",
                                      highlightthickness=2,
                                      highlightbackground=self.c("panel"),
                                      highlightcolor=self.c("accent_ink"))
        self.port_btn.pack(side="left", padx=(0, 6))
        self._reg(self.port_btn, "menubutton", "panel")
        self.port_menu = tk.Menu(self, tearoff=0)

        self.btn_refresh = self.mkbutton(conn, "Muat ulang", self.refresh_ports,
                                         bg="panel")
        self.btn_refresh.pack(side="left", padx=4)
        self.btn_connect = self.mkbutton(conn, "Sambungkan", self.toggle_connect,
                                         kind="connect", bg="panel")
        self.btn_connect.pack(side="left", padx=4)

        demo_card = tk.Frame(right, bg=self.c("panel"), highlightthickness=1,
                             highlightbackground=self.c("line"), bd=0)
        demo_card.pack(side="left", padx=(0, 10))
        self._reg(demo_card, "card", "panel")
        demo = self.mkframe(demo_card, "panel")
        demo.pack(padx=8, pady=8)
        self.btn_demo = self.mkbutton(demo, "Mode demo", self.toggle_demo,
                                      kind="demo", bg="panel")
        self.btn_demo.pack()

        self.btn_theme = IconCanvas(right, self, "sun", command=self.toggle_theme,
                                    size=36)
        self.btn_theme.pack(side="left")
        self._register_connect()

    def _register_connect(self):
        self.connect_button = self.btn_connect
        self.demo_button = self.btn_demo

    def _build_nav(self, nav):
        for key, text in TABS:
            item = self.mkframe(nav, "bg")
            item.pack(fill="x")
            btn = tk.Button(item, text=text, anchor="w", relief="flat", bd=0,
                            padx=20, pady=10, font=self.f_nav, cursor="hand2",
                            command=lambda k=key: self.select_tab(k),
                            highlightthickness=2,
                            highlightbackground=self.c("bg"),
                            highlightcolor=self.c("accent_ink"))
            btn.pack(fill="x")
            line = tk.Frame(item, height=2, bg=self.c("bg"))
            line.pack(fill="x")
            self.nav_items[key] = (item, btn, line)
            self._reg(btn, "nav", "bg", key)
        spacer = self.mkframe(nav, "bg")
        spacer.pack(fill="both", expand=True)
        credit = self.mkframe(nav, "bg")
        credit.pack(fill="x", padx=20, pady=16)
        self.mklabel(credit, "PBL Elektronika Daya", fg="muted",
                     font=(FONT, 8)).pack(anchor="w")
        self.mklabel(credit, "Serial 115200 8N1", fg="muted",
                     font=(FONT, 8)).pack(anchor="w")

    def _tab_root(self, parent):
        outer = self.mkframe(parent, "bg")
        pad = self.mkframe(outer, "bg")
        pad.pack(fill="both", expand=True, padx=24, pady=16)
        return outer, pad

    def _build_monitor(self, parent):
        outer, root = self._tab_root(parent)
        head = self.mkframe(root, "bg")
        head.pack(fill="x")
        self.h1(head, "Monitor").pack(side="left")
        act = self.mkframe(head, "bg")
        act.pack(side="right")
        self._cmdbutton(act, "Stop", lambda: self.send("OFF"))
        self._cmdbutton(act, "Start", lambda: self.send("ON"), kind="primary")
        self.lead(root, "Start mengirim ON, Stop mengirim OFF. Telemetri sekitar 10 Hz, grafik menampilkan 30 detik terakhir.").pack(anchor="w", pady=(4, 0))

        stage = self.card(root)
        chart_card = self.mkframe(stage, "bg")
        chart_card.pack(side="left", fill="both", expand=True)
        self.chart = Chart(chart_card, self, height=142)
        self.chart.pack(fill="both", expand=True)
        self.chart_pwm = Chart(chart_card, self, height=128,
                               series=[("duty", "accent_ink", 2, None)],
                               ymin=0.0, ymax=100.0)
        self.chart_pwm.pack(fill="both", expand=True, pady=(6, 0))
        self.chart_pwm.caption = "PWM, duty %"
        self.chart_pwm.empty_text = "Menunggu data PWM..."
        self.charts.extend([self.chart, self.chart_pwm])

        col = self.mkframe(stage, "bg", width=320, height=260)
        col.pack(side="right", fill="y", padx=(20, 0))
        col.pack_propagate(False)

        self.v_vout = self._kv(col, "Keluaran", big=True)
        self.v_set = self._kv(col, "Setpoint")
        self.v_state = self._kv(col, "Status")
        self.v_mode = self._kv(col, "Mode")
        self.v_fault = self._kv(col, "Fault")
        self.v_uptime = self._kv(col, "Uptime")

        cells = self.card(root)
        cells_row = self.mkframe(cells, "bg")
        cells_row.pack(fill="x")
        specs = [("Vin", "mVin", "V"), ("Arus ACS", "mIacs", "A"),
                 ("V INA219", "mVina", "V"), ("I INA219", "mIina", "A"),
                 ("Daya", "mPout", "W"), ("Duty", "mDuty", "%")]
        self.readout = {}
        for i, (title, key, unit) in enumerate(specs):
            cell = self.mkframe(cells_row, "bg")
            cell.pack(side="left", fill="x", expand=True, padx=(0 if i == 0 else 12, 0))
            self.mklabel(cell, title, fg="muted", font=self.f_label).pack(anchor="w")
            row = self.mkframe(cell, "bg")
            row.pack(anchor="w", pady=(2, 0))
            val = self.mklabel(row, "--", fg="text", font=self.f_num)
            val.pack(side="left")
            self.mklabel(row, unit, fg="muted", font=(FONT, 8)).pack(side="left", padx=(3, 0))
            self.readout[key] = val

        gauges_card = self.card(root, pady=(16, 0))
        gwrap = self.mkframe(gauges_card, "bg")
        gwrap.pack(fill="x")
        g1 = Gauge(gwrap, self, "Tegangan keluaran", 13.0, "V", size=100)
        g1.pack(side="left", padx=(0, 24))
        g2 = Gauge(gwrap, self, "Arus ACS", 6.0, "A", size=100)
        g2.pack(side="left")
        info = self.mkframe(gwrap, "bg")
        info.pack(side="left", fill="both", expand=True, padx=(24, 0))
        self.mklabel(info, "Busur bertambah panjang saat nilai mendekati batas skala.", fg="muted",
                     font=self.f_label).pack(anchor="w")
        self.mklabel(info, "Skala tegangan 0 sampai 13 V, arus 0 sampai 6 A.", fg="muted",
                     font=self.f_label).pack(anchor="w", pady=(4, 0))
        self.gauges.extend([g1, g2])

        ana = self.card(root)
        anahead = self.mkframe(ana, "bg")
        anahead.pack(fill="x")
        self.mklabel(anahead, "Pemeriksaan otomatis", fg="text",
                     font=(FONT, 11, "bold")).pack(side="left")
        self.analysis_text = tk.Text(ana, height=2, relief="flat", bd=0,
                                     font=self.f_body, wrap="word",
                                     highlightthickness=0)
        self.analysis_text.pack(fill="x", pady=(8, 0))
        self.analysis_text.configure(state="disabled")
        self._reg(self.analysis_text, "text", None)
        return outer

    def _kv(self, parent, title, big=False):
        row = self.mkframe(parent, "bg")
        row.pack(fill="x")
        lab = self.mklabel(row, title, fg="muted", font=self.f_label)
        lab.pack(side="left")
        val = self.mklabel(row, "--", fg="text",
                           font=self.f_num_big if big else self.f_num)
        val.pack(side="right")
        ln = self.hline(parent)
        ln.pack(fill="x", pady=(2, 4))
        return val

    def _build_kontrol(self, parent):
        outer, root = self._tab_root(parent)
        self.h1(root, "Kontrol").pack(anchor="w")
        self.lead(root, "Perintah dikirim apa adanya ke firmware. Penolakan muncul di log, misalnya ERR SENSOR atau ERR UVLO.").pack(anchor="w", pady=(4, 0))

        act = self.card(root)
        row = self.mkframe(act, "bg")
        row.pack(fill="x")
        self._cmdbutton(row, "ON", lambda: self.send("ON"), kind="primary")
        self._cmdbutton(row, "OFF", lambda: self.send("OFF"))
        self._cmdbutton(row, "CLR fault", lambda: self.send("CLR"))
        self.mklabel(row, "Output hanya menyala bila sensor dan Vin valid.", fg="muted",
                     font=self.f_label).pack(side="left", padx=12)

        form = self.card(root)
        self.mklabel(form, "Setpoint dan limit", fg="text",
                     font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, 8))
        grid = self.mkframe(form, "bg")
        grid.pack(fill="x")
        self._field(grid, 0, "VSET", "vset", "V", "VSET", "0 sampai 12 V")
        self._field(grid, 1, "ILIM", "ilim", "A", "ILIM", "0.1 sampai 6 A")
        self._field(grid, 2, "SLEW", "slew", "V/s", "SLEW", "0.1 sampai 100 V/s")
        self._field(grid, 3, "FREQ", "freq", "kHz", "FREQ", "10 sampai 100 kHz, hanya saat OFF")

        loop = self.card(root)
        self.mklabel(loop, "Gain PI", fg="text",
                     font=(FONT, 11, "bold")).pack(anchor="w")
        self.mklabel(loop, "Loop kontrol 4 kHz (firmware 1.2 ke atas). Kp tanpa satuan, Ki dalam 1/s. Gain hilang saat board reset, kirim ulang setelah nyala.",
                     fg="muted", font=self.f_body).pack(anchor="w", pady=(2, 10))
        self.loop_inp = {}
        self._loop_row(loop, "Tegangan", "VLOOP",
                       [("kpv", "Kp", 0.0, 1.0), ("kiv", "Ki (1/s)", 0.0, 2000.0)])
        self._loop_row(loop, "Arus", "ILOOP",
                       [("kpi", "Kp", 0.0, 1.0), ("kii", "Ki (1/s)", 0.0, 5000.0)])
        self.msg_loop = self.mklabel(loop, "", fg="muted", font=self.f_body)
        self.msg_loop.pack(anchor="w", pady=(8, 0))

        com = self.card(root)
        self.mklabel(com, "Perintah lain", fg="text",
                     font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, 8))
        crow = self.mkframe(com, "bg")
        crow.pack(fill="x")
        for label, cmd in [("GET parameter", "GET"), ("ID firmware", "ID"),
                           ("PING", "PING"), ("RESET board", "RESET")]:
            self._cmdbutton(crow, label, lambda c=cmd: self.send(c))
        self.msg_kontrol = self.mklabel(com, "", fg="muted", font=self.f_body)
        self.msg_kontrol.pack(anchor="w", pady=(8, 0))

        rep = self.card(root)
        self.mklabel(rep, "Balasan terakhir", fg="text",
                     font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, 8))
        self.reply_text = self.mklabel(rep, "Belum ada balasan.", fg="muted",
                                       font=self.f_mono, wraplength=820,
                                       justify="left")
        self.reply_text.pack(anchor="w")
        self.mklabel(rep, "Balasan OK atau ERR dari firmware tampil di sini.", fg="muted",
                     font=(FONT, 8)).pack(anchor="w", pady=(6, 0))
        return outer

    def _field(self, grid, col, label, key, unit, cmd, hint):
        cell = self.mkframe(grid, "bg")
        cell.grid(row=0, column=col, sticky="w", padx=(0 if col == 0 else 22, 0))
        self.mklabel(cell, f"{label} ({unit})", fg="muted", font=self.f_label).pack(anchor="w")
        row = self.mkframe(cell, "bg")
        row.pack(anchor="w", pady=(3, 0))
        box, e = self.mkfield(row, width=8)
        box.pack(side="left")
        self.inp[key] = e
        btn = self._cmdbutton(row, "Terapkan", lambda: self.apply_setting(key, cmd))
        btn.pack_configure(padx=(8, 0))
        self.mklabel(cell, hint, fg="muted", font=(FONT, 8)).pack(anchor="w", pady=(3, 0))

    def _loop_row(self, parent, title, cmd, fields):
        row = self.mkframe(parent, "bg")
        row.pack(fill="x", pady=(0, 10))
        self.mklabel(row, title, fg="text", font=self.f_body).pack(side="left",
                                                                   padx=(0, 14))
        for key, label, lo, hi in fields:
            box, e = self.mkfield(row, width=9)
            box.pack(side="left", padx=(0, 6))
            self.loop_inp[key] = e
            self.mklabel(row, label, fg="muted",
                         font=self.f_label).pack(side="left", padx=(0, 16))
        self._cmdbutton(row, "Terapkan", lambda c=cmd: self.apply_loop(c))
        self.mklabel(row, cmd, fg="muted",
                     font=self.f_mono).pack(side="left", padx=(10, 0))

    def apply_loop(self, cmd):
        keys = ("kpv", "kiv") if cmd == "VLOOP" else ("kpi", "kii")
        limits = {"kpv": (0.0, 1.0), "kiv": (0.0, 2000.0),
                  "kpi": (0.0, 1.0), "kii": (0.0, 5000.0)}
        vals = []
        for key in keys:
            raw = self.loop_inp[key].get().strip()
            try:
                val = float(raw)
            except ValueError:
                self.msg_loop.configure(text="Nilai " + key.upper() + " bukan angka.",
                                        fg=self.c("danger"))
                return
            lo, hi = limits[key]
            if val < lo or val > hi:
                self.msg_loop.configure(
                    text="%s di luar %g sampai %g." % (key.upper(), lo, hi),
                    fg=self.c("danger"))
                return
            vals.append(val)
        line = "%s %g %g" % (cmd, vals[0], vals[1])
        if self.send(line):
            self.msg_loop.configure(text="Terkirim: " + line, fg=self.c("muted"))
        else:
            self.msg_loop.configure(text="Belum terhubung. Sambungkan dulu.",
                                    fg=self.c("danger"))

    def _build_kalibrasi(self, parent):
        outer, root = self._tab_root(parent)
        self.h1(root, "Kalibrasi").pack(anchor="w")
        self.lead(root, "ZERO harus dijalankan saat output OFF dan tidak ada arus. CAL memakai INA219 bila argumen kosong. Urutan tegangan keluar: CAL VOZ dulu (tegangan rendah), baru CAL VO (di atas 1 V).").pack(anchor="w", pady=(4, 0))

        zero = self.card(root)
        self.mklabel(zero, "Offset arus ACS712", fg="text",
                     font=(FONT, 11, "bold")).pack(anchor="w")
        self.mklabel(zero, "Pastikan beban tidak menarik arus sebelum menekan ZERO.", fg="muted",
                     font=self.f_body).pack(anchor="w", pady=(2, 8))
        self._cmdbutton(zero, "ZERO", lambda: self.send("ZERO"))

        cal = self.card(root)
        self.mklabel(cal, "Kalibrasi gain dan offset", fg="text",
                     font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, 8))
        cgrid = self.mkframe(cal, "bg")
        cgrid.pack(fill="x")
        self.cal_fields = {}
        for col, (title, key, unit, cmd, hint) in enumerate([
            ("CAL VOZ", "calvoz", "V", "CAL VOZ", "Offset, di bawah 2 V"),
            ("CAL VO", "calvo", "V", "CAL VO", "Kosongkan untuk acuan INA219"),
            ("CAL VI", "calvi", "V", "CAL VI", "Isi tegangan input terukur"),
            ("CAL IA", "calia", "A", "CAL IA", "Kosongkan untuk acuan INA219"),
        ]):
            cell = self.mkframe(cgrid, "bg")
            cell.grid(row=0, column=col, sticky="w", padx=(0 if col == 0 else 22, 0))
            self.mklabel(cell, f"{title} ({unit})", fg="muted",
                         font=self.f_label).pack(anchor="w")
            row = self.mkframe(cell, "bg")
            row.pack(anchor="w", pady=(3, 0))
            box, e = self.mkfield(row, width=8)
            box.pack(side="left")
            self.cal_fields[key] = e
            btn = self._cmdbutton(row, "Kirim", lambda c=cmd, k=key: self.apply_cal(c, k))
            btn.pack_configure(padx=(8, 0))
            self.mklabel(cell, hint, fg="muted", font=(FONT, 8)).pack(anchor="w", pady=(3, 0))
        self.msg_kal = self.mklabel(cal, "", fg="muted", font=self.f_body)
        self.msg_kal.pack(anchor="w", pady=(8, 0))

        live = self.card(root)
        self.mklabel(live, "Nilai aktif", fg="text",
                     font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, 8))
        self.par_view = {}
        prow = self.mkframe(live, "bg")
        prow.pack(fill="x")
        for i, (key, title, fmt) in enumerate([
                ("acszero", "Offset ACS (ADC)", "%.0f"),
                ("vooff", "Offset Vo (ADC)", "%.1f"),
                ("gvo", "Gain tegangan keluar", "%.4f"),
                ("gvi", "Gain tegangan masuk", "%.4f"),
                ("gia", "Gain arus", "%.4f")]):
            cell = self.mkframe(prow, "bg")
            cell.pack(side="left", fill="x", expand=True, padx=(0 if i == 0 else 18, 0))
            self.mklabel(cell, title, fg="muted", font=self.f_label).pack(anchor="w")
            val = self.mklabel(cell, "--", fg="text", font=self.f_num)
            val.pack(anchor="w", pady=(2, 0))
            self.par_view[key] = (val, fmt)
        self.mklabel(live, "Tekan GET parameter di tab Kontrol untuk memuat nilai dari firmware.",
                     fg="muted", font=(FONT, 8)).pack(anchor="w", pady=(8, 0))
        return outer

    def _build_log(self, parent):
        outer, root = self._tab_root(parent)
        self.h1(root, "Log").pack(anchor="w")
        self.lead(root, "Peristiwa, balasan perintah, dan kesalahan dari firmware.").pack(anchor="w", pady=(4, 0))
        box = self.card(root)
        box.master.pack_configure(fill="both", expand=True)
        top = self.mkframe(box, "bg")
        top.pack(fill="x")
        self._cmdbutton(top, "Bersihkan", self.clear_log)
        self.log_text = tk.Text(box, height=12, relief="flat", bd=0,
                                font=self.f_mono, wrap="word",
                                highlightthickness=1,
                                highlightbackground=self.c("line"),
                                highlightcolor=self.c("accent_ink"))
        self.log_text.pack(fill="both", expand=True, pady=(8, 0))
        self.log_text.configure(state="disabled")
        self._reg(self.log_text, "text", None)
        return outer

    def _cmdbutton(self, parent, text, command, kind="normal"):
        b = self.mkbutton(parent, text, command, kind=kind)
        b.pack(side="left", padx=(0, 6))
        self.cmd_buttons.append(b)
        return b

    def select_tab(self, key):
        self.current_tab = key
        for k, frame in self.tabs.items():
            if k == key:
                frame.tkraise()
        self._style_nav()

    def _style_nav(self):
        for key, (item, btn, line) in self.nav_items.items():
            active = key == self.current_tab
            btn.configure(bg=self.c("bg"),
                          fg=self.c("text") if active else self.c("muted"),
                          activebackground=self.c("btn_active"),
                          activeforeground=self.c("text") if active else self.c("muted"),
                          font=(FONT, 11, "bold") if active else self.f_nav)
            item.configure(bg=self.c("bg"))
            line.configure(bg=self.c("accent_ink") if active else self.c("bg"))

    def apply_theme(self):
        self.configure(bg=self.c("bg"))
        for widget, kind, bg, extra in self.reg:
            if kind == "frame":
                widget.configure(bg=self.c(bg))
            elif kind == "label":
                widget.configure(bg=self.c(bg), fg=self.c(extra))
            elif kind == "entry":
                widget.configure(bg=self.c("panel"), fg=self.c("text"),
                                 insertbackground=self.c("text"),
                                 highlightbackground=self.c("line"),
                                 highlightcolor=self.c("accent_ink"),
                                 disabledbackground=self.c("panel"),
                                 disabledforeground=self.c("muted"))
            elif kind == "button":
                self._style_button(widget, extra)
            elif kind == "menubutton":
                widget.configure(bg=self.c("panel"), fg=self.c("text"),
                                 activebackground=self.c("btn_active"),
                                 activeforeground=self.c("text"),
                                 highlightbackground=self.c("bg"),
                                 highlightcolor=self.c("accent_ink"))
            elif kind == "text":
                widget.configure(bg=self.c("bg"), fg=self.c("text"),
                                 insertbackground=self.c("text"),
                                 selectbackground=self.c("line"),
                                 highlightbackground=self.c("line"),
                                 highlightcolor=self.c("accent_ink"))
            elif kind == "canvas":
                widget.configure(bg=self.c("bg"))
            elif kind == "card":
                widget.configure(bg=self.c(bg),
                                 highlightbackground=self.c("line"),
                                 highlightcolor=self.c("line"))
            elif kind == "chip":
                widget.configure(bg=self.c("panel"),
                                 highlightbackground=self.c("accent_ink"),
                                 highlightcolor=self.c("accent_ink"))
            elif kind == "nav":
                widget.configure(bg=self.c("bg"), activebackground=self.c("btn_active"),
                                 highlightbackground=self.c("bg"),
                                 highlightcolor=self.c("accent_ink"))
        self._style_nav()
        self._style_connect()
        self._style_demo()
        self._style_text_tags()
        self.status.configure(bg=self.c("panel"),
                              fg=self.c("danger") if self.status_err else self.c("muted"))
        self.port_menu.configure(bg=self.c("panel"), fg=self.c("text"),
                                 activebackground=self.c("accent"),
                                 activeforeground=self.c("on_accent"),
                                 bd=0)
        self.btn_theme.set_icon("moon" if self.theme == "light" else "sun")
        self.icon_usb.redraw()
        for ch in self.charts:
            ch.configure(bg=self.c("bg"), highlightbackground=self.c("bg"),
                         highlightcolor=self.c("accent_ink"))
            ch.redraw()
        for gg in self.gauges:
            gg.configure(bg=self.c("bg"))
            gg.redraw()
        self._restyle_dynamic()

    def _restyle_dynamic(self):
        if self.last:
            st = self.last["state"] if 0 <= self.last["state"] < len(STATE_NAMES) else 0
            self.v_state.configure(fg=self.c(STATE_KEY[st]))
            self.v_fault.configure(
                fg=self.c("text") if self.last["fault"] == 0 else self.c("danger"))
        txt = self.reply_text.cget("text")
        if txt.startswith("ERR"):
            self.reply_text.configure(fg=self.c("danger"))
        elif txt.startswith("OK") or txt == "PONG":
            self.reply_text.configure(fg=self.c("ok"))
        else:
            self.reply_text.configure(fg=self.c("muted"))

    def _style_button(self, b, kind):
        if kind == "nav":
            return
        if kind == "primary":
            b.configure(bg=self.c("accent"), fg=self.c("on_accent"),
                        activebackground=self.c("primary_active"),
                        activeforeground=self.c("on_accent"),
                        disabledforeground=self.c("muted"),
                        highlightbackground=self.c("bg"),
                        highlightcolor=self.c("on_accent"))
        else:
            b.configure(bg=self.c("panel"), fg=self.c("text"),
                        activebackground=self.c("btn_active"),
                        activeforeground=self.c("text"),
                        disabledforeground=self.c("muted"),
                        highlightbackground=self.c("bg"),
                        highlightcolor=self.c("accent_ink"))

    def _style_connect(self):
        b = self.connect_button
        if self.connected:
            b.configure(text="Putuskan", bg=self.c("panel"), fg=self.c("text"),
                        activebackground=self.c("btn_active"),
                        activeforeground=self.c("text"),
                        highlightcolor=self.c("accent_ink"))
        else:
            b.configure(text="Sambungkan", bg=self.c("accent"), fg=self.c("on_accent"),
                        activebackground=self.c("primary_active"),
                        activeforeground=self.c("on_accent"),
                        highlightcolor=self.c("on_accent"))

    def _style_demo(self):
        b = self.demo_button
        if self.demo:
            b.configure(text="Stop demo", bg=self.c("panel"), fg=self.c("accent_ink"),
                        activebackground=self.c("btn_active"),
                        activeforeground=self.c("accent_ink"))
        else:
            b.configure(text="Mode demo", bg=self.c("panel"), fg=self.c("text"),
                        activebackground=self.c("btn_active"),
                        activeforeground=self.c("text"))

    def _style_text_tags(self):
        for t in (self.log_text, self.analysis_text):
            t.configure(bg=self.c("bg"), fg=self.c("text"),
                        insertbackground=self.c("text"),
                        selectbackground=self.c("line"))
            t.tag_configure("muted", foreground=self.c("muted"))
            t.tag_configure("ok", foreground=self.c("ok"))
            t.tag_configure("err", foreground=self.c("danger"))
            t.tag_configure("evt", foreground=self.c("accent_ink"))

    def toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        self.apply_theme()

    @staticmethod
    def is_target_port(p):
        desc = (p.description or "")
        return p.vid == 0x0483 or "STMicro" in desc or "STM32" in desc

    def refresh_ports(self):
        ports = []
        if HAVE_SERIAL:
            try:
                ports = list(list_ports.comports())
            except Exception:
                ports = []
        self._apply_ports(ports)

    def _apply_ports(self, ports):
        ports = sorted(ports, key=lambda p: (not self.is_target_port(p), p.device))
        devices = [p.device for p in ports]
        self._ports_last = devices
        self.port_menu = tk.Menu(self, tearoff=0, bg=self.c("panel"),
                                 fg=self.c("text"),
                                 activebackground=self.c("accent"),
                                 activeforeground=self.c("on_accent"), bd=0)
        if ports:
            for p in ports:
                label = p.device
                if p.description and p.description != "n/a":
                    label = p.device + "  -  " + p.description
                if self.is_target_port(p):
                    label += "  [STM]"
                self.port_menu.add_command(label=label,
                                           command=lambda d=p.device: self.port_text.set(d))
            if self.port_text.get() not in devices:
                self.port_text.set(ports[0].device)
        else:
            self.port_menu.add_command(label="(tidak ada port)", state="disabled")
            self.port_text.set("Pilih port")
        self.port_btn.configure(menu=self.port_menu)

    def _watch_ports(self):
        while True:
            try:
                ports = list(list_ports.comports()) if HAVE_SERIAL else []
            except Exception:
                ports = []
            self._port_snapshot = ports
            self._ports_dirty = True
            time.sleep(2.0)

    def set_status(self, text, err=False):
        self.status_err = bool(err)
        self.status.configure(text=text,
                              fg=self.c("danger") if err else self.c("muted"))

    def set_connected(self, on):
        self.connected = on
        state = "normal" if on else "disabled"
        for b in self.cmd_buttons:
            b.configure(state=state)
        for e in self.cmd_inputs:
            e.configure(state=state)
        self._style_connect()

    def toggle_connect(self):
        if self.connected:
            self.disconnect_serial()
        else:
            self.connect_serial()

    def connect_serial(self):
        if not HAVE_SERIAL:
            self.set_status("pyserial tidak terpasang. Jalankan: pip install pyserial", True)
            return
        if self.connecting:
            return
        if self.demo:
            self.stop_demo()
        port = self.port_text.get()
        if not port or port in ("Pilih port", "(tidak ada port)"):
            port = self._auto_port() or ""
            if port:
                self.port_text.set(port)
        if not port:
            self.set_status("Pilih port COM dulu.", True)
            return
        self.connecting = True
        self.btn_connect.configure(state="disabled")
        self.set_status("Menyambungkan " + port + "...")
        threading.Thread(target=self._open_port, args=(port,), daemon=True).start()

    def _auto_port(self):
        ports = self._port_snapshot
        if not ports and HAVE_SERIAL:
            try:
                ports = list(list_ports.comports())
            except Exception:
                ports = []
        for p in ports:
            if self.is_target_port(p):
                return p.device
        return None

    def _open_port(self, port):
        try:
            ser = serial.Serial(port, BAUD, timeout=0.1, write_timeout=0.5)
        except Exception as e:
            self.rx_q.put(("open_err", (port, str(e))))
            return
        self.rx_q.put(("open_ok", (port, ser)))

    def _on_port_opened(self, port, ser):
        self.connecting = False
        self.btn_connect.configure(state="normal")
        self.ser = ser
        self.stop_event.clear()
        self.reader = threading.Thread(target=self._reader, args=(ser,), daemon=True)
        self.reader.start()
        self.set_connected(True)
        self.set_status("Terhubung: " + port)
        self.send("ID")
        self.send("GET")

    def _on_port_error(self, port, msg):
        self.connecting = False
        self.btn_connect.configure(state="normal")
        self.ser = None
        self.set_status("Gagal membuka " + port + ": " + msg + ". Tutup Serial Monitor lain.", True)

    def disconnect_serial(self):
        self.stop_event.set()
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass
        self.ser = None
        self.connecting = False
        self.btn_connect.configure(state="normal")
        self.set_connected(False)
        self.set_status("Terputus.")

    def _reader(self, ser):
        buf = b""
        while not self.stop_event.is_set():
            try:
                data = ser.read(256)
            except Exception as e:
                self.rx_q.put(("err", str(e)))
                break
            if data:
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    self.rx_q.put(("line", line.decode("utf-8", "replace").strip()))

    def _poll(self):
        try:
            for _ in range(200):
                kind, val = self.rx_q.get_nowait()
                if kind == "line":
                    self.handle_line(val)
                elif kind == "open_ok":
                    self._on_port_opened(*val)
                elif kind == "open_err":
                    self._on_port_error(*val)
                else:
                    self.set_status("Koneksi terputus: " + val, True)
                    self.disconnect_serial()
        except queue.Empty:
            pass
        if self._ports_dirty and not (self.connected or self.connecting or self.demo):
            self._ports_dirty = False
            snapshot = self._port_snapshot
            if [p.device for p in snapshot] != self._ports_last:
                self._apply_ports(snapshot)
        self.after(30, self._poll)

    def send(self, cmd):
        if not self.connected or not self.ser:
            self.set_status("Belum terhubung.", True)
            return False
        try:
            self.ser.write((cmd + "\n").encode("ascii"))
            self.log("> " + cmd, "muted")
            return True
        except Exception as e:
            self.set_status("Gagal mengirim: " + str(e), True)
            return False

    def toggle_demo(self):
        if self.demo:
            self.stop_demo()
        else:
            self.start_demo()

    def start_demo(self):
        if self.connected:
            self.disconnect_serial()
        self.demo = True
        self.demo_phase = 0
        self.demo_ms = 120000
        self.hist.clear()
        self.last = None
        self.par = {}
        self.set_connected(False)
        self.set_status("DEMO, data sintetis. Bukan pengukuran plant.")
        self._style_demo()
        self.handle_line("PAR,vset=5.00,ilim=1.00,slew=8.00,freq=40000,kpv=0.1000,kiv=120.00,kpi=0.0500,kii=200.00,ovp=12.80,uvlo=10.00,rate=100,wdt=0,gvo=1.0000,vooff=0.0,gvi=1.0000,gia=1.0000,acszero=2068.2,acsdiv=0.667,ina=1")
        self._demo_tick()

    def stop_demo(self):
        self.demo = False
        if self.demo_job:
            self.after_cancel(self.demo_job)
            self.demo_job = None
        self._style_demo()
        self.set_status("Terputus.")
        self.reset_view()

    def _demo_tick(self):
        if not self.demo:
            return
        i = self.demo_phase
        self.demo_phase += 1
        self.demo_ms += 100
        t = self.demo_ms
        vin = 12.02 + 0.03 * math.sin(i / 9.0)
        vo = 4.98 + 0.04 * math.sin(i / 6.0)
        ia = 0.62 + 0.05 * math.sin(i / 5.0)
        duty = 41.2 + 0.4 * math.sin(i / 6.0)
        line = ("DAT,%d,2,0,0,5.00,1.00,%.2f,%.3f,%.3f,4.99,0.610,3.04,%.1f"
                % (t, vin, vo, ia, duty))
        self.handle_line(line)
        self.demo_job = self.after(100, self._demo_tick)

    def _note_reply(self, line):
        if line.startswith("ERR "):
            self.reply_text.configure(text=line, fg=self.c("danger"))
        elif line.startswith("OK") or line == "PONG":
            self.reply_text.configure(text=line, fg=self.c("ok"))
        else:
            self.reply_text.configure(text=line, fg=self.c("muted"))

    def handle_line(self, line):
        if not line:
            return
        if not line.startswith(("DAT,", "PAR,", "EVT,", "INF,")):
            self._note_reply(line)
        if line.startswith("DAT,"):
            self.on_dat(line)
        elif line.startswith("PAR,"):
            self.on_par(line)
        elif line.startswith("EVT,"):
            if line.startswith("EVT,TRIP,"):
                self.on_trip(line)
            self.log(line[4:], "evt")
        elif line.startswith("INF,"):
            self.log(line, "muted")
        elif line.startswith("ERR "):
            self.log(line, "err")
            self.set_status(line, True)
        elif line.startswith("OK"):
            self.log(line, "ok")
        elif line == "PONG":
            self.log("PONG", "ok")
        else:
            self.log(line, "muted")

    def _schedule_draw(self):
        if self._draw_job is None:
            self._draw_job = self.after(150, self._draw_now)

    def _draw_now(self):
        self._draw_job = None
        d = self.last
        if not d:
            return
        self.gauges[0].set(d["vout"])
        self.gauges[1].set(d["ia"])
        freq = self.par.get("freq")
        self.chart_pwm.caption = ("PWM %s Hz, duty %%"
                                  % (f"{freq:,.0f}" if isinstance(freq, float) else "-"))
        self.chart.redraw()
        self.chart_pwm.redraw()
        self._refresh_analysis()

    def on_dat(self, line):
        f = line.split(",")
        if len(f) < 14:
            return
        try:
            d = {
                "t": int(float(f[1])), "state": int(float(f[2])),
                "mode": int(float(f[3])), "fault": int(float(f[4])),
                "vset": float(f[5]), "ilim": float(f[6]),
                "vin": float(f[7]), "vout": float(f[8]),
                "ia": float(f[9]), "vina": float(f[10]),
                "iina": float(f[11]), "pout": float(f[12]),
                "duty": float(f[13]),
            }
        except ValueError:
            return
        self.last = d
        self.v_vout.configure(text=f"{d['vout']:.3f} V")
        self.v_set.configure(text=f"{d['vset']:.2f} V")
        st = d["state"] if 0 <= d["state"] < len(STATE_NAMES) else 0
        self.v_state.configure(text=STATE_NAMES[st], fg=self.c(STATE_KEY[st]))
        mode = MODE_NAMES[d["mode"]] if 0 <= d["mode"] < len(MODE_NAMES) else "--"
        self.v_mode.configure(text=mode)
        if d["fault"] == 0:
            self.v_fault.configure(text="NONE", fg=self.c("text"))
        else:
            name = FAULT_NAMES[d["fault"]] if 0 <= d["fault"] < len(FAULT_NAMES) else str(d["fault"])
            self.v_fault.configure(text=name, fg=self.c("danger"))
        sec = d["t"] // 1000
        self.v_uptime.configure(text=f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}:{sec % 60:02d}")
        self.readout["mVin"].configure(text=f"{d['vin']:.2f}")
        self.readout["mIacs"].configure(text=f"{d['ia']:.3f}")
        self.readout["mVina"].configure(text=f"{d['vina']:.3f}")
        self.readout["mIina"].configure(text=f"{d['iina']:.3f}")
        self.readout["mPout"].configure(text=f"{d['pout']:.2f}")
        self.readout["mDuty"].configure(text=f"{d['duty']:.1f}")
        self.hist.append({"t": d["t"], "vo": d["vout"], "vs": d["vset"],
                          "ia": d["ia"], "iv": d["iina"], "duty": d["duty"]})
        self._schedule_draw()

    def on_par(self, line):
        for kv in line.split(",")[1:]:
            if "=" not in kv:
                continue
            k, raw = kv.split("=", 1)
            try:
                self.par[k] = float(raw)
            except ValueError:
                self.par[k] = raw
        for key, (lab, fmt) in self.par_view.items():
            if key in self.par and isinstance(self.par[key], float):
                lab.configure(text=fmt % self.par[key])
        focused = self.focus_get()
        for key, e in list(self.inp.items()) + list(self.loop_inp.items()):
            if isinstance(self.par.get(key), float) and e is not focused:
                state = e.cget("state")
                e.configure(state="normal")
                e.delete(0, "end")
                v = self.par[key] / 1000.0 if key == "freq" else self.par[key]
                e.insert(0, "%g" % v)
                e.configure(state=state)
        self.log("parameter diperbarui", "ok")
        self._refresh_analysis(force=True)

    def on_trip(self, line):
        self.trip = dict(kv.split("=", 1) for kv in line.split(",")[2:] if "=" in kv)
        self._refresh_analysis(force=True)

    def _refresh_analysis(self, force=False):
        if not self.last:
            items = [("muted", "Menunggu telemetri dari perangkat.")]
        else:
            d = self.last
            items = []
            if self.par.get("ina") == 0:
                items.append(("evt", "INA219 tidak terdeteksi (ina=0). Nilai V dan I dari INA diabaikan."))
            if d["state"] == 0 and d["ia"] < -0.2:
                items.append(("evt", f"Arus ACS negatif ({d['ia']:.2f} A) saat IDLE. Cek GND sensor lalu jalankan ZERO."))
            uvlo = self.par.get("uvlo")
            if isinstance(uvlo, float) and 0.3 < d["vin"] < uvlo:
                items.append(("evt", f"Vin {d['vin']:.2f} V di bawah UVLO {uvlo:.1f} V. Perintah ON akan ditolak."))
            if d["fault"] != 0:
                name = FAULT_NAMES[d["fault"]] if 0 <= d["fault"] < len(FAULT_NAMES) else d["fault"]
                items.append(("err", f"Fault aktif: {name} ({d['fault']})."))
                tr = self.trip
                if d["fault"] == 2 and tr:
                    items.append(("evt", "Trip terakhir: sampel puncak {} A, rata-rata 16 sampel {} A, "
                                         "batas {} A, Vo {} V, duty {}%, saat {}.".format(
                                             tr.get("ipk", "?"), tr.get("iavg", "?"), tr.get("itrip", "?"),
                                             tr.get("vo", "?"), tr.get("duty", "?"), tr.get("st", "?"))))
            if d["state"] == 2 and abs(d["vout"] - d["vset"]) > max(0.3, d["vset"] * 0.1):
                items.append(("evt", f"Output menyimpang dari setpoint: {d['vout'] - d['vset']:.2f} V."))
            if d["duty"] >= 89.5:
                items.append(("evt", f"Duty {d['duty']:.1f}% mendekati batas 90%."))
            if not items:
                items.append(("ok", "Tidak ada anomali pada data terakhir."))
        key = tuple(items)
        if not force and key == self.analysis_key:
            return
        self.analysis_key = key
        t = self.analysis_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        for tag, text in items:
            t.insert("end", text + "\n", tag)
        t.configure(state="disabled")


    def apply_setting(self, key, cmd):
        e = self.inp.get(key)
        if not e:
            return
        raw = e.get().strip()
        try:
            val = float(raw)
            ok = True
        except ValueError:
            ok = False
            val = None
        limits = {"vset": (0.0, 12.0), "ilim": (0.1, 6.0), "slew": (0.1, 100.0),
                  "freq": (10.0, 100.0)}
        if ok and key in limits:
            lo, hi = limits[key]
            if val < lo or val > hi:
                ok = False
        if not ok:
            self.msg_kontrol.configure(text="Nilai tidak valid untuk " + cmd + ".", fg=self.c("danger"))
            self.set_status("Nilai tidak valid.", True)
            return
        arg = "%d" % round(val * 1000) if key == "freq" else "%g" % val
        if self.send(cmd + " " + arg):
            self.msg_kontrol.configure(text=cmd + " dikirim: " + arg, fg=self.c("muted"))
            if key == "freq":
                self.send("GET")

    def apply_cal(self, cmd, key):
        e = self.cal_fields.get(key)
        raw = e.get().strip() if e else ""
        line = cmd if raw == "" else cmd + " " + raw
        if self.send(line):
            self.msg_kal.configure(text="Perintah terkirim: " + line, fg=self.c("muted"))

    def log(self, text, tag):
        t = self.log_text
        t.configure(state="normal")
        stamp = time.strftime("%H:%M:%S")
        t.insert("end", stamp + "  ", "muted")
        t.insert("end", text + "\n", tag)
        t.configure(state="disabled")
        t.see("end")
        while int(t.index("end-1c").split(".")[0]) > 220:
            t.delete("1.0", "2.0")

    def clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def reset_view(self):
        self.hist.clear()
        self.last = None
        self.readout["mVin"].configure(text="--")
        self.readout["mIacs"].configure(text="--")
        self.readout["mVina"].configure(text="--")
        self.readout["mIina"].configure(text="--")
        self.readout["mPout"].configure(text="--")
        self.readout["mDuty"].configure(text="--")
        self.v_vout.configure(text="--")
        self.v_set.configure(text="--")
        self.v_state.configure(text="--", fg=self.c("muted"))
        self.v_mode.configure(text="--")
        self.v_fault.configure(text="--", fg=self.c("text"))
        self.v_uptime.configure(text="--")
        self.gauges[0].set(None)
        self.gauges[1].set(None)
        self.chart.redraw()
        self.chart_pwm.redraw()
        self.analysis_key = None
        self._refresh_analysis(force=True)

    def _on_close(self):
        self.stop_event.set()
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass
        self.destroy()


def main():
    app = BuckMonitor()
    app.mainloop()


if __name__ == "__main__":
    main()
