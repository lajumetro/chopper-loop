"""Lima tab GUI: Monitor, Kontrol, Scope, Kalibrasi, Log.

Tiap tab menerima `app` (lihat app.App) dan boleh mengimplementasikan
on_dat(d), on_par(), on_line(line), on_show(), on_transport().
"""
from __future__ import annotations

import json
import os
import time
import tkinter as tk
from tkinter import filedialog

from . import analysis
from .protocol import CAP_N, CTRL_HZ, LIMITS, STEP_MAX, CaptureAssembler, parse_kv, validate
from .widgets import FONT, BuckDiagram, Plot, ScrollFrame, StatusMark, link_plots

PROFILE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profiles")
CAPTURE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "captures")
DEFAULT_GAINS = {"kpv": 1.0, "kpi": 0.8, "kii": 800.0, "cff": 1.0}
# Raspberry Pi: 5.2 V (rugi kabel), ILIM 5.5 A (Pi 5 maks 5 A), PWM 100 kHz (CCM di atas 0.31 A)
PI_PRESET = {"vset": 5.2, "ilim": 5.5, "ovp": 6.5, "freq": 100000}
LOOP_KEYS = {"VLOOP": ("kpv",), "ILOOP": ("kpi", "kii")}


class Tab:
    title = ""

    def __init__(self, app, parent):
        self.app = app
        self.ui = app.ui
        self.frame = self.ui.frame(parent)

    def head(self, root, title, lead):
        row = self.ui.frame(root)
        row.pack(fill="x")
        self.ui.label(row, title, font=self.ui.f_h1).pack(side="left")
        right = self.ui.frame(row)
        right.pack(side="right")
        if lead:
            self.ui.label(root, lead, fg="muted", font=self.ui.f_body, justify="left",
                          wraplength=900).pack(anchor="w", pady=(2, 0))
        return right

    def scroll_root(self):
        sf = ScrollFrame(self.frame, self.ui)
        sf.pack(fill="both", expand=True)
        root = self.ui.frame(sf.inner)
        root.pack(fill="both", expand=True, padx=24, pady=(16, 24))
        return root

    def field_row(self, parent, label, unit, width=8, hint=None):
        cell = self.ui.frame(parent)
        self.ui.label(cell, "%s%s" % (label, " (%s)" % unit if unit else ""), fg="muted",
                      font=self.ui.f_label).pack(anchor="w")
        row = self.ui.frame(cell)
        row.pack(anchor="w", pady=(3, 0))
        box, e = self.ui.entry(row, width=width)
        box.pack(side="left")
        info = self.ui.dyn_label(cell, hint or "", font=self.ui.f_small)
        info.role = "muted"
        info.configure(fg=self.ui.c("muted"))
        info.pack(anchor="w", pady=(3, 0))
        return cell, row, e, info

    def on_dat(self, d):
        pass

    def on_par(self):
        pass

    def on_line(self, line):
        pass

    def on_show(self):
        pass

    def on_transport(self):
        pass


# ===================================================================== MONITOR
def ina_valid(d, par):
    """INA219 terbaca di sampel ini. Firmware baru mengirim flag per baris DAT; firmware lama hanya PAR ina=
    (diperbarui saat GET), sehingga nilai lama yang macet tetap tampil seolah valid."""
    return d.ina_ok == 1 if d.ina_ok >= 0 else par.get("ina") != 0


def out_current(d, par):
    """Arus keluar untuk tampilan: INA219 (shunt 10 mohm, resolusi 1 mA) bila terbaca, jika tidak ACS712
    (20 A, noise dan offset ~0.1 A, tidak layak untuk arus kecil)."""
    return d.iina if ina_valid(d, par) else d.ia


class GainLab:
    """Slider gain untuk eksperimen: geser, nilai langsung dikirim ke board (VLOOP/ILOOP/CFF),
    amati Vo di grafik. Tanpa flash, tanpa identifikasi sistem."""
    # key, label, min, max, langkah, format, batas "mulai berisiko osilasi" (None = tidak ada)
    ROWS = (("kpv", "Kp tegangan", 0.2, 3.0, 0.05, "%.2f", 2.0),
            ("kpi", "Kp arus", 0.1, 1.2, 0.05, "%.2f", 0.9),
            ("kii", "Ki arus", 100, 3000, 50, "%.0f", 1500),
            ("cff", "CFF", 0.0, 1.5, 0.05, "%.2f", None),
            ("bref", "Refresh us", 50, 2000, 50, "%.0f", None),
            ("brefd", "Refresh %", 0.0, 10.0, 0.5, "%.1f", None),
            ("ton", "Ton min ns", 0, 2000, 100, "%.0f", None))
    BREF_DEFAULT = dict(bref=1000.0, brefd=3.0, ton=1000.0)   # sama dengan default firmware
    SEND_DELAY_MS = 120

    def __init__(self, app, parent):
        self.app = app
        ui = self.ui = app.ui
        self.sl, self.val = {}, {}
        self.vals = dict(DEFAULT_GAINS, **self.BREF_DEFAULT)
        self._job = None
        self._pending = set()
        self._busy = True                     # s.set() saat membangun jangan memicu pengiriman
        self._touched = 0.0
        ui.label(parent, "Gain live", font=ui.f_sub).pack(anchor="w")
        for key, lab, lo, hi, step, fmt, warn in self.ROWS:
            row = ui.frame(parent)
            row.pack(fill="x", pady=(3, 0))
            ui.label(row, lab, fg="muted", font=ui.f_label, width=11, anchor="w").pack(side="left")
            s = ui.slider(row, lo, hi, step, length=220, command=lambda _v, k=key: self._moved(k))
            s.set(self.vals[key])
            s.pack(side="left", padx=(0, 8))
            v = ui.dyn_label(row, fmt % self.vals[key], font=ui.f_label, width=6, anchor="e")
            v.pack(side="left")
            self.sl[key], self.val[key] = s, v
        foot = ui.frame(parent)
        foot.pack(fill="x", pady=(6, 0))
        ui.button(foot, "Default", self.reset, padx=10, pady=3, font=ui.f_label).pack(side="left")
        self.note = ui.dyn_label(foot, "", font=ui.f_small)
        self.note.pack(side="left", padx=(10, 0))
        self.note.role = "muted"
        self._busy = False
        self._moved(None)

    def _moved(self, key):
        if self._busy:
            return
        if key is not None:
            self._touched = time.time()
            self._pending.add({"kpi": "kii", "brefd": "bref", "ton": "bref"}.get(key, key))   # dikirim bersama
            if self._job is not None:
                self.app.after_cancel(self._job)
            self._job = self.app.after(self.SEND_DELAY_MS, self._send)
        risky = False
        for k, _lab, _lo, _hi, _st, fmt, warn in self.ROWS:
            v = float(self.sl[k].get())
            self.vals[k] = v
            hot = warn is not None and v > warn
            risky |= hot
            self.ui.set_role(self.val[k], "warn" if hot else "text", fmt % v)
        self.ui.set_role(self.note, "warn" if risky else "muted",
                         "gain tinggi: bisa berosilasi" if risky else "dikirim saat digeser")

    def _send(self):
        self._job = None
        pend, self._pending = self._pending, set()
        for key in ("kpv", "kii", "cff", "bref"):
            if key not in pend:
                continue
            if key == "kpv":
                line = "VLOOP %g" % self.vals["kpv"]
            elif key == "kii":
                line = "ILOOP %g %g" % (self.vals["kpi"], self.vals["kii"])
            elif key == "bref":
                line = "BREF %g %g %g" % (self.vals["bref"], self.vals["brefd"], self.vals["ton"])
            else:
                line = "CFF %g" % self.vals["cff"]
            self.app.send(line, quiet=True)

    def reset(self):
        b = self.BREF_DEFAULT
        self.set_all(dict(DEFAULT_GAINS, **b))
        self.app.send_many(["VLOOP %g" % DEFAULT_GAINS["kpv"],
                            "ILOOP %g %g" % (DEFAULT_GAINS["kpi"], DEFAULT_GAINS["kii"]),
                            "CFF %g" % DEFAULT_GAINS["cff"],
                            "BREF %g %g %g" % (b["bref"], b["brefd"], b["ton"])], quiet=True)

    def set_all(self, vals):
        self._busy = True
        try:
            for k, v in vals.items():
                if k in self.sl:
                    self.sl[k].set(v)
        finally:
            self._busy = False
        self._moved(None)

    def sync(self, par):
        """Ikuti nilai aktif board, kecuali pengguna baru saja menggeser."""
        if self._job is not None or time.time() - self._touched < 1.5:
            return
        got = {k: par[k] for k in self.sl if isinstance(par.get(k), float)}
        if got:
            self.set_all(got)


class MonitorTab(Tab):
    title = "Monitor"
    WINDOWS = [("30 s", 30), ("60 s", 60), ("5 mnt", 300)]

    def __init__(self, app, parent):
        super().__init__(app, parent)
        ui = self.ui
        self.window_s = 30
        root = ui.frame(self.frame)
        root.pack(fill="both", expand=True, padx=24, pady=(14, 14))
        right = self.head(root, "Monitor", None)
        self.btn_rec = ui.button(right, "Rekam CSV", app.toggle_record)
        self.btn_rec.pack(side="left", padx=(0, 8))
        ui.button(right, "Stop", lambda: app.send("OFF")).pack(side="left", padx=(0, 8))
        ui.button(right, "Start", lambda: app.send("ON"), kind="primary").pack(side="left")

        # ---- tile angka utama
        tiles = ui.frame(root)
        tiles.pack(fill="x", pady=(14, 0))
        self.tile = {}
        specs = [("vout", "Tegangan keluar", "V"), ("iout", "Arus keluar", "A"), ("pout", "Daya keluar", "W"),
                 ("vin", "Tegangan masuk", "V"), ("duty", "Duty PWM", "%"), ("state", "Status", "")]
        for i, (key, title, unit) in enumerate(specs):
            tiles.grid_columnconfigure(i, weight=1, uniform="tile")
            cell = ui.frame(tiles, "panel")
            cell.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            inner = ui.frame(cell, "panel")
            inner.pack(fill="both", expand=True, padx=14, pady=10)
            ui.label(inner, title, fg="muted", bg="panel", font=ui.f_label).pack(anchor="w")
            row = ui.frame(inner, "panel")
            row.pack(anchor="w")
            val = ui.dyn_label(row, "--", bg="panel", font=ui.f_num_big)
            val.pack(side="left")
            if unit:
                ui.label(row, unit, fg="muted", bg="panel", font=ui.f_body).pack(side="left", padx=(4, 0), pady=(8, 0))
            sub = ui.label(inner, " ", fg="muted", bg="panel", font=ui.f_small)
            sub.pack(anchor="w")
            self.tile[key] = (val, sub)

        # ---- grafik + diagram
        stage = ui.frame(root)
        stage.pack(fill="both", expand=True, pady=(14, 0))
        stage.grid_columnconfigure(0, weight=1)
        stage.grid_rowconfigure(0, weight=1)
        charts = ui.frame(stage)
        charts.grid(row=0, column=0, sticky="nsew")
        # rentang waktu grafik, menempel di atas grafik yang diaturnya
        span = ui.frame(charts)
        span.pack(fill="x", pady=(0, 2))
        self.win_btns = {}
        for text, sec in reversed(self.WINDOWS):
            bt = ui.button(span, text, lambda s=sec: self.set_window(s), kind="ghost", padx=8, pady=2,
                           font=ui.f_label)
            bt.pack(side="right")
            self.win_btns[sec] = bt
        ui.label(span, "Rentang", fg="muted", font=ui.f_label).pack(side="right", padx=(0, 6))
        xf = lambda v: "%.0f" % v
        self.p_v = Plot(charts, ui, height=190, title="Tegangan keluar", xfmt=xf, xunit=" s")
        self.p_i = Plot(charts, ui, height=170, title="Arus", xfmt=xf, xunit=" s", include_zero=True)
        self.p_d = Plot(charts, ui, height=130, title="Duty", xfmt=xf, xunit=" s", ylim=(0, 100))
        for p in (self.p_v, self.p_i, self.p_d):
            p.pack(fill="both", expand=True, pady=(0, 4))
        link_plots([self.p_v, self.p_i, self.p_d])
        self.set_window(30)

        side = ui.frame(stage, width=440)
        side.grid(row=0, column=1, sticky="ns", padx=(18, 0))
        ui.label(side, "Rangkaian daya", font=ui.f_sub).pack(anchor="w")
        self.diagram = BuckDiagram(side, ui, width=440, height=250)
        self.diagram.pack(fill="x", pady=(4, 0))
        self.diagram.animate(True)
        ui.hline(side).pack(fill="x", pady=(8, 8))
        self.gains = GainLab(app, side)
        ui.hline(side).pack(fill="x", pady=(8, 8))
        ui.label(side, "Pemeriksaan otomatis", font=ui.f_sub).pack(anchor="w")
        self.diag = ui.text(side, height=7, font=ui.f_label)
        self.diag.configure(highlightthickness=0, padx=0, cursor="arrow")
        self.diag.pack(fill="x", pady=(4, 0))
        self._diag_key = None
        self.sim_box = ui.frame(side)
        self._build_sim(self.sim_box)
        self._draw_job = None

    def on_par(self):
        self.gains.sync(self.app.par)

    # ---- panel simulasi (hanya terlihat saat transport = simulasi)
    def _build_sim(self, box):
        ui = self.ui
        ui.hline(box).pack(fill="x", pady=(8, 8))
        head = ui.frame(box)
        head.pack(fill="x")
        ui.label(head, "Simulasi: beban dan sumber", font=ui.f_sub).pack(side="left")
        self.sim_info = ui.label(head, "", fg="muted", font=ui.f_small)
        self.sim_info.pack(side="right")
        row = ui.frame(box)
        row.pack(fill="x", pady=(6, 0))
        for text, ohm in (("Tanpa", 1000), ("10 ohm", 10), ("5 ohm", 5), ("3 ohm", 3), ("Hubung singkat", 0.2)):
            ui.button(row, text, lambda r=ohm: self.app.send("SIMLOAD %g" % r), padx=8, pady=4,
                      font=ui.f_label).pack(side="left", padx=(0, 4))
        row3 = ui.frame(box)
        row3.pack(fill="x", pady=(6, 0))
        ui.label(row3, "Arus", fg="muted", font=ui.f_label).pack(side="left", padx=(0, 6))
        for amp in (0.5, 2.5, 5.0):                  # profil Raspberry Pi: idle, sibuk, maksimum
            ui.button(row3, "%g A" % amp, lambda a=amp: self._sim_amps(a), padx=8, pady=4,
                      font=ui.f_label).pack(side="left", padx=(0, 4))
        row2 = ui.frame(box)
        row2.pack(fill="x", pady=(6, 0))
        ui.label(row2, "Vin", fg="muted", font=ui.f_label).pack(side="left", padx=(0, 6))
        for v in (9.0, 12.3, 15.0, 19.0):
            ui.button(row2, "%g V" % v, lambda x=v: self.app.send("SIMVIN %g" % x), padx=8, pady=4,
                      font=ui.f_label).pack(side="left", padx=(0, 4))

    def _sim_amps(self, amps):
        """Beban resistif yang menarik `amps` pada VSET aktif."""
        vset = self.app.par.get("vset")
        vset = vset if isinstance(vset, float) and vset > 0.5 else 5.0
        self.app.send("SIMLOAD %.3f" % (vset / amps))

    def on_transport(self):
        if self.app.is_sim:
            self.sim_box.pack(fill="x")
        else:
            self.sim_box.pack_forget()

    def set_window(self, sec):
        self.window_s = sec
        for s, b in self.win_btns.items():
            self.ui.set_kind(b, "selected" if s == sec else "ghost")
        self.redraw()

    def on_dat(self, d):
        ui = self.ui
        st_role = {0: "muted", 1: "accent_ink", 2: "ok", 3: "danger"}[d.state if 0 <= d.state <= 3 else 0]
        v, s = self.tile["vout"]
        ui.set_role(v, "text", "%.3f" % d.vout)
        s.configure(text="setpoint %.2f V" % d.vset)
        v, s = self.tile["iout"]
        ina_ok = ina_valid(d, self.app.par)
        ui.set_role(v, "warn" if d.mode == 1 and d.state == 2 else "text", "%.3f" % out_current(d, self.app.par))
        # angka besar = INA219 bila terbaca; dua sensor selalu ditulis berdampingan sebagai pembanding
        s.configure(text="%s  ·  ACS %.2f A  ·  ILIM %.2f A" % (
            "INA %.3f A" % d.iina if ina_ok else "INA tidak terbaca", d.ia, d.ilim))
        v, s = self.tile["pout"]
        ui.set_role(v, "text", "%.2f" % d.pout)
        s.configure(text="INA219 %.3f V" % d.vina if ina_ok else "dari Vo x ACS (INA tidak terbaca)")
        v, s = self.tile["vin"]
        uvlo = self.app.par.get("uvlo")
        low = isinstance(uvlo, float) and d.vin < uvlo
        ui.set_role(v, "danger" if low else "text", "%.2f" % d.vin)
        s.configure(text="UVLO %.1f V" % uvlo if isinstance(uvlo, float) else " ")
        v, s = self.tile["duty"]
        ui.set_role(v, "warn" if d.duty >= 89.5 else "text", "%.1f" % d.duty)
        f = self.app.par.get("freq")
        s.configure(text="PWM %.0f kHz" % (f / 1000) if isinstance(f, float) else " ")
        v, s = self.tile["state"]
        ui.set_role(v, st_role, d.state_name)
        s.configure(text=("Fault %s" % d.fault_name) if d.fault else
                    ("Mode %s" % d.mode_name if d.state == 2 else "Mode --"))
        self.diagram.update_values(vin=d.vin, vo=d.vout, ia=out_current(d, self.app.par), duty=d.duty, state=d.state,
                                   mode=d.mode, fault=d.fault_name, pout=d.pout)
        if self.app.is_sim:
            sim = self.app.transport.sim
            self.sim_info.configure(text="R = %s  ·  Vin %.1f V" % (
                "terbuka" if sim.rload >= 999 else "%.2f ohm" % sim.rload, sim.vin))
        if self._draw_job is None:
            self._draw_job = self.app.after(120, self.redraw)

    def redraw(self):
        self._draw_job = None
        hist = self.app.hist
        if not hist or not self.frame.winfo_ismapped():
            return
        t_end = hist[-1].t
        rows = [h for h in hist if t_end - h.t <= self.window_s * 1000]
        x = [(h.t - t_end) / 1000.0 for h in rows]
        self.p_v.set_data(x, [
            dict(label="Setpoint", role="muted", ys=[h.vset if h.state == 2 else None for h in rows],
                 unit="V", dash=(5, 4), width=1),
            dict(label="Vo", role="accent_ink", ys=[h.vout for h in rows], unit="V")])
        self.p_i.set_data(x, [
            dict(label="ILIM", role="muted", ys=[h.ilim for h in rows], unit="A", dash=(5, 4), width=1),
            dict(label="INA219", role="s2", ys=[h.iina if ina_valid(h, self.app.par) else None for h in rows], unit="A"),
            dict(label="ACS712", role="s1", ys=[h.ia for h in rows], unit="A")])
        self.p_d.set_data(x, [dict(label="Duty", role="s1", ys=[h.duty for h in rows], unit="%")])
        badge = "SIMULASI" if self.app.is_sim else ("REKAM" if self.app.recording else "")
        for p in (self.p_v, self.p_i, self.p_d):
            p.badge = ""
        self.p_v.badge = badge
        self.p_v.redraw()
        items = analysis.diagnose(self.app.last, self.app.par, self.app.trip, list(hist)[-40:])
        key = tuple(items)
        if key != self._diag_key:
            self._diag_key = key
            t = self.diag
            t.configure(state="normal")
            t.delete("1.0", "end")
            mark = {"ok": "OK  ", "warn": "!   ", "err": "X   ", "muted": "-   "}
            for lvl, txt in items:
                t.insert("end", mark.get(lvl, "-   "), {"warn": "warn", "err": "err", "ok": "ok"}.get(lvl, "muted"))
                t.insert("end", txt + "\n", "err" if lvl == "err" else "b" if lvl == "warn" else "muted")
            # tinggi mengikuti baris tampilan (teks panjang dibungkus), bukan jumlah item
            try:
                t.update_idletasks()
                lines = t.count("1.0", "end", "displaylines")
                lines = lines[0] if isinstance(lines, tuple) else int(lines or 0)
            except Exception:
                lines = len(items)
            t.configure(state="disabled", height=min(9, max(3, lines)))

    def on_show(self):
        self.redraw()

    def on_record(self, on):
        self.ui.set_kind(self.btn_rec, "selected" if on else "normal")
        self.btn_rec.configure(text="Berhenti rekam" if on else "Rekam CSV")


# ===================================================================== KONTROL
class KontrolTab(Tab):
    title = "Kontrol"

    def __init__(self, app, parent):
        super().__init__(app, parent)
        ui = self.ui
        root = self.scroll_root()
        self.head(root, "Kontrol", "Semua nilai diperiksa terhadap batas firmware sebelum dikirim. "
                  "Nilai aktif dibaca ulang dari board (GET) setelah tiap perubahan.")
        self.fields = {}

        # ---- output
        body, _ = ui.section(root, "Output")
        row = ui.frame(body)
        row.pack(fill="x")
        ui.button(row, "ON", lambda: app.send("ON"), kind="primary", padx=22).pack(side="left", padx=(0, 6))
        ui.button(row, "OFF", lambda: app.send("OFF"), padx=22).pack(side="left", padx=(0, 6))
        ui.button(row, "CLR fault", lambda: app.send("CLR")).pack(side="left", padx=(0, 14))
        ui.label(row, "ON ditolak bila fault aktif, sensor ACS tidak valid, atau Vin di bawah UVLO. "
                 "Esc di mana saja = OFF.", fg="muted", font=ui.f_label).pack(side="left")

        # ---- setpoint
        body, _ = ui.section(root, "Setpoint dan batas")
        grid = ui.frame(body)
        grid.pack(fill="x")
        for col, (key, label, hint) in enumerate([
                ("vset", "VSET", "0 - 12 V"), ("ilim", "ILIM", "0.1 - 6 A, AWD = ILIM + 1.5 A"),
                ("slew", "SLEW", "laju ramp setpoint"), ("freq", "FREQ", "10 - 100 kHz, hanya saat OFF")]):
            self._setting(grid, col, key, label, hint)

        body, _ = ui.section(root, "Proteksi dan telemetri")
        grid = ui.frame(body)
        grid.pack(fill="x")
        self._setting(grid, 0, "ovp", "OVP", "3 - 13 V, trip 1 ms")
        self._setting(grid, 1, "uvlo", "UVLO", "7 - 18 V, trip 10 ms")
        self._setting(grid, 2, "wdt", "WDT", "ms tanpa perintah -> OFF, 0 = mati", raw=("WDT", "ms"))
        self._setting(grid, 3, "rate", "RATE", "periode DAT, 20 - 5000 ms", raw=("RATE", "ms"))

        # ---- gain
        body, _ = ui.section(root, "Gain kontrol", "Kaskade 20 kHz: loop tegangan memberi referensi arus "
                             "(dijepit ILIM, jadi CC otomatis), loop arus memberi duty = u / Vin. Gain tidak "
                             "disimpan di flash: kirim ulang setelah reset, atau pakai profil.")
        self.loop_inp = {}
        for title, cmd, keys in (("Loop tegangan", "VLOOP", (("kpv", "Kp (A/V)"),)),
                                 ("Loop arus", "ILOOP", (("kpi", "Kp (V/A)"), ("kii", "Ki (V/As)")))):
            row = ui.frame(body)
            row.pack(fill="x", pady=(0, 8))
            ui.label(row, title, width=14, anchor="w").pack(side="left")
            for key, lab in keys:
                box, e = ui.entry(row, width=9)
                box.pack(side="left", padx=(0, 6))
                self.loop_inp[key] = e
                ui.label(row, lab, fg="muted", font=ui.f_label).pack(side="left", padx=(0, 16))
            ui.button(row, "Terapkan", lambda c=cmd: self.apply_loop(c)).pack(side="left")
        adv = ui.frame(body)
        adv.pack(fill="x", pady=(6, 0))
        self._setting(adv, 0, "cff", "CFF", "bobot arus kapasitor C dVo/dt, 0 - 2")
        cell = ui.frame(adv)
        cell.grid(row=0, column=1, sticky="sw", padx=(22, 0))
        ui.button(cell, "Kembalikan default", self.restore_defaults).pack(anchor="w", pady=(18, 0))
        self.msg_loop = ui.dyn_label(body, "", font=ui.f_label)
        self.msg_loop.pack(anchor="w", pady=(8, 0))

        # ---- profil
        body, _ = ui.section(root, "Profil", "Simpan setelan aktif (setpoint, batas, proteksi, gain) ke file "
                             "JSON lalu terapkan lagi dengan satu klik.")
        row = ui.frame(body)
        row.pack(fill="x")
        self.prof_var = tk.StringVar(value="")
        self.prof_menu_btn = tk.Menubutton(row, textvariable=self.prof_var, relief="flat", bd=0, padx=12, pady=6,
                                           width=22, anchor="w", font=ui.f_body, cursor="hand2",
                                           highlightthickness=0)
        ui.style(self.prof_menu_btn, lambda w: w.configure(bg=ui.c("panel"), fg=ui.c("text"),
                                                           activebackground=ui.c("btn_active"),
                                                           activeforeground=ui.c("text")))
        self.prof_menu_btn.pack(side="left", padx=(0, 6))
        ui.button(row, "Terapkan profil", self.apply_profile, kind="primary").pack(side="left", padx=(0, 6))
        ui.button(row, "Hapus", self.delete_profile).pack(side="left", padx=(0, 18))
        box, self.prof_name = ui.entry(row, width=18, justify="left")
        box.pack(side="left", padx=(0, 6))
        ui.button(row, "Simpan setelan aktif", self.save_profile).pack(side="left")
        ui.button(row, "Preset Raspberry Pi", self.apply_pi_preset).pack(side="right")
        self.msg_prof = ui.dyn_label(body, "", font=ui.f_label)
        self.msg_prof.pack(anchor="w", pady=(8, 0))
        self._refresh_profiles()

        # ---- terminal
        body, _ = ui.section(root, "Terminal", "Perintah mentah ke firmware. Atas/Bawah untuk riwayat.")
        row = ui.frame(body)
        row.pack(fill="x")
        box, self.term = ui.entry(row, width=48, justify="left")
        box.pack(side="left", padx=(0, 6))
        self.term.bind("<Return>", lambda _e: self.term_send())
        self.term.bind("<Up>", lambda _e: self.term_hist(-1))
        self.term.bind("<Down>", lambda _e: self.term_hist(1))
        ui.button(row, "Kirim", self.term_send).pack(side="left", padx=(0, 6))
        for c in ("GET", "ID", "PING"):
            ui.button(row, c, lambda x=c: app.send(x), kind="ghost").pack(side="left")
        ui.button(row, "RESET board", lambda: app.send("RESET"), kind="ghost").pack(side="left")
        self.history = []
        self.hpos = 0
        self.reply = ui.dyn_label(body, "Belum ada balasan.", font=ui.f_mono, justify="left", wraplength=880)
        self.reply.pack(anchor="w", pady=(10, 0))

    # ---- field setelan
    def _setting(self, grid, col, key, label, hint, raw=None):
        unit = raw[1] if raw else LIMITS[key][3]
        cell, row, e, info = self.field_row(grid, label, unit, hint=hint)
        cell.grid(row=0, column=col, sticky="nw", padx=(0 if col == 0 else 22, 0))
        self.ui.button(row, "Terapkan", lambda: self.apply(key, raw)).pack(side="left", padx=(6, 0))
        e.bind("<Return>", lambda _e: self.apply(key, raw))
        self.fields[key] = (e, info, hint)

    def apply(self, key, raw=None):
        e, info, hint = self.fields[key]
        try:
            v = float(e.get().strip().replace(",", "."))
        except ValueError:
            self.ui.set_role(info, "danger", "Bukan angka.")
            return
        if raw:
            line = "%s %d" % (raw[0], int(v))
        else:
            err = validate(key, v)
            if err:
                self.ui.set_role(info, "danger", err)
                return
            cmd = LIMITS[key][0]
            line = "%s %d" % (cmd, int(v * 1000)) if key == "freq" else "%s %g" % (cmd, v)
        if self.app.send(line):
            self.ui.set_role(info, "muted", "Terkirim: " + line)
            self.app.after(250, lambda: self.app.send("GET", quiet=True))

    def apply_loop(self, cmd):
        keys = LOOP_KEYS[cmd]
        vals = []
        for k in keys:
            try:
                v = float(self.loop_inp[k].get().strip().replace(",", "."))
            except ValueError:
                self.ui.set_role(self.msg_loop, "danger", "%s bukan angka." % k.upper())
                return
            err = validate(k, v)
            if err:
                self.ui.set_role(self.msg_loop, "danger", err)
                return
            vals.append(v)
        line = " ".join([cmd] + ["%g" % v for v in vals])
        if self.app.send(line):
            self.ui.set_role(self.msg_loop, "muted", "Terkirim: " + line)
            self.app.after(250, lambda: self.app.send("GET", quiet=True))

    def restore_defaults(self):
        g = DEFAULT_GAINS
        self.app.send_many(["VLOOP %g" % g["kpv"], "ILOOP %g %g" % (g["kpi"], g["kii"]),
                            "CFF %g" % g["cff"], "GET"])
        self.ui.set_role(self.msg_loop, "muted", "Gain default firmware 1.4 dikirim.")

    def apply_pi_preset(self):
        """Setelan untuk menyalakan Raspberry Pi (lihat docs/KONTROL.md, bagian Raspberry Pi)."""
        p, g = PI_PRESET, DEFAULT_GAINS
        cmds = ["OVP %g" % p["ovp"], "ILIM %g" % p["ilim"], "VSET %g" % p["vset"], "VLOOP %g" % g["kpv"],
                "ILOOP %g %g" % (g["kpi"], g["kii"]), "CFF %g" % g["cff"]]
        running = self.app.last is not None and self.app.last.state in (1, 2)
        if not running:
            cmds.append("FREQ %d" % p["freq"])
        cmds.append("GET")
        self.app.send_many(cmds)
        note = "" if not running else " FREQ tidak diubah karena output sedang ON (OFF dulu untuk 100 kHz)."
        self.ui.set_role(self.msg_prof, "ok" if not running else "accent_ink",
                         "Preset Raspberry Pi: 5.2 V, ILIM 5.5 A, OVP 6.5 V, 100 kHz." + note)

    def on_par(self):
        par = self.app.par
        focus = self.app.focus_get()
        for key, (e, info, hint) in self.fields.items():
            v = par.get(key)
            if not isinstance(v, float):
                continue
            shown = v / 1000.0 if key == "freq" else v
            if e is not focus:
                e.delete(0, "end")
                e.insert(0, "%g" % shown)
            self.ui.set_role(info, "muted", "aktif %g  ·  %s" % (shown, hint))
        for key, e in self.loop_inp.items():
            if isinstance(par.get(key), float) and e is not focus:
                e.delete(0, "end")
                e.insert(0, "%g" % par[key])

    # ---- profil
    def _profiles(self):
        try:
            return sorted(f[:-5] for f in os.listdir(PROFILE_DIR) if f.endswith(".json"))
        except OSError:
            return []

    def _refresh_profiles(self, select=None):
        ui = self.ui
        m = tk.Menu(self.prof_menu_btn, tearoff=0, bg=ui.c("panel"), fg=ui.c("text"),
                    activebackground=ui.c("accent"), activeforeground=ui.c("on_accent"), bd=0)
        names = self._profiles()
        for n in names:
            m.add_command(label=n, command=lambda x=n: self.prof_var.set(x))
        if not names:
            m.add_command(label="(belum ada profil)", state="disabled")
        self.prof_menu_btn.configure(menu=m)
        if select:
            self.prof_var.set(select)
        elif self.prof_var.get() not in names:
            self.prof_var.set(names[0] if names else "Pilih profil")

    def save_profile(self):
        name = "".join(ch for ch in self.prof_name.get().strip() if ch.isalnum() or ch in " -_")[:40].strip()
        if not name:
            self.ui.set_role(self.msg_prof, "danger", "Isi nama profil dulu.")
            return
        par = self.app.par
        keys = ("vset", "ilim", "slew", "freq", "ovp", "uvlo", "kpv", "kpi", "kii", "cff")
        data = {k: par[k] for k in keys if isinstance(par.get(k), float)}
        if len(data) < 6:
            self.ui.set_role(self.msg_prof, "danger", "Parameter belum dibaca dari board. Tekan GET dulu.")
            return
        os.makedirs(PROFILE_DIR, exist_ok=True)
        with open(os.path.join(PROFILE_DIR, name + ".json"), "w", encoding="utf-8") as fh:
            json.dump({"nama": name, "dibuat": time.strftime("%Y-%m-%d %H:%M"), "par": data}, fh, indent=2)
        self._refresh_profiles(select=name)
        self.ui.set_role(self.msg_prof, "ok", "Profil '%s' disimpan (%d parameter)." % (name, len(data)))

    def apply_profile(self):
        name = self.prof_var.get()
        path = os.path.join(PROFILE_DIR, name + ".json")
        try:
            with open(path, encoding="utf-8") as fh:
                p = json.load(fh)["par"]
        except (OSError, ValueError, KeyError):
            self.ui.set_role(self.msg_prof, "danger", "Profil tidak bisa dibaca.")
            return
        cmds = []
        for k in ("ilim", "ovp", "uvlo", "slew", "vset", "cff"):
            if k in p:
                cmds.append("%s %g" % (LIMITS[k][0], p[k]))
        if "kpv" in p:
            cmds.append("VLOOP %g" % p["kpv"])
        if "kpi" in p and "kii" in p:
            cmds.append("ILOOP %g %g" % (p["kpi"], p["kii"]))
        if "freq" in p and (self.app.last is None or self.app.last.state not in (1, 2)):
            cmds.append("FREQ %d" % p["freq"])
        cmds.append("GET")
        self.app.send_many(cmds)
        self.ui.set_role(self.msg_prof, "ok", "Profil '%s' diterapkan: %d perintah." % (name, len(cmds) - 1))

    def delete_profile(self):
        name = self.prof_var.get()
        path = os.path.join(PROFILE_DIR, name + ".json")
        if os.path.exists(path):
            os.remove(path)
            self._refresh_profiles()
            self.ui.set_role(self.msg_prof, "muted", "Profil '%s' dihapus." % name)

    # ---- terminal
    def term_send(self):
        line = self.term.get().strip()
        if not line:
            return
        if self.app.send(line):
            self.history.append(line)
            self.hpos = len(self.history)
            self.term.delete(0, "end")

    def term_hist(self, d):
        if not self.history:
            return
        self.hpos = max(0, min(len(self.history), self.hpos + d))
        self.term.delete(0, "end")
        if self.hpos < len(self.history):
            self.term.insert(0, self.history[self.hpos])

    def on_line(self, line):
        if line.startswith(("OK", "ERR")) or line == "PONG" or line.startswith("INF,BuckCtl"):
            role = "danger" if line.startswith("ERR") else "ok"
            self.ui.set_role(self.reply, role, time.strftime("%H:%M:%S  ") + line)


# ======================================================================= SCOPE
class ScopeTab(Tab):
    title = "Scope"
    DIVS = [(1, "26 ms"), (4, "102 ms"), (20, "512 ms"), (80, "2.0 s")]
    PRES = [(0.125, "12 %"), (0.25, "25 %"), (0.5, "50 %")]

    def __init__(self, app, parent):
        super().__init__(app, parent)
        ui = self.ui
        self.asm = CaptureAssembler()
        self.cap = None
        self.ref = None
        self.phase = None          # None | arm | step | wait | dump
        self.deadline = 0
        self.div = 20
        self.pre = 0.125
        self.auto_fault = tk.BooleanVar(value=True)
        root = ui.frame(self.frame)
        root.pack(fill="both", expand=True, padx=24, pady=(14, 14))
        self.head(root, "Scope", "Perekam 20 kHz di firmware: uji respons step, kotak hitam fault "
                  "(~100 ms sebelum trip), atau picu manual. Rekaman 1024 sampel dikirim setelah selesai.")

        ctl = ui.frame(root)
        ctl.pack(fill="x", pady=(12, 0))
        c1, r1, self.e_target, self.i_target = self.field_row(ctl, "Target step", "V", width=7,
                                                              hint="maks %.1f V dari VSET" % STEP_MAX)
        c1.pack(side="left", padx=(0, 18))
        self.e_target.bind("<Return>", lambda _e: self.run_step())
        cw = ui.frame(ctl)
        cw.pack(side="left", padx=(0, 18), anchor="n")
        ui.label(cw, "Jendela rekam", fg="muted", font=ui.f_label).pack(anchor="w")
        rw = ui.frame(cw)
        rw.pack(anchor="w", pady=(3, 0))
        self.div_btns = {}
        for d, txt in self.DIVS:
            b = ui.button(rw, txt, lambda x=d: self.set_div(x), kind="ghost", padx=8, pady=5)
            b.pack(side="left")
            self.div_btns[d] = b
        cp = ui.frame(ctl)
        cp.pack(side="left", padx=(0, 18), anchor="n")
        ui.label(cp, "Sebelum pemicu", fg="muted", font=ui.f_label).pack(anchor="w")
        rp = ui.frame(cp)
        rp.pack(anchor="w", pady=(3, 0))
        self.pre_btns = {}
        for pf, txt in self.PRES:
            b = ui.button(rp, txt, lambda x=pf: self.set_pre(x), kind="ghost", padx=8, pady=5)
            b.pack(side="left")
            self.pre_btns[pf] = b
        act = ui.frame(ctl)
        act.pack(side="right", anchor="s")
        self.btn_step = ui.button(act, "Jalankan uji step", self.run_step, kind="primary")
        self.btn_step.pack(side="left", padx=(0, 6))
        ui.button(act, "Picu manual", self.run_manual).pack(side="left", padx=(0, 6))
        ui.button(act, "Ambil rekaman", self.dump).pack(side="left")
        self.set_div(20)
        self.set_pre(0.125)

        bar = ui.frame(root)
        bar.pack(fill="x", pady=(10, 0))
        self.dot = StatusMark(bar, ui)
        self.dot.pack(side="left", padx=(0, 4))
        self.status = ui.dyn_label(bar, "Siap. Nyalakan output, isi target, lalu jalankan uji step.",
                                   font=ui.f_body)
        self.status.pack(side="left")
        for text, cmd in (("Simpan CSV", self.save_csv), ("Buka CSV", self.load_csv),
                          ("Ekspor PNG", self.export_png), ("Jadikan pembanding", self.set_ref),
                          ("Hapus pembanding", self.clear_ref)):
            ui.button(bar, text, cmd, kind="ghost", padx=8, pady=4, font=ui.f_label).pack(side="right")
        cb = tk.Checkbutton(bar, text="Ambil otomatis rekaman fault", variable=self.auto_fault, bd=0,
                            highlightthickness=0, font=ui.f_label)
        ui.style(cb, lambda w: w.configure(bg=ui.c("bg"), fg=ui.c("muted"), selectcolor=ui.c("panel"),
                                           activebackground=ui.c("bg"), activeforeground=ui.c("text")))
        cb.pack(side="right", padx=(0, 12))

        stage = ui.frame(root)
        stage.pack(fill="both", expand=True, pady=(10, 0))
        stage.grid_columnconfigure(0, weight=1)
        stage.grid_rowconfigure(0, weight=1)
        plots = ui.frame(stage)
        plots.grid(row=0, column=0, sticky="nsew")
        xf = lambda v: "%.0f" % v if abs(v) >= 10 or v == 0 else "%.1f" % v
        self.p_v = Plot(plots, ui, height=220, title="Tegangan keluar", xfmt=xf, xunit=" ms",
                        empty="Belum ada rekaman")
        self.p_i = Plot(plots, ui, height=170, title="Arus", xfmt=xf, xunit=" ms", include_zero=True,
                        empty=" ")
        self.p_d = Plot(plots, ui, height=130, title="Duty", xfmt=xf, xunit=" ms", ylim=(0, 100), empty=" ")
        for p in (self.p_v, self.p_i, self.p_d):
            p.pack(fill="both", expand=True, pady=(0, 4))
        link_plots([self.p_v, self.p_i, self.p_d])
        side = ui.frame(stage, width=330)
        side.grid(row=0, column=1, sticky="ns", padx=(18, 0))
        side.grid_propagate(False)
        side.pack_propagate(False)
        self.side_title = ui.label(side, "Hasil", font=ui.f_h2)
        self.side_title.pack(anchor="w")
        self.side_sub = ui.label(side, "", fg="muted", font=ui.f_small, justify="left", wraplength=320)
        self.side_sub.pack(anchor="w", pady=(2, 8))
        self.table = ui.frame(side)
        self.table.pack(fill="x")
        self.notes = ui.text(side, height=10, font=ui.f_label)
        self.notes.configure(highlightthickness=0, padx=0)
        self.notes.pack(fill="both", expand=True, pady=(8, 0))
        self._tick()

    # ---- opsi
    def set_div(self, d):
        self.div = d
        for k, b in self.div_btns.items():
            self.ui.set_kind(b, "selected" if k == d else "ghost")

    def set_pre(self, p):
        self.pre = p
        for k, b in self.pre_btns.items():
            self.ui.set_kind(b, "selected" if k == p else "ghost")

    def say(self, text, role="text", dot="muted"):
        self.ui.set_role(self.status, role, text)
        self.dot.set(dot)

    # ---- alur uji step
    def run_step(self):
        last = self.app.last
        if self.phase:
            self.say("Masih ada pengambilan yang berjalan.", "warn", "warn")
            return
        if last is None or last.state != 2:
            self.say("Output harus RUN (tekan Start) sebelum uji step.", "danger", "danger")
            return
        try:
            v = float(self.e_target.get().strip().replace(",", "."))
        except ValueError:
            self.say("Target step bukan angka.", "danger", "danger")
            return
        if abs(v - last.vset) > STEP_MAX:
            self.say("Loncatan %.2f V melebihi batas %.1f V." % (abs(v - last.vset), STEP_MAX), "danger", "danger")
            return
        if abs(v - last.vset) < 0.1:
            self.say("Target sama dengan setpoint sekarang (%.2f V)." % last.vset, "danger", "danger")
            return
        self.step_from = last.vset
        self.step_to = v
        pre_n = int(CAP_N * self.pre)
        self.app.send("CAP ARM %d %d" % (self.div, pre_n))
        self.phase = "arm"
        # isi pra-pemicu dulu, baru STEP
        self.deadline = time.time() + pre_n * self.div / CTRL_HZ + 0.15
        self.say("Mengisi data sebelum pemicu...", "text", "accent_ink")

    def run_manual(self):
        if self.phase:
            return
        pre_n = int(CAP_N * self.pre)
        self.app.send("CAP ARM %d %d" % (self.div, pre_n))
        self.phase = "manual"
        self.deadline = time.time() + pre_n * self.div / CTRL_HZ + 0.15
        self.say("Mengisi data sebelum pemicu manual...", "text", "accent_ink")

    def dump(self):
        if self.phase in ("dump",):
            return
        self.app.send("CAP DUMP")
        self.phase = "dump"
        self.deadline = time.time() + 30
        self.say("Meminta rekaman...", "text", "accent_ink")

    def _tick(self):
        now = time.time()
        if self.phase == "arm" and now >= self.deadline:
            self.app.send("STEP %g" % self.step_to)
            self.phase = "wait"
            self.deadline = now + CAP_N * self.div / CTRL_HZ + 3
            self.say("Step %.2f -> %.2f V, merekam %.2f s..." % (self.step_from, self.step_to,
                                                                 CAP_N * self.div / CTRL_HZ), "text", "accent_ink")
        elif self.phase == "manual" and now >= self.deadline:
            self.app.send("CAP TRIG")
            self.phase = "wait"
            self.deadline = now + CAP_N * self.div / CTRL_HZ + 3
            self.say("Dipicu manual, merekam...", "text", "accent_ink")
        elif self.phase == "dump" and self.asm.active:
            self.say("Menerima rekaman %d %%" % (self.asm.progress * 100), "text", "accent_ink")
        if self.phase in ("wait", "dump") and now > self.deadline:
            self.phase = None
            self.say("Waktu habis menunggu perekam. Cek koneksi, lalu tekan Ambil rekaman.", "danger", "danger")
        self.app.after(100, self._tick)

    def on_line(self, line):
        if line.startswith("CAP,"):
            cap = self.asm.feed(line)
            if cap is not None:
                self.phase = None
                cap.label = time.strftime("%H:%M:%S")
                self.show(cap)
                if cap.reason == "FAULT":
                    self._autosave_fault(cap)
            return
        if line.startswith("EVT,CAP,DONE"):
            kv = parse_kv(line, 3)
            if self.phase == "wait" or (kv.get("reason") == "FAULT" and self.auto_fault.get() and not self.phase):
                self.dump()
            elif kv.get("reason") == "FAULT":
                self.say("Kotak hitam fault siap. Tekan Ambil rekaman.", "warn", "warn")
            return
        if self.phase in ("arm", "wait", "manual", "dump") and line.startswith("ERR"):
            if line.startswith(("ERR NOT_RUN", "ERR STEP_TOO_BIG", "ERR RANGE", "ERR BUSY", "ERR CAP_NOT_READY",
                                "ERR NOT_ARMED")):
                self.phase = None
                self.say("Ditolak firmware: " + line, "danger", "danger")

    def _autosave_fault(self, cap):
        """Simpan rekaman fault otomatis ke gui/captures/ (CSV + latest_fault.txt berisi ringkasan, trip,
        PAR), supaya tidak perlu menyalin log setiap kali ada fault."""
        try:
            os.makedirs(CAPTURE_DIR, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            csv_path = os.path.join(CAPTURE_DIR, "fault_%s.csv" % stamp)
            analysis.save_capture_csv(cap, csv_path)
            par = self.app.par
            keys = ("vset", "ilim", "slew", "freq", "ovp", "uvlo", "kpv", "kpi", "kii", "cff", "acszero",
                    "vooff", "gvo", "gvi", "gia", "isr", "isravg", "miss", "awd", "hod", "bref", "brefd", "ton")
            lines = ["Fault %s pada %s" % (cap.header.get("fault", "?"), stamp), "",
                     "PAR: " + ", ".join("%s=%s" % (k, par[k]) for k in keys if k in par), ""]
            if self.app.trip:
                lines += ["TRIP: " + ", ".join("%s=%s" % kv for kv in self.app.trip.items()), ""]
            hist = list(self.app.hist)[-15:]
            if hist:
                lines += ["Telemetri terakhir (tiap ~RATE ms; kotak hitam tidak merekam Vin):",
                          "  t_ms     state fault  vin    vout   ia    ina    duty"]
                for h in hist:
                    lines.append("  %-8d %-5d %-5d %-6.2f %-6.3f %-5.2f %-6.3f %.1f" % (
                        h.t, h.state, h.fault, h.vin, h.vout, h.ia, h.iina, h.duty))
                lines.append("")
            lines += analysis.blackbox_summary(cap) + ["", "CSV: " + os.path.basename(csv_path)]
            with open(os.path.join(CAPTURE_DIR, "latest_fault.txt"), "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            self.say("Rekaman fault %s diterima dan disimpan ke gui/captures/." % cap.header.get("fault", "?"),
                     "warn", "warn")
        except OSError as e:
            self.say("Rekaman fault diterima, gagal disimpan: %s" % e, "warn", "warn")

    # ---- tampilan
    def show(self, cap):
        self.cap = cap
        t = cap.t_ms
        vr = [v if v > 0 else None for v in cap.vr]
        sv = [dict(label="Setpoint", role="muted", ys=vr, unit="V", dash=(5, 4), width=1)]
        if self.ref is not None and len(self.ref):
            sv.append(dict(label="Pembanding", role="s3", ys=self._ref_on(t, self.ref), unit="V", width=2))
        sv.append(dict(label="Vo", role="s1", ys=cap.vo, unit="V"))
        for p in (self.p_v, self.p_i, self.p_d):
            p.marks = [(0.0, "pemicu")]
        self.p_v.set_data(t, sv)
        self.p_i.set_data(t, [dict(label="Puncak per tick", role="s2", ys=cap.ipk, unit="A", width=1),
                              dict(label="Rata-rata", role="s1", ys=cap.ia, unit="A")])
        self.p_d.set_data(t, [dict(label="Duty", role="s1", ys=[d * 100 for d in cap.duty], unit="%")])
        for w in self.table.winfo_children():
            w.destroy()
        h = cap.header
        self.side_sub.configure(text="%s  ·  %s  ·  %d sampel @ %.0f Hz\nKpv %s  Kpi %s  Kii %s  ·  ILIM %s A  ·  PWM %s kHz" % (
            cap.label, cap.reason, len(cap), cap.hz, h.get("kpv", "?"), h.get("kpi", "?"), h.get("kii", "?"),
            h.get("ilim", "?"),
            "%g" % (h["freq"] / 1000) if isinstance(h.get("freq"), float) else "?"))
        self.notes.configure(state="normal")
        self.notes.delete("1.0", "end")
        if cap.reason == "FAULT":
            self.side_title.configure(text="Kotak hitam fault")
            for line in analysis.blackbox_summary(cap):
                self.notes.insert("end", line + "\n\n", "muted")
            self.say("Rekaman fault %s diterima." % h.get("fault", "?"), "warn", "warn")
        else:
            m = analysis.step_metrics(cap)
            if m is None:
                self.side_title.configure(text="Rekaman")
                self.notes.insert("end", "Tidak ada step yang jelas di rekaman ini.\n", "muted")
            else:
                self.side_title.configure(text="Respons step")
                for r, (k, v) in enumerate(m.rows()):
                    self.ui.label(self.table, k, fg="muted", font=self.ui.f_label).grid(row=r, column=0, sticky="w",
                                                                                     pady=1)
                    self.ui.label(self.table, v, font=(FONT, 10, "bold")).grid(row=r, column=1, sticky="e",
                                                                              padx=(16, 0))
                self.table.grid_columnconfigure(1, weight=1)
                self.notes.insert("end", self._interpret(m), "muted")
                if self.ref is not None:
                    mr = analysis.step_metrics(self.ref)
                    if mr:
                        self.notes.insert("end", "\nPembanding (%s): rise %s, overshoot %.1f %%, settling %s.\n" % (
                            self.ref.label, "%.2f ms" % mr.rise_ms if mr.rise_ms else "--", mr.overshoot_pct,
                            "%.1f ms" % mr.settling_ms if mr.settling_ms is not None else "--"), "muted")
            if hasattr(self, "step_to") and cap.reason == "STEP":
                self.e_target.delete(0, "end")
                self.e_target.insert(0, "%g" % self.step_from)     # siap step balik
            self.say("Rekaman %s diterima, %d sampel." % (cap.reason, len(cap)), "ok", "ok")
        self.notes.configure(state="disabled")

    @staticmethod
    def _interpret(m):
        out = []
        if m.duty_sat:
            out.append("Duty sempat mentok 90 %: respons dibatasi Vin, bukan oleh gain.")
        if m.overshoot_pct > 20:
            out.append("Overshoot besar: turunkan Kp loop tegangan (VLOOP) atau Ki loop arus.")
        elif m.overshoot_pct < 1 and m.rise_ms and m.rise_ms > 20:
            out.append("Respons lambat tanpa overshoot: Kp loop tegangan (VLOOP) bisa dinaikkan.")
        if m.settling_ms is None:
            out.append("Belum menetap di akhir jendela: perpanjang jendela rekam.")
        if abs(m.ess_mv) > 30:
            out.append("Galat tunak > 30 mV: cek kalibrasi atau mode CC.")
        if m.v_target > m.v0 and m.rise_ms and m.rise_ms > 2:
            out.append("Saat step naik, arus pengisian C dibatasi ILIM (loop arus); SLEW tidak berlaku untuk STEP.")
        return ("\n".join(out) + "\n") if out else "Respons wajar.\n"

    @staticmethod
    def _ref_on(t, ref):
        """Resampel Vo pembanding ke sumbu waktu rekaman sekarang (interpolasi linear,
        None di luar jangkauan), karena jendela dan laju sampelnya bisa berbeda."""
        rt, rv = ref.t_ms, ref.vo
        out, j = [], 0
        for x in t:
            if x < rt[0] or x > rt[-1]:
                out.append(None)
                continue
            while j < len(rt) - 2 and rt[j + 1] < x:
                j += 1
            x0, x1 = rt[j], rt[j + 1]
            f = 0.0 if x1 == x0 else (x - x0) / (x1 - x0)
            out.append(rv[j] + (rv[j + 1] - rv[j]) * f)
        return out

    def set_ref(self):
        if self.cap is None:
            return
        self.ref = self.cap
        self.say("Rekaman %s dijadikan pembanding." % self.cap.label, "muted", "muted")

    def clear_ref(self):
        self.ref = None
        if self.cap is not None:
            self.show(self.cap)

    def save_csv(self):
        if self.cap is None:
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile="rekaman_%s_%s.csv" % (self.cap.reason.lower(),
                                                                               time.strftime("%Y%m%d_%H%M%S")))
        if path:
            analysis.save_capture_csv(self.cap, path)
            self.say("Disimpan: " + os.path.basename(path), "ok", "ok")

    def load_csv(self):
        path = filedialog.askopenfilename(filetypes=[("CSV", "*.csv")])
        if path:
            try:
                cap = analysis.load_capture_csv(path)
            except (OSError, ValueError, IndexError) as e:
                self.say("Gagal membaca CSV: %s" % e, "danger", "danger")
                return
            cap.label = os.path.basename(path)
            self.show(cap)

    def export_png(self):
        if self.cap is None:
            return
        path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG", "*.png")],
                                            initialfile="rekaman_%s.png" % time.strftime("%Y%m%d_%H%M%S"))
        if not path:
            return
        try:
            from .report import capture_figure
            capture_figure(self.cap, path, ref=self.ref)
            self.say("Gambar disimpan: " + os.path.basename(path), "ok", "ok")
        except Exception as e:                         # matplotlib tidak ada, dsb.
            self.say("Ekspor gagal: %s" % e, "danger", "danger")


# =================================================================== KALIBRASI
class KalibrasiTab(Tab):
    title = "Kalibrasi"

    STEPS = [
        ("zero", "Nol arus ACS712", "ZERO",
         "Output OFF, beban tidak menarik arus. Firmware merata-rata ADC ACS dan menyimpannya sebagai titik 0 A."),
        ("voz", "Offset tegangan keluar", "CAL VOZ",
         "Output ON dengan VSET rendah (mis. 1 V). Acuan: multimeter di terminal keluar, atau kosongkan untuk "
         "INA219. Harus di bawah 2 V."),
        ("vo", "Gain tegangan keluar", "CAL VO",
         "Output ON di tegangan kerja (5 - 10 V). Acuan multimeter atau kosong untuk INA219. Jalankan setelah offset."),
        ("vi", "Gain tegangan masuk", "CAL VI",
         "Ukur Vin dengan multimeter lalu isi nilainya (wajib, minimal 3 V)."),
        ("ia", "Gain arus", "CAL IA",
         "Output ON dengan beban, arus di atas 0.3 A. Acuan ammeter atau kosong untuk INA219."),
    ]

    def __init__(self, app, parent):
        super().__init__(app, parent)
        ui = self.ui
        root = self.scroll_root()
        self.head(root, "Kalibrasi", "Urutan di bawah mengikuti ketergantungan: offset dulu, baru gain. "
                  "Syarat tiap langkah diperiksa langsung dari telemetri. Hasil hilang saat board reset "
                  "(belum disimpan di flash): catat nilainya di bagian bawah.")
        self.rows = {}
        self.btns = {}
        for i, (key, title, cmd, desc) in enumerate(self.STEPS):
            body, head = ui.section(root, "%d.  %s" % (i + 1, title), desc, pady=(16, 0))
            ui.label(head, cmd, fg="muted", font=ui.f_mono).pack(side="right")
            row = ui.frame(body)
            row.pack(fill="x")
            cond_dot = StatusMark(row, ui)
            cond_dot.pack(side="left", padx=(0, 4))
            cond = ui.dyn_label(row, "Menunggu telemetri", font=ui.f_body, width=48, anchor="w")
            cond.pack(side="left")
            e = None
            if key != "zero":
                ui.label(row, "Acuan", fg="muted", font=ui.f_label).pack(side="left", padx=(12, 6))
                box, e = ui.entry(row, width=8)
                box.pack(side="left")
                ui.label(row, "A" if key == "ia" else "V", fg="muted", font=ui.f_label).pack(side="left",
                                                                                          padx=(4, 10))
            btn = ui.button(row, "Jalankan", lambda k=key: self.run(k))
            btn.pack(side="left", padx=(8, 0))
            if key == "voz":
                ui.button(row, "VSET 1 V lalu ON", lambda: app.send_many(["VSET 1", "ON"]), kind="ghost").pack(
                    side="left", padx=(6, 0))
            res = ui.dyn_label(body, "", font=ui.f_label)
            res.pack(anchor="w", pady=(6, 0))
            self.rows[key] = (cond_dot, cond, e, res, cmd)
            self.btns[key] = btn
        body, _ = ui.section(root, "Nilai aktif di board")
        grid = ui.frame(body)
        grid.pack(fill="x")
        self.par_view = {}
        for i, (key, title, fmt) in enumerate([("acszero", "Nol ACS (count)", "%.1f"),
                                               ("vooff", "Offset Vo (count)", "%.1f"),
                                               ("gvo", "Gain Vo", "%.4f"), ("gvi", "Gain Vin", "%.4f"),
                                               ("gia", "Gain arus", "%.4f"), ("acsdiv", "Pembagi ACS", "%.3f")]):
            grid.grid_columnconfigure(i, weight=1)
            cell = ui.frame(grid)
            cell.grid(row=0, column=i, sticky="w")
            ui.label(cell, title, fg="muted", font=ui.f_label).pack(anchor="w")
            v = ui.label(cell, "--", font=ui.f_num)
            v.pack(anchor="w")
            self.par_view[key] = (v, fmt)
        row = ui.frame(body)
        row.pack(fill="x", pady=(10, 0))
        ui.button(row, "Baca ulang (GET)", lambda: app.send("GET")).pack(side="left", padx=(0, 6))
        ui.button(row, "Salin sebagai perintah", self.copy_cmds, kind="ghost").pack(side="left")
        self.msg = ui.dyn_label(row, "", font=ui.f_label)
        self.msg.pack(side="left", padx=(12, 0))
        self.pending = None

    def _cond(self, key, d):
        """(ok, teks) syarat langkah terhadap telemetri terakhir."""
        if d is None:
            return False, "Menunggu telemetri"
        ina = self.app.par.get("ina") != 0
        if key == "zero":
            if d.state != 0:
                return False, "Output harus OFF (sekarang %s)" % d.state_name
            return abs(d.ia) < 0.5, "OFF, ACS terbaca %.3f A" % d.ia
        if key == "voz":
            if d.state != 2:
                return False, "Nyalakan output dengan VSET < 2 V"
            return d.vout < 2.0, "Vo %.3f V  ·  INA %.3f V" % (d.vout, d.vina)
        if key == "vo":
            if d.state != 2:
                return False, "Nyalakan output (Vo > 1 V)"
            return d.vout > 1.0, "Vo %.3f V  ·  INA %.3f V%s" % (d.vout, d.vina, "" if ina else "  ·  isi acuan")
        if key == "vi":
            return d.vin > 3.0, "Vin terbaca %.2f V  ·  acuan wajib diisi" % d.vin
        if key == "ia":
            if d.state != 2:
                return False, "Nyalakan output dengan beban > 0.3 A"
            return d.ia > 0.3, "ACS %.3f A  ·  INA %.3f A" % (d.ia, d.iina)
        return False, ""

    def on_dat(self, d):
        if not self.frame.winfo_ismapped():
            return
        for key, (dot, cond, e, res, cmd) in self.rows.items():
            ok, txt = self._cond(key, d)
            dot.set("ok" if ok else "warn")
            self.ui.set_role(cond, "text" if ok else "muted", txt)
            kind = "primary" if ok else "normal"
            if self.btns[key].kind != kind:
                self.ui.set_kind(self.btns[key], kind)

    def run(self, key):
        dot, cond, e, res, cmd = self.rows[key]
        line = cmd
        if e is not None and e.get().strip():
            try:
                v = float(e.get().strip().replace(",", "."))
            except ValueError:
                self.ui.set_role(res, "danger", "Acuan bukan angka.")
                return
            line = "%s %g" % (cmd, v)
        elif key == "vi":
            self.ui.set_role(res, "danger", "Isi Vin hasil ukur multimeter.")
            return
        if self.app.send(line):
            self.pending = key
            self.ui.set_role(res, "muted", "Terkirim: " + line)

    def on_line(self, line):
        if self.pending and (line.startswith("OK ZERO") or line.startswith("OK CAL_") or line.startswith("ERR")):
            res = self.rows[self.pending][3]
            hint = {"ERR NOT_IDLE": "output harus OFF", "ERR NEED_V>1": "Vo dan acuan harus > 1 V",
                    "ERR NEED_V<2": "acuan harus 0 - 2 V", "ERR ADC_CLIP": "ADC mentok 0, naikkan VSET sedikit",
                    "ERR NEED_V>3": "Vin dan acuan harus > 3 V", "ERR NEED_I>0.3": "arus dan acuan harus > 0.3 A",
                    "ERR SENSOR": "ACS tidak valid"}.get(line, "")
            self.ui.set_role(res, "danger" if line.startswith("ERR") else "ok",
                             line + ("  ·  " + hint if hint else ""))
            self.pending = None
            self.app.after(200, lambda: self.app.send("GET", quiet=True))

    def on_par(self):
        for key, (lab, fmt) in self.par_view.items():
            v = self.app.par.get(key)
            if isinstance(v, float):
                lab.configure(text=fmt % v)

    def copy_cmds(self):
        par = self.app.par
        if not isinstance(par.get("gvo"), float):
            self.ui.set_role(self.msg, "danger", "Belum ada PAR.")
            return
        txt = "gvo=%.4f gvi=%.4f gia=%.4f vooff=%.1f acszero=%.1f" % (
            par["gvo"], par["gvi"], par["gia"], par.get("vooff", 0.0), par.get("acszero", 0.0))
        self.app.clipboard_clear()
        self.app.clipboard_append(txt)
        self.ui.set_role(self.msg, "ok", "Disalin: " + txt)

    def on_show(self):
        self.on_dat(self.app.last)


# ========================================================================= LOG
class LogTab(Tab):
    title = "Log"
    FILTERS = [("semua", "Semua"), ("evt", "Event"), ("reply", "Balasan"), ("tx", "Dikirim"), ("err", "Error")]

    def __init__(self, app, parent):
        super().__init__(app, parent)
        ui = self.ui
        root = ui.frame(self.frame)
        root.pack(fill="both", expand=True, padx=24, pady=(14, 14))
        right = self.head(root, "Log", "Peristiwa, balasan, dan perintah. DAT tidak dicatat di sini "
                          "(pakai Rekam CSV di Monitor).")
        ui.button(right, "Simpan log", self.save, kind="ghost").pack(side="left", padx=(0, 6))
        ui.button(right, "Bersihkan", self.clear, kind="ghost").pack(side="left")
        body, _ = ui.section(root, "Riwayat fault", pady=(14, 0))
        self.faults = ui.text(body, height=4, font=ui.f_mono)
        self.faults.pack(fill="x")
        self.faults.insert("end", "Belum ada fault pada sesi ini.\n", "muted")
        self.faults.configure(state="disabled")
        self.n_faults = 0
        body, head = ui.section(root, "Pesan", pady=(14, 0))
        body.master.pack_configure(fill="both", expand=True)
        self.filter = "semua"
        self.fbtn = {}
        for key, text in self.FILTERS:
            b = ui.button(head, text, lambda k=key: self.set_filter(k), kind="ghost", padx=8, pady=3,
                          font=ui.f_label)
            b.pack(side="right")
            self.fbtn[key] = b
        self.text = ui.text(body, height=12)
        self.text.pack(fill="both", expand=True)
        self.text.configure(state="disabled")
        self.entries = []
        self.set_filter("semua")

    def add(self, text, tag, kind):
        stamp = time.strftime("%H:%M:%S")
        self.entries.append((stamp, text, tag, kind))
        if len(self.entries) > 4000:
            self.entries = self.entries[-3000:]
            self._render()
            return
        if self._match(kind, tag):
            self._insert(stamp, text, tag)

    def _match(self, kind, tag):
        f = self.filter
        return f == "semua" or f == kind or (f == "err" and tag == "err")

    def _insert(self, stamp, text, tag):
        t = self.text
        t.configure(state="normal")
        t.insert("end", stamp + "  ", "muted")
        t.insert("end", text + "\n", tag)
        if int(t.index("end-1c").split(".")[0]) > 3000:
            t.delete("1.0", "500.0")
        t.see("end")
        t.configure(state="disabled")

    def _render(self):
        t = self.text
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.configure(state="disabled")
        for stamp, text, tag, kind in self.entries[-3000:]:
            if self._match(kind, tag):
                self._insert(stamp, text, tag)

    def set_filter(self, key):
        self.filter = key
        for k, b in self.fbtn.items():
            self.ui.set_kind(b, "selected" if k == key else "ghost")
        self._render()

    def add_fault(self, name, detail):
        t = self.faults
        t.configure(state="normal")
        if self.n_faults == 0:
            t.delete("1.0", "end")
        self.n_faults += 1
        t.insert("end", "%s  " % time.strftime("%H:%M:%S"), "muted")
        t.insert("end", "%-16s" % name, "err")
        t.insert("end", detail + "\n", "muted")
        t.see("end")
        t.configure(state="disabled")

    def clear(self):
        self.entries = []
        self._render()

    def save(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Teks", "*.txt")],
                                            initialfile="log_buck_%s.txt" % time.strftime("%Y%m%d_%H%M%S"))
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                for stamp, text, tag, kind in self.entries:
                    fh.write("%s  %s\n" % (stamp, text))
