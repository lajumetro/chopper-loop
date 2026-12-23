"""Five GUI tabs: Monitor, Control, Scope, Calibration, Log.

Each tab receives `app` (see app.App) and may implement
on_dat(d), on_par(), on_line(line), on_show(), and on_transport().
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
# Raspberry Pi: 5.2 V (cable loss), ILIM 5.5 A (Pi 5 max 5 A), PWM 100 kHz (CCM above 0.31 A)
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
    """Whether INA219 is readable in this sample. Newer firmware sends a per-DAT flag;
    older firmware only updates PAR ina= on GET, so stale readings could appear valid."""
    return d.ina_ok == 1 if d.ina_ok >= 0 else par.get("ina") != 0


def out_current(d, par):
    """Output current for display: INA219 (10 mohm shunt, 1 mA resolution) when available,
    otherwise ACS712 (20 A sensor, ~0.1 A noise/offset, noisy at small currents)."""
    return d.iina if ina_valid(d, par) else d.ia


class GainLab:
    """Live gain sliders for tuning: drag to send directly to board (VLOOP/ILOOP/CFF)
    and watch Vo on the chart. No reflashing, no system identification required."""
    # key, label, min, max, step, format, "oscillation risk" threshold (None = none)
    ROWS = (("kpv", "Voltage Kp", 0.2, 3.0, 0.05, "%.2f", 2.0),
            ("kpi", "Current Kp", 0.1, 1.2, 0.05, "%.2f", 0.9),
            ("kii", "Current Ki", 100, 3000, 50, "%.0f", 1500),
            ("cff", "CFF", 0.0, 1.5, 0.05, "%.2f", None),
            ("bref", "Refresh us", 50, 2000, 50, "%.0f", None),
            ("brefd", "Refresh %", 0.0, 10.0, 0.5, "%.1f", None),
            ("ton", "Ton min ns", 0, 2000, 100, "%.0f", None))
    BREF_DEFAULT = dict(bref=1000.0, brefd=3.0, ton=1000.0)   # matches firmware defaults
    SEND_DELAY_MS = 120

    def __init__(self, app, parent):
        self.app = app
        ui = self.ui = app.ui
        self.sl, self.val = {}, {}
        self.vals = dict(DEFAULT_GAINS, **self.BREF_DEFAULT)
        self._job = None
        self._pending = set()
        self._busy = True                     # avoid sending during widget initialization
        self._touched = 0.0
        ui.label(parent, "Live gains", font=ui.f_sub).pack(anchor="w")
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
            self._pending.add({"kpi": "kii", "brefd": "bref", "ton": "bref"}.get(key, key))   # sent together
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
                         "high gains: may oscillate" if risky else "sent on slide")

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
        """Follow active board values unless the user just dragged a slider."""
        if self._job is not None or time.time() - self._touched < 1.5:
            return
        got = {k: par[k] for k in self.sl if isinstance(par.get(k), float)}
        if got:
            self.set_all(got)


class MonitorTab(Tab):
    title = "Monitor"
    WINDOWS = [("30 s", 30), ("60 s", 60), ("5 min", 300)]

    def __init__(self, app, parent):
        super().__init__(app, parent)
        ui = self.ui
        self.window_s = 30
        root = ui.frame(self.frame)
        root.pack(fill="both", expand=True, padx=24, pady=(14, 14))
        right = self.head(root, "Monitor", None)
        self.btn_rec = ui.button(right, "Record CSV", app.toggle_record)
        self.btn_rec.pack(side="left", padx=(0, 8))
        ui.button(right, "Stop", lambda: app.send("OFF")).pack(side="left", padx=(0, 8))
        ui.button(right, "Start", lambda: app.send("ON"), kind="primary").pack(side="left")

        # ---- main KPI tiles
        tiles = ui.frame(root)
        tiles.pack(fill="x", pady=(14, 0))
        self.tile = {}
        specs = [("vout", "Output voltage", "V"), ("iout", "Output current", "A"), ("pout", "Output power", "W"),
                 ("vin", "Input voltage", "V"), ("duty", "PWM duty", "%"), ("state", "State", "")]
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

        # ---- charts + diagram
        stage = ui.frame(root)
        stage.pack(fill="both", expand=True, pady=(14, 0))
        stage.grid_columnconfigure(0, weight=1)
        stage.grid_rowconfigure(0, weight=1)
        charts = ui.frame(stage)
        charts.grid(row=0, column=0, sticky="nsew")
        # time window selector placed directly above the charts it controls
        span = ui.frame(charts)
        span.pack(fill="x", pady=(0, 2))
        self.win_btns = {}
        for text, sec in reversed(self.WINDOWS):
            bt = ui.button(span, text, lambda s=sec: self.set_window(s), kind="ghost", padx=8, pady=2,
                           font=ui.f_label)
            bt.pack(side="right")
            self.win_btns[sec] = bt
        ui.label(span, "Window", fg="muted", font=ui.f_label).pack(side="right", padx=(0, 6))
        xf = lambda v: "%.0f" % v
        self.p_v = Plot(charts, ui, height=190, title="Output voltage", xfmt=xf, xunit=" s")
        self.p_i = Plot(charts, ui, height=170, title="Current", xfmt=xf, xunit=" s", include_zero=True)
        self.p_d = Plot(charts, ui, height=130, title="Duty", xfmt=xf, xunit=" s", ylim=(0, 100))
        for p in (self.p_v, self.p_i, self.p_d):
            p.pack(fill="both", expand=True, pady=(0, 4))
        link_plots([self.p_v, self.p_i, self.p_d])
        self.set_window(30)

        side = ui.frame(stage, width=440)
        side.grid(row=0, column=1, sticky="ns", padx=(18, 0))
        ui.label(side, "Power stage", font=ui.f_sub).pack(anchor="w")
        self.diagram = BuckDiagram(side, ui, width=440, height=250)
        self.diagram.pack(fill="x", pady=(4, 0))
        self.diagram.animate(True)
        ui.hline(side).pack(fill="x", pady=(8, 8))
        self.gains = GainLab(app, side)
        ui.hline(side).pack(fill="x", pady=(8, 8))
        ui.label(side, "Live diagnostics", font=ui.f_sub).pack(anchor="w")
        self.diag = ui.text(side, height=7, font=ui.f_label)
        self.diag.configure(highlightthickness=0, padx=0, cursor="arrow")
        self.diag.pack(fill="x", pady=(4, 0))
        self._diag_key = None
        self.sim_box = ui.frame(side)
        self._build_sim(self.sim_box)
        self._draw_job = None

    def on_par(self):
        self.gains.sync(self.app.par)

    # ---- simulation controls (visible only when transport = sim)
    def _build_sim(self, box):
        ui = self.ui
        ui.hline(box).pack(fill="x", pady=(8, 8))
        head = ui.frame(box)
        head.pack(fill="x")
        ui.label(head, "Simulation: load and source", font=ui.f_sub).pack(side="left")
        self.sim_info = ui.label(head, "", fg="muted", font=ui.f_small)
        self.sim_info.pack(side="right")
        row = ui.frame(box)
        row.pack(fill="x", pady=(6, 0))
        for text, ohm in (("Open", 1000), ("10 ohm", 10), ("5 ohm", 5), ("3 ohm", 3), ("Short circuit", 0.2)):
            ui.button(row, text, lambda r=ohm: self.app.send("SIMLOAD %g" % r), padx=8, pady=4,
                      font=ui.f_label).pack(side="left", padx=(0, 4))
        row3 = ui.frame(box)
        row3.pack(fill="x", pady=(6, 0))
        ui.label(row3, "Load I", fg="muted", font=ui.f_label).pack(side="left", padx=(0, 6))
        for amp in (0.5, 2.5, 5.0):                  # Raspberry Pi profile: idle, busy, peak
            ui.button(row3, "%g A" % amp, lambda a=amp: self._sim_amps(a), padx=8, pady=4,
                      font=ui.f_label).pack(side="left", padx=(0, 4))
        row2 = ui.frame(box)
        row2.pack(fill="x", pady=(6, 0))
        ui.label(row2, "Vin", fg="muted", font=ui.f_label).pack(side="left", padx=(0, 6))
        for v in (9.0, 12.3, 15.0, 19.0):
            ui.button(row2, "%g V" % v, lambda x=v: self.app.send("SIMVIN %g" % x), padx=8, pady=4,
                      font=ui.f_label).pack(side="left", padx=(0, 4))

    def _sim_amps(self, amps):
        """Resistive load drawing `amps` at current VSET."""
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
        # big value = INA219 when valid; both sensors always shown side by side
        s.configure(text="%s  ·  ACS %.2f A  ·  ILIM %.2f A" % (
            "INA %.3f A" % d.iina if ina_ok else "INA offline", d.ia, d.ilim))
        v, s = self.tile["pout"]
        ui.set_role(v, "text", "%.2f" % d.pout)
        s.configure(text="INA219 %.3f V" % d.vina if ina_ok else "from Vo x ACS (INA offline)")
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
                "open" if sim.rload >= 999 else "%.2f ohm" % sim.rload, sim.vin))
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
        badge = "SIMULATION" if self.app.is_sim else ("REC" if self.app.recording else "")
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
            # height tracks wrapped display lines, not item count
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
        self.btn_rec.configure(text="Stop recording" if on else "Record CSV")


# ===================================================================== CONTROL
class KontrolTab(Tab):
    title = "Control"

    def __init__(self, app, parent):
        super().__init__(app, parent)
        ui = self.ui
        root = self.scroll_root()
        self.head(root, "Control", "All values are validated against firmware bounds before sending. "
                  "Active values are re-read from the board (GET) after each change.")
        self.fields = {}

        # ---- output
        body, _ = ui.section(root, "Output")
        row = ui.frame(body)
        row.pack(fill="x")
        ui.button(row, "ON", lambda: app.send("ON"), kind="primary", padx=22).pack(side="left", padx=(0, 6))
        ui.button(row, "OFF", lambda: app.send("OFF"), padx=22).pack(side="left", padx=(0, 6))
        ui.button(row, "CLR fault", lambda: app.send("CLR")).pack(side="left", padx=(0, 14))
        ui.label(row, "ON is rejected if a fault is active, ACS sensor is invalid, or Vin is below UVLO. "
                 "Esc anywhere = OFF.", fg="muted", font=ui.f_label).pack(side="left")

        # ---- setpoint
        body, _ = ui.section(root, "Setpoint and limits")
        grid = ui.frame(body)
        grid.pack(fill="x")
        for col, (key, label, hint) in enumerate([
                ("vset", "VSET", "0 - 12 V"), ("ilim", "ILIM", "0.1 - 6 A, AWD = ILIM + 1.5 A"),
                ("slew", "SLEW", "setpoint ramp rate"), ("freq", "FREQ", "10 - 100 kHz, OFF only")]):
            self._setting(grid, col, key, label, hint)

        body, _ = ui.section(root, "Protection and telemetry")
        grid = ui.frame(body)
        grid.pack(fill="x")
        self._setting(grid, 0, "ovp", "OVP", "3 - 13 V, 1 ms trip")
        self._setting(grid, 1, "uvlo", "UVLO", "7 - 18 V, 10 ms trip")
        self._setting(grid, 2, "wdt", "WDT", "ms idle -> OFF, 0 = disabled", raw=("WDT", "ms"))
        self._setting(grid, 3, "rate", "RATE", "DAT period, 20 - 5000 ms", raw=("RATE", "ms"))

        # ---- gains
        body, _ = ui.section(root, "Control gains", "20 kHz cascade: voltage loop outputs current reference "
                             "(clamped to ILIM for automatic CC), current loop computes duty = u / Vin. Gains "
                             "are not saved in flash: resend after reset or load a profile.")
        self.loop_inp = {}
        for title, cmd, keys in (("Voltage loop", "VLOOP", (("kpv", "Kp (A/V)"),)),
                                 ("Current loop", "ILOOP", (("kpi", "Kp (V/A)"), ("kii", "Ki (V/As)")))):
            row = ui.frame(body)
            row.pack(fill="x", pady=(0, 8))
            ui.label(row, title, width=14, anchor="w").pack(side="left")
            for key, lab in keys:
                box, e = ui.entry(row, width=9)
                box.pack(side="left", padx=(0, 6))
                self.loop_inp[key] = e
                ui.label(row, lab, fg="muted", font=ui.f_label).pack(side="left", padx=(0, 16))
            ui.button(row, "Apply", lambda c=cmd: self.apply_loop(c)).pack(side="left")
        adv = ui.frame(body)
        adv.pack(fill="x", pady=(6, 0))
        self._setting(adv, 0, "cff", "CFF", "capacitor current C dVo/dt weight, 0 - 2")
        cell = ui.frame(adv)
        cell.grid(row=0, column=1, sticky="sw", padx=(22, 0))
        ui.button(cell, "Restore defaults", self.restore_defaults).pack(anchor="w", pady=(18, 0))
        self.msg_loop = ui.dyn_label(body, "", font=ui.f_label)
        self.msg_loop.pack(anchor="w", pady=(8, 0))

        # ---- profiles
        body, _ = ui.section(root, "Profiles", "Save active settings (setpoint, limits, protection, gains) "
                             "to a JSON file and re-apply them with one click.")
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
        ui.button(row, "Apply profile", self.apply_profile, kind="primary").pack(side="left", padx=(0, 6))
        ui.button(row, "Delete", self.delete_profile).pack(side="left", padx=(0, 18))
        box, self.prof_name = ui.entry(row, width=18, justify="left")
        box.pack(side="left", padx=(0, 6))
        ui.button(row, "Save active settings", self.save_profile).pack(side="left")
        ui.button(row, "Raspberry Pi Preset", self.apply_pi_preset).pack(side="right")
        self.msg_prof = ui.dyn_label(body, "", font=ui.f_label)
        self.msg_prof.pack(anchor="w", pady=(8, 0))
        self._refresh_profiles()

        # ---- terminal
        body, _ = ui.section(root, "Terminal", "Raw commands to firmware. Up/Down for command history.")
        row = ui.frame(body)
        row.pack(fill="x")
        box, self.term = ui.entry(row, width=48, justify="left")
        box.pack(side="left", padx=(0, 6))
        self.term.bind("<Return>", lambda _e: self.term_send())
        self.term.bind("<Up>", lambda _e: self.term_hist(-1))
        self.term.bind("<Down>", lambda _e: self.term_hist(1))
        ui.button(row, "Send", self.term_send).pack(side="left", padx=(0, 6))
        for c in ("GET", "ID", "PING"):
            ui.button(row, c, lambda x=c: app.send(x), kind="ghost").pack(side="left")
        ui.button(row, "RESET board", lambda: app.send("RESET"), kind="ghost").pack(side="left")
        self.history = []
        self.hpos = 0
        self.reply = ui.dyn_label(body, "No reply yet.", font=ui.f_mono, justify="left", wraplength=880)
        self.reply.pack(anchor="w", pady=(10, 0))

    # ---- settings fields
    def _setting(self, grid, col, key, label, hint, raw=None):
        unit = raw[1] if raw else LIMITS[key][3]
        cell, row, e, info = self.field_row(grid, label, unit, hint=hint)
        cell.grid(row=0, column=col, sticky="nw", padx=(0 if col == 0 else 22, 0))
        self.ui.button(row, "Apply", lambda: self.apply(key, raw)).pack(side="left", padx=(6, 0))
        e.bind("<Return>", lambda _e: self.apply(key, raw))
        self.fields[key] = (e, info, hint)

    def apply(self, key, raw=None):
        e, info, hint = self.fields[key]
        try:
            v = float(e.get().strip().replace(",", "."))
        except ValueError:
            self.ui.set_role(info, "danger", "Not a number.")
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
            self.ui.set_role(info, "muted", "Sent: " + line)
            self.app.after(250, lambda: self.app.send("GET", quiet=True))

    def apply_loop(self, cmd):
        keys = LOOP_KEYS[cmd]
        vals = []
        for k in keys:
            try:
                v = float(self.loop_inp[k].get().strip().replace(",", "."))
            except ValueError:
                self.ui.set_role(self.msg_loop, "danger", "%s is not a number." % k.upper())
                return
            err = validate(k, v)
            if err:
                self.ui.set_role(self.msg_loop, "danger", err)
                return
            vals.append(v)
        line = " ".join([cmd] + ["%g" % v for v in vals])
        if self.app.send(line):
            self.ui.set_role(self.msg_loop, "muted", "Sent: " + line)
            self.app.after(250, lambda: self.app.send("GET", quiet=True))

    def restore_defaults(self):
        g = DEFAULT_GAINS
        self.app.send_many(["VLOOP %g" % g["kpv"], "ILOOP %g %g" % (g["kpi"], g["kii"]),
                            "CFF %g" % g["cff"], "GET"])
        self.ui.set_role(self.msg_loop, "muted", "Firmware 1.4 default gains sent.")

    def apply_pi_preset(self):
        """Settings for powering a Raspberry Pi (see docs/KONTROL.md, Raspberry Pi section)."""
        p, g = PI_PRESET, DEFAULT_GAINS
        cmds = ["OVP %g" % p["ovp"], "ILIM %g" % p["ilim"], "VSET %g" % p["vset"], "VLOOP %g" % g["kpv"],
                "ILOOP %g %g" % (g["kpi"], g["kii"]), "CFF %g" % g["cff"]]
        running = self.app.last is not None and self.app.last.state in (1, 2)
        if not running:
            cmds.append("FREQ %d" % p["freq"])
        cmds.append("GET")
        self.app.send_many(cmds)
        note = "" if not running else " FREQ unchanged because output is ON (turn OFF first for 100 kHz)."
        self.ui.set_role(self.msg_prof, "ok" if not running else "accent_ink",
                         "Raspberry Pi Preset: 5.2 V, ILIM 5.5 A, OVP 6.5 V, 100 kHz." + note)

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
            self.ui.set_role(info, "muted", "active %g  ·  %s" % (shown, hint))
        for key, e in self.loop_inp.items():
            if isinstance(par.get(key), float) and e is not focus:
                e.delete(0, "end")
                e.insert(0, "%g" % par[key])

    # ---- profiles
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
            m.add_command(label="(no profiles yet)", state="disabled")
        self.prof_menu_btn.configure(menu=m)
        if select:
            self.prof_var.set(select)
        elif self.prof_var.get() not in names:
            self.prof_var.set(names[0] if names else "Select profile")

    def save_profile(self):
        name = "".join(ch for ch in self.prof_name.get().strip() if ch.isalnum() or ch in " -_")[:40].strip()
        if not name:
            self.ui.set_role(self.msg_prof, "danger", "Enter a profile name first.")
            return
        par = self.app.par
        keys = ("vset", "ilim", "slew", "freq", "ovp", "uvlo", "kpv", "kpi", "kii", "cff")
        data = {k: par[k] for k in keys if isinstance(par.get(k), float)}
        if len(data) < 6:
            self.ui.set_role(self.msg_prof, "danger", "Parameters not yet read from board. Press GET first.")
            return
        os.makedirs(PROFILE_DIR, exist_ok=True)
        with open(os.path.join(PROFILE_DIR, name + ".json"), "w", encoding="utf-8") as fh:
            json.dump({"name": name, "created": time.strftime("%Y-%m-%d %H:%M"), "par": data}, fh, indent=2)
        self._refresh_profiles(select=name)
        self.ui.set_role(self.msg_prof, "ok", "Profile '%s' saved (%d parameters)." % (name, len(data)))

    def apply_profile(self):
        name = self.prof_var.get()
        path = os.path.join(PROFILE_DIR, name + ".json")
        try:
            with open(path, encoding="utf-8") as fh:
                p = json.load(fh)["par"]
        except (OSError, ValueError, KeyError):
            self.ui.set_role(self.msg_prof, "danger", "Unable to read profile.")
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
        self.ui.set_role(self.msg_prof, "ok", "Profile '%s' applied: %d commands." % (name, len(cmds) - 1))

    def delete_profile(self):
        name = self.prof_var.get()
        path = os.path.join(PROFILE_DIR, name + ".json")
        if os.path.exists(path):
            os.remove(path)
            self._refresh_profiles()
            self.ui.set_role(self.msg_prof, "muted", "Profile '%s' deleted." % name)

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
        self.head(root, "Scope", "20 kHz firmware capture buffer: step response tests, fault blackbox "
                  "(~100 ms pre-trigger), or manual trigger. 1024-sample trace is streamed after completion.")

        ctl = ui.frame(root)
        ctl.pack(fill="x", pady=(12, 0))
        c1, r1, self.e_target, self.i_target = self.field_row(ctl, "Step target", "V", width=7,
                                                              hint="max %.1f V from VSET" % STEP_MAX)
        c1.pack(side="left", padx=(0, 18))
        self.e_target.bind("<Return>", lambda _e: self.run_step())
        cw = ui.frame(ctl)
        cw.pack(side="left", padx=(0, 18), anchor="n")
        ui.label(cw, "Capture window", fg="muted", font=ui.f_label).pack(anchor="w")
        rw = ui.frame(cw)
        rw.pack(anchor="w", pady=(3, 0))
        self.div_btns = {}
        for d, txt in self.DIVS:
            b = ui.button(rw, txt, lambda x=d: self.set_div(x), kind="ghost", padx=8, pady=5)
            b.pack(side="left")
            self.div_btns[d] = b
        cp = ui.frame(ctl)
        cp.pack(side="left", padx=(0, 18), anchor="n")
        ui.label(cp, "Pre-trigger", fg="muted", font=ui.f_label).pack(anchor="w")
        rp = ui.frame(cp)
        rp.pack(anchor="w", pady=(3, 0))
        self.pre_btns = {}
        for pf, txt in self.PRES:
            b = ui.button(rp, txt, lambda x=pf: self.set_pre(x), kind="ghost", padx=8, pady=5)
            b.pack(side="left")
            self.pre_btns[pf] = b
        act = ui.frame(ctl)
        act.pack(side="right", anchor="s")
        self.btn_step = ui.button(act, "Run step test", self.run_step, kind="primary")
        self.btn_step.pack(side="left", padx=(0, 6))
        ui.button(act, "Manual trigger", self.run_manual).pack(side="left", padx=(0, 6))
        ui.button(act, "Fetch capture", self.dump).pack(side="left")
        self.set_div(20)
        self.set_pre(0.125)

        bar = ui.frame(root)
        bar.pack(fill="x", pady=(10, 0))
        self.dot = StatusMark(bar, ui)
        self.dot.pack(side="left", padx=(0, 4))
        self.status = ui.dyn_label(bar, "Ready. Turn output ON, enter target, then run step test.",
                                   font=ui.f_body)
        self.status.pack(side="left")
        for text, cmd in (("Save CSV", self.save_csv), ("Open CSV", self.load_csv),
                          ("Export PNG", self.export_png), ("Set reference", self.set_ref),
                          ("Clear reference", self.clear_ref)):
            ui.button(bar, text, cmd, kind="ghost", padx=8, pady=4, font=ui.f_label).pack(side="right")
        cb = tk.Checkbutton(bar, text="Auto-fetch fault capture", variable=self.auto_fault, bd=0,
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
        self.p_v = Plot(plots, ui, height=220, title="Output voltage", xfmt=xf, xunit=" ms",
                        empty="No capture yet")
        self.p_i = Plot(plots, ui, height=170, title="Current", xfmt=xf, xunit=" ms", include_zero=True,
                        empty=" ")
        self.p_d = Plot(plots, ui, height=130, title="Duty", xfmt=xf, xunit=" ms", ylim=(0, 100), empty=" ")
        for p in (self.p_v, self.p_i, self.p_d):
            p.pack(fill="both", expand=True, pady=(0, 4))
        link_plots([self.p_v, self.p_i, self.p_d])
        side = ui.frame(stage, width=330)
        side.grid(row=0, column=1, sticky="ns", padx=(18, 0))
        side.grid_propagate(False)
        side.pack_propagate(False)
        self.side_title = ui.label(side, "Results", font=ui.f_h2)
        self.side_title.pack(anchor="w")
        self.side_sub = ui.label(side, "", fg="muted", font=ui.f_small, justify="left", wraplength=320)
        self.side_sub.pack(anchor="w", pady=(2, 8))
        self.table = ui.frame(side)
        self.table.pack(fill="x")
        self.notes = ui.text(side, height=10, font=ui.f_label)
        self.notes.configure(highlightthickness=0, padx=0)
        self.notes.pack(fill="both", expand=True, pady=(8, 0))
        self._tick()

    # ---- options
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

    # ---- step test sequence
    def _ident_busy(self):
        ident = self.app.tabs.get("ident")
        if ident is not None and ident.busy:
            self.say("Identification is using the recorder; wait or press Stop on the Ident tab.", "warn", "warn")
            return True
        return False

    def run_step(self):
        last = self.app.last
        if self._ident_busy():
            return
        if self.phase:
            self.say("A capture is already in progress.", "warn", "warn")
            return
        if last is None or last.state != 2:
            self.say("Output must be RUN (press Start) before step test.", "danger", "danger")
            return
        try:
            v = float(self.e_target.get().strip().replace(",", "."))
        except ValueError:
            self.say("Step target is not a number.", "danger", "danger")
            return
        if abs(v - last.vset) > STEP_MAX:
            self.say("Step %.2f V exceeds limit %.1f V." % (abs(v - last.vset), STEP_MAX), "danger", "danger")
            return
        if abs(v - last.vset) < 0.1:
            self.say("Target matches current setpoint (%.2f V)." % last.vset, "danger", "danger")
            return
        self.step_from = last.vset
        self.step_to = v
        pre_n = int(CAP_N * self.pre)
        self.app.send("CAP ARM %d %d" % (self.div, pre_n))
        self.phase = "arm"
        # fill pre-trigger buffer first, then send STEP
        self.deadline = time.time() + pre_n * self.div / CTRL_HZ + 0.15
        self.say("Filling pre-trigger buffer...", "text", "accent_ink")

    def run_manual(self):
        if self.phase or self._ident_busy():
            return
        pre_n = int(CAP_N * self.pre)
        self.app.send("CAP ARM %d %d" % (self.div, pre_n))
        self.phase = "manual"
        self.deadline = time.time() + pre_n * self.div / CTRL_HZ + 0.15
        self.say("Filling pre-trigger buffer for manual trigger...", "text", "accent_ink")

    def dump(self):
        if self.phase in ("dump",):
            return
        ident = self.app.tabs.get("ident")
        if ident is not None and ident.wants_cap:
            return
        self.app.send("CAP DUMP")
        self.phase = "dump"
        self.deadline = time.time() + 30
        self.say("Requesting capture...", "text", "accent_ink")

    def _tick(self):
        now = time.time()
        if self.phase == "arm" and now >= self.deadline:
            self.app.send("STEP %g" % self.step_to)
            self.phase = "wait"
            self.deadline = now + CAP_N * self.div / CTRL_HZ + 3
            self.say("Step %.2f -> %.2f V, capturing %.2f s..." % (self.step_from, self.step_to,
                                                                 CAP_N * self.div / CTRL_HZ), "text", "accent_ink")
        elif self.phase == "manual" and now >= self.deadline:
            self.app.send("CAP TRIG")
            self.phase = "wait"
            self.deadline = now + CAP_N * self.div / CTRL_HZ + 3
            self.say("Manually triggered, capturing...", "text", "accent_ink")
        elif self.phase == "dump" and self.asm.active:
            self.say("Receiving capture %d %%" % (self.asm.progress * 100), "text", "accent_ink")
        if self.phase in ("wait", "dump") and now > self.deadline:
            self.phase = None
            self.say("Timed out waiting for recorder. Check connection, then press Fetch capture.", "danger", "danger")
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
                self.say("Fault blackbox ready. Press Fetch capture.", "warn", "warn")
            return
        if self.phase in ("arm", "wait", "manual", "dump") and line.startswith("ERR"):
            if line.startswith(("ERR NOT_RUN", "ERR STEP_TOO_BIG", "ERR RANGE", "ERR BUSY", "ERR CAP_NOT_READY",
                                "ERR NOT_ARMED")):
                self.phase = None
                self.say("Rejected by firmware: " + line, "danger", "danger")

    def _autosave_fault(self, cap):
        """Auto-save fault capture to gui/captures/ (CSV + latest_fault.txt with summary,
        trip info, PAR) so logs never have to be copied manually after a fault."""
        try:
            os.makedirs(CAPTURE_DIR, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            csv_path = os.path.join(CAPTURE_DIR, "fault_%s.csv" % stamp)
            analysis.save_capture_csv(cap, csv_path)
            par = self.app.par
            keys = ("vset", "ilim", "slew", "freq", "ovp", "uvlo", "kpv", "kpi", "kii", "cff", "acszero",
                    "vooff", "gvo", "gvi", "gia", "isr", "isravg", "miss", "awd", "hod", "bref", "brefd", "ton")
            lines = ["Fault %s at %s" % (cap.header.get("fault", "?"), stamp), "",
                     "PAR: " + ", ".join("%s=%s" % (k, par[k]) for k in keys if k in par), ""]
            if self.app.trip:
                lines += ["TRIP: " + ", ".join("%s=%s" % kv for kv in self.app.trip.items()), ""]
            hist = list(self.app.hist)[-15:]
            if hist:
                lines += ["Recent telemetry (every ~RATE ms; blackbox does not record Vin):",
                          "  t_ms     state fault  vin    vout   ia    ina    duty"]
                for h in hist:
                    lines.append("  %-8d %-5d %-5d %-6.2f %-6.3f %-5.2f %-6.3f %.1f" % (
                        h.t, h.state, h.fault, h.vin, h.vout, h.ia, h.iina, h.duty))
                lines.append("")
            lines += analysis.blackbox_summary(cap) + ["", "CSV: " + os.path.basename(csv_path)]
            with open(os.path.join(CAPTURE_DIR, "latest_fault.txt"), "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            self.say("Fault %s capture received and saved to gui/captures/." % cap.header.get("fault", "?"),
                     "warn", "warn")
        except OSError as e:
            self.say("Fault capture received, save failed: %s" % e, "warn", "warn")

    # ---- display
    def show(self, cap):
        self.cap = cap
        t = cap.t_ms
        vr = [v if v > 0 else None for v in cap.vr]
        sv = [dict(label="Setpoint", role="muted", ys=vr, unit="V", dash=(5, 4), width=1)]
        if self.ref is not None and len(self.ref):
            sv.append(dict(label="Reference", role="s3", ys=self._ref_on(t, self.ref), unit="V", width=2))
        sv.append(dict(label="Vo", role="s1", ys=cap.vo, unit="V"))
        for p in (self.p_v, self.p_i, self.p_d):
            p.marks = [(0.0, "trigger")]
        self.p_v.set_data(t, sv)
        self.p_i.set_data(t, [dict(label="Peak per tick", role="s2", ys=cap.ipk, unit="A", width=1),
                              dict(label="Average", role="s1", ys=cap.ia, unit="A")])
        self.p_d.set_data(t, [dict(label="Duty", role="s1", ys=[d * 100 for d in cap.duty], unit="%")])
        for w in self.table.winfo_children():
            w.destroy()
        h = cap.header
        self.side_sub.configure(text="%s  ·  %s  ·  %d samples @ %.0f Hz\nKpv %s  Kpi %s  Kii %s  ·  ILIM %s A  ·  PWM %s kHz" % (
            cap.label, cap.reason, len(cap), cap.hz, h.get("kpv", "?"), h.get("kpi", "?"), h.get("kii", "?"),
            h.get("ilim", "?"),
            "%g" % (h["freq"] / 1000) if isinstance(h.get("freq"), float) else "?"))
        self.notes.configure(state="normal")
        self.notes.delete("1.0", "end")
        if cap.reason == "FAULT":
            self.side_title.configure(text="Fault blackbox")
            for line in analysis.blackbox_summary(cap):
                self.notes.insert("end", line + "\n\n", "muted")
            self.say("Fault %s capture received." % h.get("fault", "?"), "warn", "warn")
        else:
            m = analysis.step_metrics(cap)
            if m is None:
                self.side_title.configure(text="Capture")
                self.notes.insert("end", "No clear step in this capture.\n", "muted")
            else:
                self.side_title.configure(text="Step response")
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
                        self.notes.insert("end", "\nReference (%s): rise %s, overshoot %.1f %%, settling %s.\n" % (
                            self.ref.label, "%.2f ms" % mr.rise_ms if mr.rise_ms else "--", mr.overshoot_pct,
                            "%.1f ms" % mr.settling_ms if mr.settling_ms is not None else "--"), "muted")
            if hasattr(self, "step_to") and cap.reason == "STEP":
                self.e_target.delete(0, "end")
                self.e_target.insert(0, "%g" % self.step_from)     # ready for return step
            self.say("Capture %s received, %d samples." % (cap.reason, len(cap)), "ok", "ok")
        self.notes.configure(state="disabled")

    @staticmethod
    def _interpret(m):
        out = []
        if m.duty_sat:
            out.append("Duty hit 90 % limit: response is Vin-limited rather than gain-limited.")
        if m.overshoot_pct > 20:
            out.append("High overshoot: reduce voltage loop Kp (VLOOP) or current loop Ki.")
        elif m.overshoot_pct < 1 and m.rise_ms and m.rise_ms > 20:
            out.append("Slow response with no overshoot: voltage loop Kp (VLOOP) can be increased.")
        if m.settling_ms is None:
            out.append("Not settled by end of window: increase capture window.")
        if abs(m.ess_mv) > 30:
            out.append("Steady-state error > 30 mV: check calibration or CC mode.")
        if m.v_target > m.v0 and m.rise_ms and m.rise_ms > 2:
            out.append("On upward steps, capacitor charging current is limited by ILIM; SLEW does not apply to STEP.")
        return ("\n".join(out) + "\n") if out else "Clean step response.\n"

    @staticmethod
    def _ref_on(t, ref):
        """Resample reference Vo onto current capture's time axis (linear interp,
        None outside bounds), since window lengths and sample rates may differ."""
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
        self.say("Capture %s set as reference." % self.cap.label, "muted", "muted")

    def clear_ref(self):
        self.ref = None
        if self.cap is not None:
            self.show(self.cap)

    def save_csv(self):
        if self.cap is None:
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile="capture_%s_%s.csv" % (self.cap.reason.lower(),
                                                                               time.strftime("%Y%m%d_%H%M%S")))
        if path:
            analysis.save_capture_csv(self.cap, path)
            self.say("Saved: " + os.path.basename(path), "ok", "ok")

    def load_csv(self):
        path = filedialog.askopenfilename(filetypes=[("CSV", "*.csv")])
        if path:
            try:
                cap = analysis.load_capture_csv(path)
            except (OSError, ValueError, IndexError) as e:
                self.say("Failed to read CSV: %s" % e, "danger", "danger")
                return
            cap.label = os.path.basename(path)
            self.show(cap)

    def export_png(self):
        if self.cap is None:
            return
        path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG", "*.png")],
                                            initialfile="capture_%s.png" % time.strftime("%Y%m%d_%H%M%S"))
        if not path:
            return
        try:
            from .report import capture_figure
            capture_figure(self.cap, path, ref=self.ref)
            self.say("Image saved: " + os.path.basename(path), "ok", "ok")
        except Exception as e:                         # e.g. matplotlib not installed
            self.say("Export failed: %s" % e, "danger", "danger")


# ================================================================= CALIBRATION
class KalibrasiTab(Tab):
    title = "Calibration"

    STEPS = [
        ("zero", "Zero ACS712 current", "ZERO",
         "Output OFF, zero load current. Firmware averages the ACS ADC and stores the 0 A zero point."),
        ("voz", "Output voltage offset", "CAL VOZ",
         "Output ON at low VSET (e.g. 1 V). Reference: multimeter at output terminals, or leave blank for "
         "INA219. Must be below 2 V."),
        ("vo", "Output voltage gain", "CAL VO",
         "Output ON at operating voltage (5 - 10 V). Multimeter reference or blank for INA219. Run after offset."),
        ("vi", "Input voltage gain", "CAL VI",
         "Measure Vin with a multimeter and enter its value (required, minimum 3 V)."),
        ("ia", "Current gain", "CAL IA",
         "Output ON under load, current above 0.3 A. Ammeter reference or blank for INA219."),
    ]

    def __init__(self, app, parent):
        super().__init__(app, parent)
        ui = self.ui
        root = self.scroll_root()
        self.head(root, "Calibration", "Follow the dependency order below: offsets first, then gains. "
                  "Preconditions for each step are checked live from telemetry. Results are lost on board reset "
                  "(not persisted to flash): copy the values at the bottom.")
        self.rows = {}
        self.btns = {}
        for i, (key, title, cmd, desc) in enumerate(self.STEPS):
            body, head = ui.section(root, "%d.  %s" % (i + 1, title), desc, pady=(16, 0))
            ui.label(head, cmd, fg="muted", font=ui.f_mono).pack(side="right")
            row = ui.frame(body)
            row.pack(fill="x")
            cond_dot = StatusMark(row, ui)
            cond_dot.pack(side="left", padx=(0, 4))
            cond = ui.dyn_label(row, "Waiting for telemetry", font=ui.f_body, width=48, anchor="w")
            cond.pack(side="left")
            e = None
            if key != "zero":
                ui.label(row, "Ref", fg="muted", font=ui.f_label).pack(side="left", padx=(12, 6))
                box, e = ui.entry(row, width=8)
                box.pack(side="left")
                ui.label(row, "A" if key == "ia" else "V", fg="muted", font=ui.f_label).pack(side="left",
                                                                                          padx=(4, 10))
            btn = ui.button(row, "Run", lambda k=key: self.run(k))
            btn.pack(side="left", padx=(8, 0))
            if key == "voz":
                ui.button(row, "VSET 1 V then ON", lambda: app.send_many(["VSET 1", "ON"]), kind="ghost").pack(
                    side="left", padx=(6, 0))
            res = ui.dyn_label(body, "", font=ui.f_label)
            res.pack(anchor="w", pady=(6, 0))
            self.rows[key] = (cond_dot, cond, e, res, cmd)
            self.btns[key] = btn
        body, _ = ui.section(root, "Active board values")
        grid = ui.frame(body)
        grid.pack(fill="x")
        self.par_view = {}
        for i, (key, title, fmt) in enumerate([("acszero", "ACS zero (count)", "%.1f"),
                                               ("vooff", "Vo offset (count)", "%.1f"),
                                               ("gvo", "Vo gain", "%.4f"), ("gvi", "Vin gain", "%.4f"),
                                               ("gia", "Current gain", "%.4f"), ("acsdiv", "ACS divider", "%.3f")]):
            grid.grid_columnconfigure(i, weight=1)
            cell = ui.frame(grid)
            cell.grid(row=0, column=i, sticky="w")
            ui.label(cell, title, fg="muted", font=ui.f_label).pack(anchor="w")
            v = ui.label(cell, "--", font=ui.f_num)
            v.pack(anchor="w")
            self.par_view[key] = (v, fmt)
        row = ui.frame(body)
        row.pack(fill="x", pady=(10, 0))
        ui.button(row, "Re-read (GET)", lambda: app.send("GET")).pack(side="left", padx=(0, 6))
        ui.button(row, "Copy values", self.copy_cmds, kind="ghost").pack(side="left")
        self.msg = ui.dyn_label(row, "", font=ui.f_label)
        self.msg.pack(side="left", padx=(12, 0))
        self.pending = None

    def _cond(self, key, d):
        """(ok, text) precondition status against latest telemetry."""
        if d is None:
            return False, "Waiting for telemetry"
        ina = self.app.par.get("ina") != 0
        if key == "zero":
            if d.state != 0:
                return False, "Output must be OFF (currently %s)" % d.state_name
            return abs(d.ia) < 0.5, "OFF, ACS reads %.3f A" % d.ia
        if key == "voz":
            if d.state != 2:
                return False, "Turn output ON with VSET < 2 V"
            return d.vout < 2.0, "Vo %.3f V  ·  INA %.3f V" % (d.vout, d.vina)
        if key == "vo":
            if d.state != 2:
                return False, "Turn output ON (Vo > 1 V)"
            return d.vout > 1.0, "Vo %.3f V  ·  INA %.3f V%s" % (d.vout, d.vina, "" if ina else "  ·  enter ref")
        if key == "vi":
            return d.vin > 3.0, "Vin reads %.2f V  ·  reference required" % d.vin
        if key == "ia":
            if d.state != 2:
                return False, "Turn output ON with load > 0.3 A"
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
                self.ui.set_role(res, "danger", "Reference is not a number.")
                return
            line = "%s %g" % (cmd, v)
        elif key == "vi":
            self.ui.set_role(res, "danger", "Enter multimeter-measured Vin.")
            return
        if self.app.send(line):
            self.pending = key
            self.ui.set_role(res, "muted", "Sent: " + line)

    def on_line(self, line):
        if self.pending and (line.startswith("OK ZERO") or line.startswith("OK CAL_") or line.startswith("ERR")):
            res = self.rows[self.pending][3]
            hint = {"ERR NOT_IDLE": "output must be OFF", "ERR NEED_V>1": "Vo and reference must be > 1 V",
                    "ERR NEED_V<2": "reference must be 0 - 2 V", "ERR ADC_CLIP": "ADC clipped at 0, raise VSET slightly",
                    "ERR NEED_V>3": "Vin and reference must be > 3 V", "ERR NEED_I>0.3": "current and reference must be > 0.3 A",
                    "ERR SENSOR": "ACS sensor invalid"}.get(line, "")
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
            self.ui.set_role(self.msg, "danger", "No PAR data yet.")
            return
        txt = "gvo=%.4f gvi=%.4f gia=%.4f vooff=%.1f acszero=%.1f" % (
            par["gvo"], par["gvi"], par["gia"], par.get("vooff", 0.0), par.get("acszero", 0.0))
        self.app.clipboard_clear()
        self.app.clipboard_append(txt)
        self.ui.set_role(self.msg, "ok", "Copied: " + txt)

    def on_show(self):
        self.on_dat(self.app.last)


# ========================================================================= LOG
class LogTab(Tab):
    title = "Log"
    FILTERS = [("all", "All"), ("evt", "Event"), ("reply", "Reply"), ("tx", "Sent"), ("err", "Error")]

    def __init__(self, app, parent):
        super().__init__(app, parent)
        ui = self.ui
        root = ui.frame(self.frame)
        root.pack(fill="both", expand=True, padx=24, pady=(14, 14))
        right = self.head(root, "Log", "Events, replies, and commands. DAT lines are not logged here "
                          "(use Record CSV in Monitor).")
        ui.button(right, "Save log", self.save, kind="ghost").pack(side="left", padx=(0, 6))
        ui.button(right, "Clear", self.clear, kind="ghost").pack(side="left")
        body, _ = ui.section(root, "Fault history", pady=(14, 0))
        self.faults = ui.text(body, height=4, font=ui.f_mono)
        self.faults.pack(fill="x")
        self.faults.insert("end", "No faults in this session yet.\n", "muted")
        self.faults.configure(state="disabled")
        self.n_faults = 0
        body, head = ui.section(root, "Messages", pady=(14, 0))
        body.master.pack_configure(fill="both", expand=True)
        self.filter = "all"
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
        self.set_filter("all")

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
        return f == "all" or f == kind or (f == "err" and tag == "err")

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
        path = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text", "*.txt")],
                                            initialfile="log_buck_%s.txt" % time.strftime("%Y%m%d_%H%M%S"))
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                for stamp, text, tag, kind in self.entries:
                    fh.write("%s  %s\n" % (stamp, text))


# ============================================================== IDENTIFICATION
from .ident import make_tab as _make_ident_tab  # noqa: E402

IdentTab = _make_ident_tab(Tab, CAPTURE_DIR)
