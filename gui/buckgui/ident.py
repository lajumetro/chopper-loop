"""System identification: automated setpoint STEP sequence, averaged step response,
transfer-function fit (FOPDT and second order + dead time), and theory comparison.

Uses only existing firmware commands (CAP ARM, STEP, CAP DUMP), so no reflashing.
Pure Python (no numpy/scipy) so the GUI keeps its dependency set.

Theory (closed loop Vref -> Vo, CV mode, Kcf = 1, current loop ~ first order tau_i = L/Kpi):
    Vo/Vref = Kpv / (tau_i C s^2 + (C + tau_i/R) s + Kpv)
"""
from __future__ import annotations

import csv
import json
import math
import os
import time
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import filedialog

from . import analysis
from .protocol import CAP_N, CTRL_HZ, DMAX, STEP_MAX, CaptureAssembler
from .widgets import FONT, Plot, StatusMark, link_plots

L_OUT = 47e-6           # H, must match firmware L_OUT
C_OUT = 220e-6          # F, must match firmware C_OUT
# STEP lands ~1 tick before sample 0 and the ADC/compute path delays the response ~1 tick,
# so relative to the capture index the ideal theory curve starts at t = 0.
THEORY_DELAY = 0.0


# ============================================================ math helpers
def _mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def step_fopdt(p, t):
    """p = (K, tau, theta). Unit step response of K e^{-theta s}/(tau s + 1)."""
    k, tau, th = p
    return [0.0 if x <= th else k * (1.0 - math.exp(-(x - th) / tau)) for x in t]


def step_sopdt(p, t):
    """p = (K, wn, zeta, theta). Unit step of K wn^2/(s^2 + 2 zeta wn s + wn^2) e^{-theta s}."""
    k, wn, z, th = p
    out = []
    if z < 1.0 - 1e-6:
        wd = wn * math.sqrt(1.0 - z * z)
        c = z / math.sqrt(1.0 - z * z)
        for x in t:
            u = x - th
            out.append(0.0 if u <= 0 else k * (1.0 - math.exp(-z * wn * u) * (math.cos(wd * u) + c * math.sin(wd * u))))
    elif z > 1.0 + 1e-6:
        r = math.sqrt(z * z - 1.0)
        a, b = wn * (z - r), wn * (z + r)          # pole magnitudes, a < b
        for x in t:
            u = x - th
            out.append(0.0 if u <= 0 else k * (1.0 - (b * math.exp(-a * u) - a * math.exp(-b * u)) / (b - a)))
    else:
        for x in t:
            u = x - th
            out.append(0.0 if u <= 0 else k * (1.0 - math.exp(-wn * u) * (1.0 + wn * u)))
    return out


def impulse_so(wn, z, u):
    """Impulse response of wn^2/(s^2 + 2 z wn s + wn^2) at time u >= 0."""
    if z < 1.0 - 1e-6:
        wd = wn * math.sqrt(1.0 - z * z)
        return wn / math.sqrt(1.0 - z * z) * math.exp(-z * wn * u) * math.sin(wd * u)
    if z > 1.0 + 1e-6:
        r = math.sqrt(z * z - 1.0)
        a, b = wn * (z - r), wn * (z + r)
        return a * b / (b - a) * (math.exp(-a * u) - math.exp(-b * u))
    return wn * wn * u * math.exp(-wn * u)


def step_sozero(p, t):
    """p = (K, wn, zeta, tz, theta). Unit step of K (tz s + 1) wn^2/(s^2 + 2 zeta wn s + wn^2) e^{-theta s}.
    The zero models the output capacitor ESR (Vo measured = Vc + ESR iC)."""
    k, wn, z, tz, th = p
    base = step_sopdt((1.0, wn, z, th), t)
    return [0.0 if x <= th else k * (b + tz * impulse_so(wn, z, x - th)) for x, b in zip(t, base)]


def bandwidth_sopdt(wn, z):
    """-3 dB frequency (rad/s) of wn^2/(s^2 + 2 z wn s + wn^2); dead time does not change magnitude."""
    z2 = z * z
    return wn * math.sqrt(1.0 - 2.0 * z2 + math.sqrt(4.0 * z2 * z2 - 4.0 * z2 + 2.0))


def nelder_mead(f, x0, step, iters=1500, tol=1e-12):
    n = len(x0)
    pts = [list(x0)]
    for i in range(n):
        x = list(x0)
        x[i] += step[i]
        pts.append(x)
    vals = [f(x) for x in pts]
    for _ in range(iters):
        order = sorted(range(n + 1), key=lambda i: vals[i])
        pts = [pts[i] for i in order]
        vals = [vals[i] for i in order]
        if abs(vals[-1] - vals[0]) <= tol * (abs(vals[0]) + tol):
            break
        cen = [sum(p[j] for p in pts[:-1]) / n for j in range(n)]
        xr = [cen[j] + (cen[j] - pts[-1][j]) for j in range(n)]
        fr = f(xr)
        if fr < vals[0]:
            xe = [cen[j] + 2.0 * (cen[j] - pts[-1][j]) for j in range(n)]
            fe = f(xe)
            pts[-1], vals[-1] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = xr, fr
        else:
            xc = [cen[j] + 0.5 * (pts[-1][j] - cen[j]) for j in range(n)]
            fc = f(xc)
            if fc < vals[-1]:
                pts[-1], vals[-1] = xc, fc
            else:
                for i in range(1, n + 1):
                    pts[i] = [pts[0][j] + 0.5 * (pts[i][j] - pts[0][j]) for j in range(n)]
                    vals[i] = f(pts[i])
    i = min(range(n + 1), key=lambda i: vals[i])
    return pts[i], vals[i]


def fit_percent(y, yh):
    """NRMSE fit like MATLAB compare(): 100 % = perfect, 0 % = no better than the mean."""
    m = _mean(y)
    den = math.sqrt(sum((a - m) ** 2 for a in y))
    num = math.sqrt(sum((a - b) ** 2 for a, b in zip(y, yh)))
    return 100.0 * (1.0 - num / den) if den > 0 else float("nan")


# ============================================================ data handling
@dataclass
class StepRec:
    t: list                 # s, from trigger
    y: list                 # normalized (vo - v0) / (r1 - r0)
    v0: float
    r0: float
    r1: float
    hz: float
    saturated: bool
    i_peak: float
    cap: object = None
    name: str = ""

    @property
    def dr(self):
        return self.r1 - self.r0


def normalize(cap, name=""):
    pre = [i for i, k in enumerate(cap.k) if k < 0]
    post = [i for i, k in enumerate(cap.k) if k >= 0]
    if len(pre) < 10 or len(post) < 50:
        return None
    v0 = _mean([cap.vo[i] for i in pre[-min(len(pre), 100):]])
    r0 = _mean([cap.vr[i] for i in pre[-min(len(pre), 20):]])
    r1 = sorted(cap.vr[i] for i in post[:9])[4]
    dr = r1 - r0
    if abs(dr) < 0.05:
        return None
    hz = cap.hz
    t = [cap.k[i] / hz for i in post]
    y = [(cap.vo[i] - v0) / dr for i in post]
    sat = any(cap.duty[i] >= DMAX - 1e-3 or cap.duty[i] <= 1e-4 for i in post)
    return StepRec(t, y, v0, r0, r1, hz, sat, max(cap.ipk[i] for i in post), cap, name)


@dataclass
class IdentResult:
    t: list
    y: list
    n_used: int
    n_total: int
    fo: tuple               # (K, tau, theta)
    fo_fit: float
    so: tuple               # (K, wn, zeta, theta)
    so_fit: float
    th: tuple | None        # (K, wn, zeta, theta) theory
    th_fit: float | None
    cond: dict = field(default_factory=dict)
    sz: tuple | None = None   # (K, wn, zeta, tz, theta) order 2 + zero
    sz_fit: float | None = None

    def lines(self):
        K, tau, th1 = self.fo
        K2, wn, z, th2 = self.so
        bw = bandwidth_sopdt(wn, z)
        out = []
        if self.sz is not None:
            K3, w3, z3, tz, th3 = self.sz
            out += ["Order 2 + zero + dead time (fit %.1f %%):" % self.sz_fit,
                    "  G(s) = %.3f * %.4g * (%.4g s + 1) / (s^2 + %.4g s + %.4g) * exp(-T s)" % (
                        K3, w3 * w3, tz, 2 * z3 * w3, w3 * w3),
                    "  wn = %.0f rad/s (%.0f Hz), zeta = %.2f, zero at %.0f Hz, T = %.0f us" % (
                        w3, w3 / 2 / math.pi, z3, (1 / abs(tz) / 2 / math.pi) if tz else float("inf"),
                        th3 * 1e6),
                    ""]
        out += [
            "Second order + dead time (fit %.1f %%):" % self.so_fit,
            "  G(s) = %.3f * %.4g / (s^2 + %.4g s + %.4g) * exp(-T s)" % (K2, wn * wn, 2 * z * wn, wn * wn),
            "  wn = %.0f rad/s (%.0f Hz), zeta = %.2f, T = %.0f us" % (wn, wn / 2 / math.pi, z, th2 * 1e6),
            "  -3 dB bandwidth %.0f Hz" % (bw / 2 / math.pi),
            "",
            "First order + dead time (fit %.1f %%):" % self.fo_fit,
            "  G(s) = %.3f / (%.4g s + 1) * exp(-T s)" % (K, tau),
            "  tau = %.0f us, T = %.0f us, -3 dB bandwidth %.0f Hz" % (tau * 1e6, th1 * 1e6, 1 / tau / 2 / math.pi),
        ]
        if self.th is not None:
            _, wt, zt, tt = self.th
            c = self.cond
            out += ["",
                    "Theory (Kpv %.2f, Kpi %.2f, L %.0f uH, C %.0f uF, R %.2f ohm, delay %.0f us), fit %.1f %%:" % (
                        c.get("kpv", float("nan")), c.get("kpi", float("nan")), L_OUT * 1e6, C_OUT * 1e6,
                        c.get("r_load", float("nan")), tt * 1e6, self.th_fit),
                    "  wn = %.0f rad/s (%.0f Hz), zeta = %.2f" % (wt, wt / 2 / math.pi, zt)]
        out += ["", "Averaged %d of %d steps, fitted over the first %.1f ms. T is dead time relative to capture sample 0; a negative T "
                "means the step was applied up to 2 ticks before sample 0 (STEP runs inside the ISR)." % (
                    self.n_used, self.n_total, self.cond.get("fit_window_ms", float("nan")))]
        return out


def theory_params(kpv, kpi, r_load):
    """(wn, zeta) of Kpv / (tau_i C s^2 + (C + tau_i/R) s + Kpv)."""
    tau_i = L_OUT / kpi
    a2 = tau_i * C_OUT / kpv
    a1 = (C_OUT + tau_i / r_load) / kpv
    wn = 1.0 / math.sqrt(a2)
    return wn, a1 * wn / 2.0


def identify(recs, cond=None):
    cond = dict(cond or {})
    good = [r for r in recs if r is not None and not r.saturated]
    if not good:
        return None
    hz = good[0].hz
    good = [r for r in good if r.hz == hz]
    n = min(len(r.t) for r in good)
    t = good[0].t[:n]
    y = [_mean([r.y[i] for r in good]) for i in range(n)]

    tail = y[-max(5, n // 5):]
    k0 = _mean(tail)
    dt = 1.0 / hz

    def first(level):
        for x, v in zip(t, y):
            if v >= level * k0:
                return x
        return t[-1]

    th0 = first(0.1) - 0.5 * dt
    tau0 = max(first(0.632) - th0, dt)

    # Fit only the transient: max(12 tau, 5 ms), so the flat noisy tail does not dominate fit %.
    t_end = min(t[-1], max(12.0 * (tau0 + max(th0, 0.0)), 5e-3))
    m = sum(1 for x in t if x <= t_end)
    if m >= 20:
        t, y = t[:m], y[:m]

    def sse(model, p):
        yh = model(p, t)
        return sum((a - b) ** 2 for a, b in zip(y, yh))

    w_lo, w_hi = 2 * math.pi * 5.0, math.pi * hz          # 5 Hz .. Nyquist
    th_hi = 0.2 * t[-1]
    clip = lambda v, lo, hi: lo if v < lo else hi if v > hi else v
    wn_of = lambda q: clip(math.exp(q), w_lo, w_hi)
    z_of = lambda q: clip(math.exp(q), 0.05, 10.0)
    # STEP is applied inside the ISR before sample 0 is recorded, so the effective step instant may
    # precede sample 0 by up to ~1 tick: allow dead time down to -2 samples.
    th_of = lambda q: clip(q, -2.0 * dt, th_hi)

    # FOPDT: (K, ln tau, theta)
    f1 = lambda q: sse(step_fopdt, (q[0], clip(math.exp(q[1]), 0.2 * dt, 10 * t[-1]), th_of(q[2])))
    q1, _ = nelder_mead(f1, [k0, math.log(tau0), th0], [0.05 * abs(k0) + 0.01, 0.5, 2 * dt])
    fo = (q1[0], clip(math.exp(q1[1]), 0.2 * dt, 10 * t[-1]), th_of(q1[2]))
    fo_fit = fit_percent(y, step_fopdt(fo, t))

    # SOPDT: (K, ln wn, ln zeta, theta), several starts
    best = None
    for z0 in (0.5, 0.9, 1.5):
        for wmul in (1.0, 2.0):
            w0 = wmul / tau0
            f2 = lambda q: sse(step_sopdt, (q[0], wn_of(q[1]), z_of(q[2]), th_of(q[3])))
            q2, v = nelder_mead(f2, [k0, math.log(w0), math.log(z0), th0],
                                [0.05 * abs(k0) + 0.01, 0.4, 0.4, 2 * dt])
            if best is None or v < best[1]:
                best = (q2, v)
    q2 = best[0]
    so = (q2[0], wn_of(q2[1]), z_of(q2[2]), th_of(q2[3]))
    so_fit = fit_percent(y, step_sopdt(so, t))

    # order 2 + zero, started from the order-2 result and a few zero guesses
    best = None
    f3 = lambda q: sse(step_sozero, (q[0], wn_of(q[1]), z_of(q[2]), q[3], th_of(q[4])))
    for tz0 in (0.0, 0.3 / so[1], 1.0 / so[1]):
        for wmul in (1.0, 0.5):
            q3, v = nelder_mead(f3, [so[0], math.log(so[1] * wmul), math.log(so[2]), tz0, so[3]],
                                [0.05 * abs(k0) + 0.01, 0.4, 0.4, 0.5 / so[1], 2 * dt], iters=2500)
            if best is None or v < best[1]:
                best = (q3, v)
    q3 = best[0]
    sz = (q3[0], wn_of(q3[1]), z_of(q3[2]), q3[3], th_of(q3[4]))
    sz_fit = fit_percent(y, step_sozero(sz, t))

    th, th_fit = None, None
    if all(isinstance(cond.get(k), float) and cond[k] > 0 for k in ("kpv", "kpi", "r_load")):
        wt, zt = theory_params(cond["kpv"], cond["kpi"], cond["r_load"])
        th = (1.0, wt, zt, THEORY_DELAY)
        th_fit = fit_percent(y, step_sopdt(th, t))
    cond["hz"] = hz
    cond["fit_window_ms"] = t[-1] * 1000
    return IdentResult(t, y, len(good), len(recs), fo, fo_fit, so, so_fit, th, th_fit, cond, sz, sz_fit)


def save_result(folder, recs, res):
    os.makedirs(folder, exist_ok=True)
    for r in recs:
        if r is not None and r.cap is not None:
            analysis.save_capture_csv(r.cap, os.path.join(folder, r.name + ".csv"))
    if res is None:
        return
    yf1 = step_fopdt(res.fo, res.t)
    yf2 = step_sopdt(res.so, res.t)
    yfz = step_sozero(res.sz, res.t) if res.sz else [None] * len(res.t)
    yth = step_sopdt(res.th, res.t) if res.th else [None] * len(res.t)
    with open(os.path.join(folder, "ident_average.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t_ms", "y_measured", "y_fit_order2_zero", "y_fit_order2", "y_fit_order1", "y_theory"])
        for row in zip(res.t, res.y, yfz, yf2, yf1, yth):
            w.writerow(["%.4f" % (row[0] * 1000)] + ["" if v is None else "%.5f" % v for v in row[1:]])
    K, tau, th1 = res.fo
    K2, wn, z, th2 = res.so
    data = {
        "order2_zero": None if res.sz is None else {
            "K": res.sz[0], "wn_rad_s": res.sz[1], "fn_hz": res.sz[1] / 2 / math.pi, "zeta": res.sz[2],
            "tz_s": res.sz[3], "dead_time_s": res.sz[4], "fit_pct": res.sz_fit,
            "num": [res.sz[0] * res.sz[1] ** 2 * res.sz[3], res.sz[0] * res.sz[1] ** 2],
            "den": [1.0, 2 * res.sz[2] * res.sz[1], res.sz[1] ** 2]},
        "order2": {"K": K2, "wn_rad_s": wn, "fn_hz": wn / 2 / math.pi, "zeta": z, "dead_time_s": th2,
                   "bandwidth_hz": bandwidth_sopdt(wn, z) / 2 / math.pi, "fit_pct": res.so_fit,
                   "num": [K2 * wn * wn], "den": [1.0, 2 * z * wn, wn * wn]},
        "order1": {"K": K, "tau_s": tau, "dead_time_s": th1, "bandwidth_hz": 1 / tau / 2 / math.pi,
                   "fit_pct": res.fo_fit, "num": [K], "den": [tau, 1.0]},
        "theory": None if res.th is None else {"wn_rad_s": res.th[1], "fn_hz": res.th[1] / 2 / math.pi,
                                               "zeta": res.th[2], "dead_time_s": res.th[3],
                                               "fit_pct": res.th_fit},
        "steps_used": res.n_used, "steps_total": res.n_total,
        "conditions": res.cond,
        "steps": [None if r is None else {"name": r.name, "v0": r.v0, "r0": r.r0, "r1": r.r1,
                                          "saturated": r.saturated, "i_peak": r.i_peak} for r in recs],
    }
    with open(os.path.join(folder, "ident_result.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    with open(os.path.join(folder, "ident_result.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(res.lines()) + "\n")
    try:
        figure(res, os.path.join(folder, "ident_plot.png"))
    except Exception:                       # matplotlib optional
        pass


def figure(res, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    t = [x * 1000 for x in res.t]
    fig, ax = plt.subplots(figsize=(7, 3.6))
    ax.plot(t, res.y, ".", ms=3, color="#1f3b5c", label="Measured (average)")
    if res.sz:
        ax.plot(t, step_sozero(res.sz, res.t), "-", lw=2.0, color="#8a4fa3",
                label="Order 2 + zero fit (%.1f %%)" % res.sz_fit)
    ax.plot(t, step_sopdt(res.so, res.t), "-", lw=1.4, color="#d9622b",
            label="Order 2 fit (%.1f %%)" % res.so_fit)
    ax.plot(t, step_fopdt(res.fo, res.t), "--", lw=1.2, color="#14917f",
            label="Order 1 fit (%.1f %%)" % res.fo_fit)
    if res.th:
        ax.plot(t, step_sopdt(res.th, res.t), ":", lw=1.6, color="#555555", label="Theory")
    ax.set_xlabel("Time after step (ms)")
    ax.set_ylabel("Normalized Vo")
    ax.grid(True, color="#dddddd")
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def load_folder(folder):
    recs = []
    for name in sorted(os.listdir(folder)):
        if name.startswith("step_") and name.endswith(".csv"):
            try:
                cap = analysis.load_capture_csv(os.path.join(folder, name))
            except (OSError, ValueError, IndexError):
                continue
            recs.append(normalize(cap, name[:-4]))
    cond = {}
    try:
        with open(os.path.join(folder, "ident_result.json"), encoding="utf-8") as fh:
            cond = json.load(fh).get("conditions", {})
    except (OSError, ValueError):
        pass
    return recs, cond


# ============================================================ GUI tab
def make_tab(Tab, capture_dir):
    """Built here (not imported from tabs.py) to avoid a circular import."""

    class IdentTab(Tab):
        title = "Ident"
        DIVS = [(1, "%.0f ms" % (CAP_N * 1000 / CTRL_HZ)), (2, "%.0f ms" % (CAP_N * 2000 / CTRL_HZ))]
        PRE_N = 128

        def __init__(self, app, parent):
            super().__init__(app, parent)
            ui = self.ui
            self.phase = None           # None | arm | wait | dump | settle
            self.asm = CaptureAssembler()
            self.deadline = 0.0
            self.div = 1
            self.queue = []             # pending targets
            self.recs = []
            self.cond = {}
            self.res = None
            self.v0 = None
            self.cur_target = None
            self.folder = None
            self.n_total = 0
            root = ui.frame(self.frame)
            root.pack(fill="both", expand=True, padx=24, pady=(14, 14))
            self.head(root, "Identification",
                      "Runs repeated small setpoint STEPs around the current VSET (up, down, up, ...), records each "
                      "with the firmware capture buffer, averages the normalized responses and fits a transfer "
                      "function Vo/Vref. Run in CV mode with a CCM load (e.g. 5 V / 10 ohm) and ILIM above load "
                      "current + Kpv x step.")

            ctl = ui.frame(root)
            ctl.pack(fill="x", pady=(12, 0))
            c1, _r1, self.e_dv, _i1 = self.field_row(ctl, "Step size", "V", width=6, hint="0.2 to %.1f V" % STEP_MAX)
            c1.pack(side="left", padx=(0, 18))
            self.e_dv.insert(0, "0.5")
            c2, _r2, self.e_n, _i2 = self.field_row(ctl, "Repeats", "", width=4, hint="up+down pairs, 1 to 10")
            c2.pack(side="left", padx=(0, 18))
            self.e_n.insert(0, "3")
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
            self.set_div(1)
            act = ui.frame(ctl)
            act.pack(side="right", anchor="s")
            self.btn_run = ui.button(act, "Run identification", self.run, kind="primary")
            self.btn_run.pack(side="left", padx=(0, 6))
            ui.button(act, "Stop", self.stop).pack(side="left", padx=(0, 6))
            ui.button(act, "Open result folder", self.open_folder).pack(side="left")

            bar = ui.frame(root)
            bar.pack(fill="x", pady=(10, 0))
            self.dot = StatusMark(bar, ui)
            self.dot.pack(side="left", padx=(0, 4))
            self.status = ui.dyn_label(bar, "Ready. Start the converter (RUN, CV), then press Run identification.",
                                       font=ui.f_body)
            self.status.pack(side="left")

            stage = ui.frame(root)
            stage.pack(fill="both", expand=True, pady=(10, 0))
            stage.grid_columnconfigure(0, weight=1)
            stage.grid_rowconfigure(0, weight=1)
            plots = ui.frame(stage)
            plots.grid(row=0, column=0, sticky="nsew")
            xf = lambda v: "%.0f" % v if abs(v) >= 10 or v == 0 else "%.1f" % v
            self.p_y = Plot(plots, ui, height=300, title="Normalized response", xfmt=xf,
                            xunit=" ms", empty="No identification yet")
            self.p_v = Plot(plots, ui, height=200, title="Last capture: Vo and setpoint", xfmt=xf, xunit=" ms",
                            empty=" ")
            for p in (self.p_y, self.p_v):
                p.pack(fill="both", expand=True, pady=(0, 4))
            link_plots([self.p_v])
            side = ui.frame(stage, width=380)
            side.grid(row=0, column=1, sticky="ns", padx=(18, 0))
            side.grid_propagate(False)
            side.pack_propagate(False)
            ui.label(side, "Transfer function", font=ui.f_h2).pack(anchor="w")
            self.side_sub = ui.label(side, "", fg="muted", font=ui.f_small, justify="left", wraplength=370)
            self.side_sub.pack(anchor="w", pady=(2, 8))
            self.table = ui.frame(side)
            self.table.pack(fill="x")
            self.notes = ui.text(side, height=14, font=ui.f_label)
            self.notes.configure(highlightthickness=0, padx=0)
            self.notes.pack(fill="both", expand=True, pady=(8, 0))
            self._tick()

        # ---------------------------------------------------- helpers
        @property
        def busy(self):
            return self.phase is not None

        @property
        def wants_cap(self):
            return self.phase in ("wait", "dump")

        def set_div(self, d):
            if self.busy:
                return
            self.div = d
            for k, b in self.div_btns.items():
                self.ui.set_kind(b, "selected" if k == d else "ghost")

        def say(self, text, role="text", dot="muted"):
            self.ui.set_role(self.status, role, text)
            self.dot.set(dot)

        def _num(self, entry):
            return float(entry.get().strip().replace(",", "."))

        # ---------------------------------------------------- sequence
        def run(self):
            app, d, par = self.app, self.app.last, self.app.par
            if self.busy:
                self.say("Identification already running.", "warn", "warn")
                return
            scope = app.tabs.get("scope")
            if scope is not None and scope.phase:
                self.say("Scope capture in progress; wait for it to finish.", "warn", "warn")
                return
            if d is None or d.state != 2:
                self.say("Converter must be RUN (press Start) first.", "danger", "danger")
                return
            if d.mode != 0:
                self.say("Converter is in CC mode; identification needs CV.", "danger", "danger")
                return
            try:
                dv, n = self._num(self.e_dv), int(self._num(self.e_n))
            except ValueError:
                self.say("Step size and repeats must be numbers.", "danger", "danger")
                return
            if not (0.2 <= abs(dv) <= STEP_MAX) or not (1 <= n <= 10):
                self.say("Step size 0.2 to %.1f V, repeats 1 to 10." % STEP_MAX, "danger", "danger")
                return
            v0 = d.vset
            ovp = par.get("ovp", 13.0)
            if v0 + dv > min(12.0, (ovp if isinstance(ovp, float) else 13.0) - 0.5) or v0 + dv < 0.5:
                self.say("VSET %.2f V + step %.2f V leaves the allowed range (OVP - 0.5 V)." % (v0, dv),
                         "danger", "danger")
                return
            io = d.iina if d.ina_ok == 1 or (d.ina_ok < 0 and par.get("ina") != 0) else d.ia
            kpv = par.get("kpv", 1.0) if isinstance(par.get("kpv"), float) else 1.0
            need = io * (v0 + abs(dv)) / max(v0, 0.1) + kpv * abs(dv) + 0.3
            if need > d.ilim:
                self.say("ILIM %.2f A too low: step needs about %.2f A. Raise ILIM so CC does not clip the step."
                         % (d.ilim, need), "danger", "danger")
                return
            if d.vin - (v0 + dv) < 1.0:
                self.say("Vin too close to target; duty would saturate.", "danger", "danger")
                return
            r_load = d.vout / io if io > 0.05 else float("nan")
            self.cond = {"vset": v0, "step_v": dv, "vin": d.vin, "io": io, "r_load": r_load, "ilim": d.ilim,
                         "kpv": par.get("kpv"), "kpi": par.get("kpi"), "kii": par.get("kii"),
                         "cff": par.get("cff"), "freq": par.get("freq"),
                         "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            self.v0 = v0
            self.queue = [v0 + dv, v0] * n
            self.n_total = len(self.queue)
            self.recs = []
            self.res = None
            self.folder = os.path.join(capture_dir, "ident_" + time.strftime("%Y%m%d_%H%M%S"))
            if r_load == r_load and io < 0.35:
                self.notes_set(["Warning: load current %.2f A is near/below the CCM boundary (~0.31 A at 12 V "
                                "-> 5 V). The plant changes in DCM; prefer 10 ohm or lower." % io])
            self._next()

        def _next(self):
            if not self.queue:
                self._finish()
                return
            self.cur_target = self.queue.pop(0)
            if not self.app.send("CAP ARM %d %d" % (self.div, self.PRE_N), quiet=True):
                self._abort("Send failed.")
                return
            self.phase = "arm"
            self.deadline = time.time() + self.PRE_N * self.div / CTRL_HZ + 0.25
            k = self.n_total - len(self.queue)
            self.say("Step %d/%d: arming recorder..." % (k, self.n_total), "text", "accent_ink")

        def stop(self):
            if not self.busy:
                return
            self._abort("Stopped by user.")

        def _abort(self, why):
            self.phase = None
            self.queue = []
            d = self.app.last
            if self.v0 is not None and d is not None and d.state == 2 and abs(d.vset - self.v0) > 0.01:
                self.app.send("VSET %g" % self.v0)          # ramped return to the starting setpoint
            self.say(why + " Partial captures kept in memory; press Run again to restart.", "danger", "danger")
            if any(self.recs):
                self._analyze(save=True)

        def _tick(self):
            now = time.time()
            if self.phase == "arm" and now >= self.deadline:
                d = self.app.last
                if d is None or d.state != 2:
                    self._abort("Converter left RUN (state %s, fault %s)." % (
                        d.state_name if d else "?", d.fault_name if d else "?"))
                else:
                    self.app.send("STEP %g" % self.cur_target, quiet=True)
                    self.phase = "wait"
                    self.deadline = now + CAP_N * self.div / CTRL_HZ + 3.0
                    k = self.n_total - len(self.queue)
                    self.say("Step %d/%d: %.2f V, capturing..." % (k, self.n_total, self.cur_target),
                             "text", "accent_ink")
            elif self.phase == "settle" and now >= self.deadline:
                self.phase = None
                self._next()
            elif self.phase in ("wait", "dump") and now > self.deadline:
                self._abort("Timed out waiting for capture.")
            self.app.after(50, self._tick)

        def on_line(self, line):
            if line.startswith("CAP,"):
                if not self.wants_cap:
                    return
                cap = self.asm.feed(line)
                if cap is not None:
                    self._got(cap)
                return
            if not self.busy:
                return
            if line.startswith("EVT,CAP,DONE"):
                if "reason=FAULT" in line:
                    self.phase = None                  # let Scope fetch the fault blackbox
                    self._abort("Fault during identification; see Scope tab.")
                elif self.phase == "wait":
                    self.app.send("CAP DUMP", quiet=True)
                    self.phase = "dump"
                    self.deadline = time.time() + 30
                return
            if line.startswith("EVT,FAULT") and not line.endswith(",NONE"):
                self.phase = None
                self._abort("Fault: " + line[4:])
                return
            if line.startswith(("ERR NOT_RUN", "ERR BUSY", "ERR RANGE", "ERR STEP_TOO_BIG", "ERR CAP_NOT_READY",
                                "ERR NOT_ARMED", "ERR ARG")):
                self._abort("Rejected by firmware: " + line)

        def _got(self, cap):
            k = self.n_total - len(self.queue)
            up = self.cur_target > self.v0 + 1e-6
            cap.label = time.strftime("%H:%M:%S")
            name = "step_%02d_%s" % (k, "up" if up else "down")
            rec = normalize(cap, name)
            if rec is None:
                rec = StepRec([], [], 0, 0, 0, cap.hz, True, 0, cap, name)   # kept for the record, excluded
            self.recs.append(rec)
            self.show_cap(cap)
            self._analyze(save=False)
            self.phase = "settle"
            self.deadline = time.time() + 0.4

        def _finish(self):
            self.phase = None
            self._analyze(save=True)
            if self.res is None:
                self.say("No usable step (all saturated or too small). Captures saved to %s."
                         % os.path.basename(self.folder), "danger", "danger")
            else:
                self.say("Done: order-2 fit %.1f %%, saved to gui/captures/%s." % (
                    self.res.so_fit, os.path.basename(self.folder)), "ok", "ok")

        def _analyze(self, save):
            usable = [r for r in self.recs if r is not None and r.t]
            self.res = identify(usable, self.cond) if usable else None
            if self.res is not None:
                self.res.n_total = len(self.recs)
                self.show_res(self.res)
            if save and self.folder:
                try:
                    save_result(self.folder, self.recs, self.res)
                except OSError as e:
                    self.say("Save failed: %s" % e, "danger", "danger")

        # ---------------------------------------------------- display
        def show_cap(self, cap):
            t = cap.t_ms
            self.p_v.marks = [(0.0, "step")]
            self.p_v.set_data(t, [dict(label="Setpoint", role="muted", ys=[v if v > 0 else None for v in cap.vr],
                                       unit="V", dash=(5, 4), width=1),
                                  dict(label="Vo", role="s1", ys=cap.vo, unit="V")])

        def show_res(self, res):
            t = [x * 1000 for x in res.t]
            series = [dict(label="Measured avg", role="s1", ys=res.y, unit="", width=1)]
            if res.sz is not None:
                series.append(dict(label="Order 2 + zero", role="accent_ink", ys=step_sozero(res.sz, res.t),
                                   unit="", width=2))
            series += [dict(label="Order 2 fit", role="s2", ys=step_sopdt(res.so, res.t), unit="", width=1),
                      dict(label="Order 1 fit", role="s3", ys=step_fopdt(res.fo, res.t), unit="", width=1,
                           dash=(4, 3))]
            if res.th is not None:
                series.append(dict(label="Theory", role="muted", ys=step_sopdt(res.th, res.t), unit="", width=1,
                                   dash=(2, 3)))
            self.p_y.set_data(t, series)
            for w in self.table.winfo_children():
                w.destroy()
            K2, wn, z, th2 = res.so
            rows = []
            if res.sz is not None:
                K3, w3, z3, tz, th3 = res.sz
                rows += [("Order 2 + zero fit", "%.1f %%" % res.sz_fit),
                         ("  fn / zeta", "%.0f Hz / %.2f" % (w3 / 2 / math.pi, z3)),
                         ("  zero / dead time", "%s / %.0f us" % (
                             "%.0f Hz" % (1 / abs(tz) / 2 / math.pi) if abs(tz) > 1e-9 else "none", th3 * 1e6))]
            rows += [("Order 2 fit", "%.1f %%" % res.so_fit),
                     ("  fn / zeta", "%.0f Hz / %.2f" % (wn / 2 / math.pi, z)),
                     ("  dead time", "%.0f us" % (th2 * 1e6)),
                     ("DC gain K", "%.3f" % K2),
                     ("-3 dB bandwidth", "%.0f Hz" % (bandwidth_sopdt(wn, z) / 2 / math.pi)),
                     ("Order 1 fit", "%.1f %%" % res.fo_fit)]
            if res.th is not None:
                rows.append(("Theory fn / zeta", "%.0f Hz / %.2f" % (res.th[1] / 2 / math.pi, res.th[2])))
            for r, (k, v) in enumerate(rows):
                self.ui.label(self.table, k, fg="muted", font=self.ui.f_label).grid(row=r, column=0, sticky="w",
                                                                                 pady=1)
                self.ui.label(self.table, v, font=(FONT, 10, "bold")).grid(row=r, column=1, sticky="e",
                                                                          padx=(16, 0))
            self.table.grid_columnconfigure(1, weight=1)
            c = res.cond
            self.side_sub.configure(text="VSET %s V, step %s V, Vin %s V, R %s ohm, %.0f Hz sampling" % (
                _f(c.get("vset")), _f(c.get("step_v")), _f(c.get("vin")), _f(c.get("r_load")), c.get("hz", 0)))
            self.notes_set(res.lines())

        def notes_set(self, lines):
            self.notes.configure(state="normal")
            self.notes.delete("1.0", "end")
            self.notes.insert("end", "\n".join(lines) + "\n", "muted")
            self.notes.configure(state="disabled")

        def open_folder(self):
            if self.busy:
                return
            path = filedialog.askdirectory(initialdir=capture_dir if os.path.isdir(capture_dir) else None,
                                           title="Choose an ident_* folder")
            if not path:
                return
            recs, cond = load_folder(path)
            if not any(recs):
                self.say("No step_*.csv captures in that folder.", "danger", "danger")
                return
            self.recs, self.cond, self.folder = recs, cond, path
            last = next((r for r in reversed(recs) if r is not None), None)
            if last is not None and last.cap is not None:
                self.show_cap(last.cap)
            self._analyze(save=False)
            self.say("Loaded %d captures from %s." % (len(recs), os.path.basename(path)), "ok", "ok")

    return IdentTab


def _f(v):
    return "%.2f" % v if isinstance(v, (int, float)) and v == v else "?"
