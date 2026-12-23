"""Buck Monitor: desktop GUI for STM32F411 closed-loop buck (+ ESP32-C3 bridge)."""
from __future__ import annotations

import csv
import json
import os
import queue
import time
import tkinter as tk
from collections import deque

from .protocol import FAULT_HINTS, parse_dat, parse_kv
from .tabs import IdentTab, KalibrasiTab, KontrolTab, LogTab, MonitorTab, ScopeTab
from .transport import HAVE_SERIAL, SerialTransport, SimTransport, WifiTransport, list_serial_ports
from .widgets import FONT, ConnIcon, IconButton, StatusDot, UI

APP_NAME = "Buck Monitor"
APP_VER = "2.0"
VERIFY_S = 3.0          # seconds to wait for BuckCtl reply after opening USB port
GUI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REC_DIR = os.path.join(GUI_DIR, "recordings")
SETTINGS = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "BuckMonitor", "settings.json")
TABS = [("monitor", MonitorTab), ("kontrol", KontrolTab), ("scope", ScopeTab), ("ident", IdentTab),
        ("kalibrasi", KalibrasiTab), ("log", LogTab)]
MODES = [("usb", "USB"), ("wifi", "WiFi"), ("sim", "Simulation")]


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


class App(tk.Tk):
    def __init__(self, start_mode=None):
        super().__init__()
        self._verify = None                    # active USB board verification state
        self.settings = load_settings()
        self.title("%s %s" % (APP_NAME, APP_VER))
        self._set_icon()
        self.geometry(self.settings.get("geometry", "1340x900"))
        self.minsize(1200, 780)
        self.ui = UI(self, self.settings.get("theme", "dark"))
        self.rx = queue.Queue()
        self.transport = None
        self.mode = start_mode or self.settings.get("mode", "sim")
        if self.mode == "usb" and not HAVE_SERIAL:
            self.mode = "sim"
        self.hist = deque(maxlen=3200)          # ~5 min at 10 Hz
        self.last = None
        self.par = {}
        self.trip = None
        self.fw = ""
        self.link = {}
        self.recording = None
        self.rec_rows = 0
        self.rx_count = 0
        self.rx_rate = 0.0
        self._rate_t = time.time()
        self._last_dat_t = 0.0
        self._prev_fault = 0
        self._heartbeat_t = 0.0
        self.current = "monitor"
        self.configure(bg=self.ui.c("bg"))
        self.ui.style(self, lambda w: w.configure(bg=self.ui.c("bg")))
        self._build()
        self.set_mode(self.mode)
        self.select_tab("monitor")
        self._bind_keys()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(40, self._poll)
        self.after(1000, self._slow_tick)
        if start_mode == "sim" or (start_mode is None and self.mode == "sim"):
            self.after(300, self.connect)

    # ================================================================ layout
    def _build(self):
        ui = self.ui
        header = self.header = ui.frame(self)
        header.pack(fill="x")
        self._build_header(header)
        self.banner = ui.frame(self, "danger")
        self.banner_txt = tk.Label(self.banner, font=(FONT, 10, "bold"), anchor="w", bd=0)
        ui.style(self.banner_txt, lambda w: w.configure(bg=ui.c("danger"), fg=ui.c("on_danger")))
        self.banner_txt.pack(side="left", padx=22, pady=7)
        b = tk.Button(self.banner, text="CLR fault", command=lambda: self.send("CLR"), relief="flat", bd=0,
                      padx=12, pady=3, font=(FONT, 9, "bold"), cursor="hand2")
        ui.style(b, lambda w: w.configure(bg=ui.c("on_danger"), fg=ui.c("danger"),
                                          activebackground=ui.c("panel"), activeforeground=ui.c("danger")))
        b.pack(side="right", padx=22)
        ui.hline(self).pack(fill="x")

        self.statusbar = ui.frame(self, "panel")
        self.statusbar.pack(side="bottom", fill="x")
        self._build_statusbar(self.statusbar)

        body = ui.frame(self)
        body.pack(fill="both", expand=True)
        nav = ui.frame(body, width=184)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        self._build_nav(nav)
        ui.vline(body).pack(side="left", fill="y")
        main = ui.frame(body)
        main.pack(side="left", fill="both", expand=True)
        main.grid_rowconfigure(0, weight=1)
        main.grid_columnconfigure(0, weight=1)
        self.tabs = {}
        for key, cls in TABS:
            tab = cls(self, main)
            tab.frame.grid(row=0, column=0, sticky="nsew")
            self.tabs[key] = tab
        self.log_tab = self.tabs["log"]

    def _set_icon(self):
        """Window and taskbar icon (instead of default Python icon)."""
        assets = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
        try:
            if os.name == "nt":
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PowerElectronics.BuckMonitor")
                self.iconbitmap(default=os.path.join(assets, "buck.ico"))
            else:
                self._icon = tk.PhotoImage(file=os.path.join(assets, "buck.png"))
                self.iconphoto(True, self._icon)
        except Exception:
            pass                                    # icon is cosmetic only

    def _build_header(self, h):
        ui = self.ui
        brand = ui.frame(h)
        brand.pack(side="left", padx=(22, 16), pady=10)
        word = ui.frame(brand)
        word.pack(anchor="w")
        ui.label(word, "POWER", font=ui.f_brand).pack(side="left")
        ui.label(word, "ELECTRONICS", fg="accent_ink", font=ui.f_brand).pack(side="left", padx=(8, 0))

        right = ui.frame(h)
        right.pack(side="right", padx=(10, 18), pady=10)
        self.btn_theme = IconButton(right, ui, "sun", self.toggle_theme, size=36)
        self.btn_theme.pack(side="right", padx=(10, 0))
        self.btn_off = ui.button(right, "OFF   Esc", self.emergency_off, kind="danger",
                                 font=(FONT, 11, "bold"), padx=18, pady=9)
        self.btn_off.pack(side="right", padx=(10, 0))

        conn = ui.frame(right, "panel")
        conn.pack(side="right")
        inner = ui.frame(conn, "panel")
        inner.pack(padx=10, pady=8)
        ui.label(inner, "Mode", fg="muted", bg="panel", font=ui.f_label).pack(side="left", padx=(2, 8))
        self.mode_var = tk.StringVar(value="")
        self.mode_btn = tk.Menubutton(inner, textvariable=self.mode_var, relief="flat", bd=0, padx=10, pady=5,
                                      width=11, anchor="w", font=ui.f_body, cursor="hand2", highlightthickness=0)
        ui.style(self.mode_btn, lambda w: self._style_mode_menu())
        self.mode_btn.pack(side="left", padx=(0, 8))
        self.ctx = ui.frame(inner, "panel")
        self.ctx.pack(side="left", padx=(0, 8))
        # USB
        self.ctx_usb = ui.frame(self.ctx, "panel")
        self.port_var = tk.StringVar(value=self.settings.get("port", "Select port"))
        self.port_btn = tk.Menubutton(self.ctx_usb, textvariable=self.port_var, relief="flat", bd=0, padx=10,
                                      pady=5, width=10, anchor="w", font=ui.f_body, cursor="hand2",
                                      highlightthickness=0)
        ui.style(self.port_btn, lambda w: w.configure(bg=ui.c("panel2"), fg=ui.c("text"),
                                                      activebackground=ui.c("btn_active"),
                                                      activeforeground=ui.c("text")))
        self.port_btn.pack(side="left")
        ui.button(self.ctx_usb, "Scan", self.refresh_ports, kind="ghost", bg="panel",
                  padx=8, pady=5).pack(side="left")
        # WiFi
        self.ctx_wifi = ui.frame(self.ctx, "panel")
        box, self.host = ui.entry(self.ctx_wifi, width=16, bg="panel", justify="left")
        box.pack(side="left")
        self.host.insert(0, self.settings.get("host", "buck.local"))
        self.btn_conn = ui.button(inner, "Connect", self.toggle_connect, kind="primary", bg="panel")
        self.btn_conn.pack(side="left", padx=(0, 10))
        st = ui.frame(inner, "panel")
        st.pack(side="left")
        self.mark = ConnIcon(st, ui, bg="panel")
        self.mark.pack(side="left", padx=(0, 8))
        self.status = ui.dyn_label(st, "Disconnected", bg="panel", font=ui.f_label, width=24, anchor="w")
        self.status.role = "muted"
        self.status.pack(side="left")

    def _build_nav(self, nav):
        ui = self.ui
        self.nav = {}
        ui.frame(nav, height=10).pack(fill="x")
        for i, (key, cls) in enumerate(TABS):
            item = ui.frame(nav)
            item.pack(fill="x")
            bar = ui.frame(item, width=3)
            bar.pack(side="left", fill="y")
            btn = tk.Button(item, text=cls.title, anchor="w", relief="flat", bd=0, padx=18, pady=10,
                            font=ui.f_nav, cursor="hand2", command=lambda k=key: self.select_tab(k),
                            highlightthickness=0)
            btn.pack(side="left", fill="x", expand=True)
            badge = StatusDot(item, ui, size=8)
            self.nav[key] = (item, bar, btn, badge, False)
        ui.style(nav, lambda w: self._style_nav())
        foot = ui.frame(nav)
        foot.pack(side="bottom", fill="x", padx=20, pady=14)
        for t in ("Ctrl+1..5  switch tabs", "Esc  output OFF", "F5  read parameters"):
            ui.label(foot, t, fg="muted", font=ui.f_small).pack(anchor="w")
        ui.label(foot, "%s %s" % (APP_NAME, APP_VER), fg="muted", font=ui.f_small).pack(anchor="w", pady=(8, 0))

    def _build_statusbar(self, sb):
        ui = self.ui
        self.sb = {}
        for key in ("link", "fw", "uptime", "rate", "rec", "msg"):
            lb = ui.dyn_label(sb, "", bg="panel", font=ui.f_small)
            lb.role = "muted"
            lb.pack(side="left" if key != "msg" else "right", padx=(14, 0) if key != "msg" else (0, 14), pady=4)
            self.sb[key] = lb

    def _style_nav(self):
        ui = self.ui
        for key, (item, bar, btn, badge, on) in self.nav.items():
            active = key == self.current
            item.configure(bg=ui.c("bg"))
            bar.configure(bg=ui.c("accent_ink") if active else ui.c("bg"))
            btn.configure(bg=ui.c("panel") if active else ui.c("bg"),
                          fg=ui.c("text") if active else ui.c("muted"),
                          activebackground=ui.c("btn_active"), activeforeground=ui.c("text"),
                          font=(FONT, 11, "bold") if active else ui.f_nav)
            if on and not active:
                badge.pack(side="right", padx=(0, 14))
            else:
                badge.pack_forget()

    def badge(self, key, role="accent_ink"):
        item, bar, btn, b, _ = self.nav[key]
        b.set(role)
        self.nav[key] = (item, bar, btn, b, True)
        self._style_nav()

    def select_tab(self, key):
        self.current = key
        item, bar, btn, b, _ = self.nav[key]
        self.nav[key] = (item, bar, btn, b, False)
        self.tabs[key].frame.tkraise()
        self._style_nav()
        self.after(10, self.tabs[key].on_show)

    def _bind_keys(self):
        self.bind_all("<Escape>", lambda _e: self.emergency_off())
        for i, (key, _c) in enumerate(TABS):
            self.bind_all("<Control-Key-%d>" % (i + 1), lambda _e, k=key: self.select_tab(k))
        self.bind_all("<F5>", lambda _e: self.send("GET"))

    # ================================================================== theme
    def toggle_theme(self):
        self.ui.theme = "light" if self.ui.theme == "dark" else "dark"
        self.ui.apply()
        self.btn_theme.set_icon("moon" if self.ui.theme == "light" else "sun")
        for t in self.tabs.values():
            t.on_show()

    # ============================================================== connection
    @property
    def is_sim(self):
        return isinstance(self.transport, SimTransport) and self.transport.alive

    def set_mode(self, mode):
        if self.transport and self.transport.alive and mode != self.mode:
            self.disconnect()
        self.mode = mode
        self.mode_var.set(dict(MODES)[mode] + "  ▾")
        for w in (self.ctx_usb, self.ctx_wifi):
            w.pack_forget()
        if mode in ("usb", "wifi"):
            self.ctx.pack(side="left", padx=(0, 8), before=self.btn_conn)
            {"usb": self.ctx_usb, "wifi": self.ctx_wifi}[mode].pack(side="left")
        else:
            self.ctx.pack_forget()
        if mode == "usb":
            self.refresh_ports()

    def _style_mode_menu(self):
        ui = self.ui
        self.mode_btn.configure(bg=ui.c("panel2"), fg=ui.c("text"), activebackground=ui.c("btn_active"),
                                activeforeground=ui.c("text"))
        m = tk.Menu(self.mode_btn, tearoff=0, bg=ui.c("panel"), fg=ui.c("text"), activebackground=ui.c("accent"),
                    activeforeground=ui.c("on_accent"), bd=0, font=ui.f_body)
        for key, text in MODES:
            m.add_command(label=text, command=lambda k=key: self.set_mode(k))
        self.mode_btn.configure(menu=m)

    def refresh_ports(self):
        """Only STM32 ports (VID 0x0483) are selectable. Other ports are listed disabled."""
        ui = self.ui
        ports = list_serial_ports()
        stm = [p for p in ports if p[2]]
        others = len(ports) - len(stm)
        m = tk.Menu(self.port_btn, tearoff=0, bg=ui.c("panel"), fg=ui.c("text"), activebackground=ui.c("accent"),
                    activeforeground=ui.c("on_accent"), bd=0)
        for dev, desc, _ in stm:
            m.add_command(label="%s  %s" % (dev, desc), command=lambda d=dev: self.port_var.set(d))
        if not HAVE_SERIAL:
            m.add_command(label="(pyserial not installed)", state="disabled")
        elif not stm:
            m.add_command(label="(No STM32 detected, plug in USB board)", state="disabled")
        if others:
            m.add_separator()
            m.add_command(label="%d other ports hidden (not STM32)" % others, state="disabled")
        self.port_btn.configure(menu=m)
        devs = [p[0] for p in stm]
        if self.port_var.get() not in devs:
            self.port_var.set(devs[0] if devs else "Select port")

    def toggle_connect(self):
        if self.transport and self.transport.alive:
            self.disconnect()
        else:
            self.connect()

    def connect(self):
        on_line = lambda line: self.rx.put(("line", line))
        on_status = lambda text, err: self.rx.put(("status", text, err))
        try:
            if self.mode == "usb":
                port = self.port_var.get()
                if not port or port in ("Select port", "Pilih port"):
                    self.set_status("Select a port first", "danger")
                    return
                t = SerialTransport(on_line, on_status, port)
            elif self.mode == "wifi":
                host = self.host.get().strip()
                if not host:
                    self.set_status("Enter ESP address (buck.local / IP)", "danger")
                    return
                t = WifiTransport(on_line, on_status, host)
                self.set_status("Connecting to " + host + "...", "accent_ink")
            else:
                t = SimTransport(on_line, on_status)
            t.start()
        except Exception as e:
            self.set_status("Failed: %s" % e, "danger")
            return
        self.transport = t
        self._reset_session()
        self.ui.set_kind(self.btn_conn, "normal")
        self.btn_conn.configure(text="Disconnect")
        for tab in self.tabs.values():
            tab.on_transport()
        if isinstance(t, SerialTransport):
            # Open port doesn't guarantee it's our board: wait for BuckCtl reply first.
            self._verify = {"port": t.port, "until": time.time() + VERIFY_S, "next": 0.0}
            self.set_status("Checking %s..." % t.port, "accent_ink")
            self.after(150, self._verify_tick)
        else:
            self.after(250, lambda: self.send_many(["ID", "GET"], quiet=True))

    def _verify_tick(self):
        v, t = self._verify, self.transport
        if v is None or t is None or not t.alive:
            return
        now = time.time()
        if now > v["until"]:
            self.disconnect()
            msg = "%s is not a BuckCtl board" % v["port"]
            self.set_status(msg, "danger")
            self.notify("%s opened but did not answer ID as BuckCtl firmware; connection closed." % v["port"],
                        "danger")
            self.log_tab.add(msg, "err", "err")
            return
        if now >= v["next"]:
            t.send("ID")
            v["next"] = now + 0.7
        self.after(100, self._verify_tick)

    def _verified(self):
        port = self._verify["port"]
        self._verify = None
        self.set_status("Connected %s" % port, "ok")
        self.send_many(["ID", "GET"], quiet=True)

    def disconnect(self):
        self._verify = None
        if self.transport:
            self.transport.close()
        self.transport = None
        self.ui.set_kind(self.btn_conn, "primary")
        self.btn_conn.configure(text="Connect")
        self.set_status("Disconnected", "muted")
        for tab in self.tabs.values():
            tab.on_transport()

    def _reset_session(self):
        self.hist.clear()
        self.last = None
        self.par = {}
        self.trip = None
        self.fw = ""
        self._prev_fault = 0

    def set_status(self, text, role="muted"):
        self.ui.set_role(self.status, role, text[:40])
        self.mark.set({"muted": "muted", "danger": "danger", "ok": "ok"}.get(role, "accent_ink"))

    # ============================================================ send
    def send(self, line, quiet=False):
        t = self.transport
        if t is None or not t.alive:
            self.notify("Not connected. Choose a mode, then Connect.", "danger")
            return False
        if self._verify is not None:            # don't send ON etc. to unverified device
            self.notify("Wait, checking the board.", "accent_ink")
            return False
        err = t.send(line)
        if err:
            self.notify("Send failed: " + err, "danger")
            return False
        if not quiet:
            self.log_tab.add("> " + line, "tx", "tx")
        self._heartbeat_t = time.time()
        return True

    def send_many(self, lines, gap=120, quiet=False):
        for i, ln in enumerate(lines):
            self.after(i * gap, lambda x=ln: self.send(x, quiet=quiet))

    def emergency_off(self):
        if self.transport and self.transport.alive:
            self.send("OFF")
            self.notify("OFF sent.", "accent_ink")

    def notify(self, text, role="muted"):
        self.ui.set_role(self.sb["msg"], role, text)

    # ============================================================ receive
    def _poll(self):
        n = 0
        try:
            while n < 400:
                item = self.rx.get_nowait()
                n += 1
                if item[0] == "line":
                    self.handle_line(item[1])
                else:
                    _, text, err = item
                    self.set_status(text, "danger" if err else "ok")
                    if err:
                        self.log_tab.add(text, "err", "err")
        except queue.Empty:
            pass
        self.after(40, self._poll)

    def handle_line(self, line):
        self.rx_count += 1
        if self._verify is not None:
            # Proof it's our board: ID reply, or valid DAT telemetry (legacy firmware).
            if line.startswith("INF,BuckCtl,") or (line.startswith("DAT,") and parse_dat(line) is not None):
                self._verified()
            else:
                return                              # ignore data from unrecognized device
        if line.startswith("DAT,"):
            d = parse_dat(line)
            if d is not None:
                self.on_dat(d)
            return
        if line.startswith("CAP,"):
            ident = self.tabs["ident"]
            (ident if ident.wants_cap else self.tabs["scope"]).on_line(line)
            return
        if line.startswith("LINK,"):
            self.link = parse_kv(line)
            return
        if line.startswith("PAR,"):
            self.par.update(parse_kv(line))
            for t in self.tabs.values():
                t.on_par()
        elif line.startswith("INF,BuckCtl,"):
            parts = line.split(",")
            self.fw = parts[2]
            self.fw_build = next((x[6:] for x in parts[3:] if x.startswith("build=")), "")
        elif line.startswith("EVT,TRIP,"):
            self.trip = parse_kv(line, 2)
        elif line.startswith("EVT,CAP,DONE") and "reason=FAULT" in line:
            self.badge("scope", "danger")
        # log
        if line.startswith("EVT,"):
            tag = "err" if line.startswith(("EVT,FAULT", "EVT,TRIP")) else "evt"
            self.log_tab.add(line[4:], tag, "evt")
        elif line.startswith("ERR"):
            self.log_tab.add(line, "err", "reply")
            self.notify(line, "danger")
        elif line.startswith("OK") or line == "PONG":
            if not line.startswith("OK CAP DUMP"):
                self.log_tab.add(line, "ok", "reply")
        elif line.startswith("PAR,"):
            self.log_tab.add("parameters updated", "muted", "reply")
        else:
            self.log_tab.add(line, "muted", "evt")
        for t in self.tabs.values():
            t.on_line(line)

    def on_dat(self, d):
        if self.hist and d.t < self.hist[-1].t - 1000:          # board reset: timestamp jumped back
            self.hist.clear()
            self.log_tab.add("Firmware clock jumped back: board reset?", "warn", "evt")
        self.hist.append(d)
        self.last = d
        self._last_dat_t = time.time()
        if d.fault and not self._prev_fault:
            tr = self.trip if d.fault_name == "OCP_PEAK" and self.trip else None
            detail = ("peak %s A / limit %s A, Vo %s V" % (tr.get("ipk"), tr.get("itrip"), tr.get("vo"))
                      if tr else FAULT_HINTS.get(d.fault_name, ""))
            self.log_tab.add_fault(d.fault_name, detail)
            self.badge("log", "danger")
        self._prev_fault = d.fault
        if d.fault:
            self.banner_txt.configure(text="FAULT  %s    %s" % (d.fault_name, FAULT_HINTS.get(d.fault_name, "")))
            if not self.banner.winfo_ismapped():
                self.banner.pack(fill="x", after=self.header)
        elif self.banner.winfo_ismapped():
            self.banner.pack_forget()
        if self.recording:
            self.recording[1].writerow(["%.3f" % time.time(), d.t, d.state_name, d.mode_name, d.fault_name,
                                        d.vset, d.ilim, d.vin, d.vout, d.ia, d.vina, d.iina, d.pout, d.duty])
            self.rec_rows += 1
        for t in self.tabs.values():
            t.on_dat(d)

    # ========================================================= periodic
    def _slow_tick(self):
        now = time.time()
        dt = now - self._rate_t
        self.rx_rate = self.rx_count / dt if dt > 0 else 0
        self.rx_count = 0
        self._rate_t = now
        t = self.transport
        alive = t is not None and t.alive
        sb = self.sb
        sb["link"].configure(text=t.label if alive else "Disconnected")
        sb["fw"].configure(text=("Firmware %s%s" % (self.fw, " · " + self.fw_build if getattr(self, "fw_build", "") else ""))
                           if self.fw else "Firmware --")
        if self.last is not None:
            s = self.last.t // 1000
            sb["uptime"].configure(text="Uptime %02d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60))
        stale = alive and self._last_dat_t and now - self._last_dat_t > 2.0
        self.ui.set_role(sb["rate"], "danger" if stale else "muted",
                         "Telemetry stalled %.0f s" % (now - self._last_dat_t) if stale
                         else "%.0f lines/s" % self.rx_rate)
        if isinstance(t, WifiTransport) and self.link:
            sb["link"].configure(text="%s  ·  RSSI %s dBm  ·  STM %s" % (
                t.label, self.link.get("rssi", "?"), "online" if self.link.get("online") == 1.0 else "OFFLINE"))
        self.ui.set_role(sb["rec"], "danger" if self.recording else "muted",
                         ("REC %d rows" % self.rec_rows) if self.recording else "")
        # heartbeat: firmware WDT turns off output if no command arrives for `wdt` ms
        wdt = self.par.get("wdt")
        if alive and isinstance(wdt, float) and wdt > 0 and now - self._heartbeat_t > wdt / 3000.0:
            self.send("PING", quiet=True)
        self.after(1000, self._slow_tick)

    # =========================================================== record CSV
    def toggle_record(self):
        if self.recording:
            fh, _w, path = self.recording
            fh.close()
            self.recording = None
            self.notify("Recording saved: %s (%d rows)" % (os.path.basename(path), self.rec_rows), "ok")
            self.tabs["monitor"].on_record(False)
            return
        os.makedirs(REC_DIR, exist_ok=True)
        path = os.path.join(REC_DIR, "telemetry_%s.csv" % time.strftime("%Y%m%d_%H%M%S"))
        fh = open(path, "w", newline="", encoding="utf-8")
        w = csv.writer(fh)
        w.writerow(["t_host", "t_ms", "state", "mode", "fault", "vset", "ilim", "vin", "vout",
                    "ia_acs", "v_ina", "i_ina", "pout", "duty_pct"])
        self.recording = (fh, w, path)
        self.rec_rows = 0
        self.tabs["monitor"].on_record(True)
        self.notify("Recording to " + os.path.relpath(path, GUI_DIR), "danger")

    # ============================================================== close
    def on_close(self):
        if self.recording:
            self.toggle_record()
        if self.transport:
            self.transport.close()
        s = dict(self.settings)
        s.update(theme=self.ui.theme, mode=self.mode, port=self.port_var.get(), host=self.host.get().strip(),
                 geometry=self.geometry())
        try:
            os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
            with open(SETTINGS, "w", encoding="utf-8") as fh:
                json.dump(s, fh, indent=2)
        except OSError:
            pass
        self.destroy()


def main(argv=None):
    import sys
    argv = sys.argv[1:] if argv is None else argv
    mode = None
    for a in argv:
        if a in ("--sim", "--demo"):
            mode = "sim"
        elif a == "--usb":
            mode = "usb"
        elif a == "--wifi":
            mode = "wifi"
    app = App(start_mode=mode)
    if app.ui.theme == "light":
        app.btn_theme.set_icon("moon")
    app.mainloop()
