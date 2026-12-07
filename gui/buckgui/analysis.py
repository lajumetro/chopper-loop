"""Capture analysis: step response metrics, blackbox summary, and live diagnostics."""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass

from .protocol import CTRL_HZ, DMAX, Capture


def _mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def _std(xs):
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


@dataclass
class StepMetrics:
    v0: float               # V, pre-step average
    v_target: float         # V, post-step setpoint
    v_final: float          # V, average of final 10% samples
    rise_ms: float | None   # 10-90%
    overshoot_pct: float    # relative to step magnitude
    settling_ms: float | None   # within +-2% band (min 20 mV) without exiting
    ess_mv: float           # steady-state error (target - final), mV
    i_peak: float           # A, maximum ipk after step
    noise_mv: float         # pre-step Vo standard deviation
    duty_sat: bool          # duty hit DMAX
    window_ms: float        # post-step recording duration

    def rows(self):
        def f(v, fmt, unit):
            return "--" if v is None else (fmt % v) + unit
        return [
            ("Initial voltage", f(self.v0, "%.3f", " V")),
            ("Target", f(self.v_target, "%.3f", " V")),
            ("Final value", f(self.v_final, "%.3f", " V")),
            ("Rise time 10-90%", f(self.rise_ms, "%.2f", " ms")),
            ("Overshoot", f(self.overshoot_pct, "%.1f", " %")),
            ("Settling 2%", f(self.settling_ms, "%.1f", " ms") if self.settling_ms is not None
             else "> %.0f ms" % self.window_ms),
            ("Steady-state error", f(self.ess_mv, "%+.0f", " mV")),
            ("Peak current", f(self.i_peak, "%.2f", " A")),
            ("Vo noise (1 sigma)", f(self.noise_mv, "%.1f", " mV")),
            ("Duty saturated", "yes, actuator maxed" if self.duty_sat else "no"),
        ]


def step_metrics(cap: Capture) -> StepMetrics | None:
    """Step response metrics. Returns None if capture has no clear step."""
    if len(cap) < 20:
        return None
    t = cap.t_ms
    pre = [v for k, v in zip(cap.k, cap.vo) if k < 0]
    post_idx = [i for i, k in enumerate(cap.k) if k >= 0]
    if len(pre) < 5 or len(post_idx) < 10:
        return None
    v0 = _mean(pre[-min(len(pre), 200):])
    vt = cap.vr[post_idx[0]]
    tail = post_idx[-max(5, len(post_idx) // 10):]
    vf = _mean([cap.vo[i] for i in tail])
    dv = vf - v0
    if abs(vt - v0) < 0.05 or abs(dv) < 0.02:
        return None
    sgn = 1.0 if dv > 0 else -1.0
    t0 = t[post_idx[0]]

    def first_cross(frac):
        lvl = v0 + frac * dv
        for i in post_idx:
            if sgn * (cap.vo[i] - lvl) >= 0:
                return t[i]
        return None

    t10, t90 = first_cross(0.1), first_cross(0.9)
    rise = (t90 - t10) if (t10 is not None and t90 is not None) else None
    ext = max(cap.vo[i] for i in post_idx) if sgn > 0 else min(cap.vo[i] for i in post_idx)
    over = max(0.0, sgn * (ext - vf) / abs(dv) * 100.0)
    band = max(0.02 * abs(dv), 0.02)
    settle = None
    last_out = None
    for i in post_idx:
        if abs(cap.vo[i] - vf) > band:
            last_out = i
    if last_out is None:
        settle = 0.0
    elif last_out != post_idx[-1]:
        settle = t[last_out + 1] - t0
    ipk = max(cap.ipk[i] for i in post_idx)
    sat = any(cap.duty[i] >= DMAX - 1e-3 for i in post_idx)
    return StepMetrics(v0, vt, vf, rise, over, settle, (vt - vf) * 1000.0, ipk,
                       _std(pre) * 1000.0, sat, t[post_idx[-1]] - t0)


def blackbox_summary(cap: Capture) -> list[str]:
    """Blackbox summary: what happened immediately before a fault."""
    pre = [i for i, k in enumerate(cap.k) if k < 0]
    if not pre:
        return ["Capture contains no pre-trigger data."]
    last = pre[-min(len(pre), max(4, int(cap.hz * 0.01))):]   # final 10 ms
    out = []
    ia = [cap.ia[i] for i in last]
    ipk = [cap.ipk[i] for i in last]
    vo = [cap.vo[i] for i in last]
    du = [cap.duty[i] for i in last]
    ms = len(last) * 1000.0 / cap.hz
    out.append("Fault: %s. Data: %d pre-trigger samples (%.0f ms)." %
               (cap.header.get("fault", "?"), len(pre), len(pre) * 1000.0 / cap.hz))
    out.append("Last %.0f ms before fault: Vo %.3f to %.3f V, duty %.1f to %.1f %%." %
               (ms, min(vo), max(vo), min(du) * 100, max(du) * 100))
    out.append("Average current %.3f to %.3f A, highest peak sample %.3f A." %
               (min(ia), max(ia), max(ipk)))
    ratio_gap = max(ipk) - max(ia)
    if ratio_gap > 0.8:
        out.append("Peak sample far above average (gap %.2f A). If average stayed low until "
                   "trip: transient spike/ringing. If average also rose on final samples: "
                   "load current ramped very rapidly (short circuit)." % ratio_gap)
    elif max(ia) > 0.5 * max(ipk) and max(ia) > 0.3:
        out.append("Average and peak both elevated: real current surge, not just noise.")
    if max(du) < 0.025:
        out.append("Duty below 2.5 %: converter running at very light load / DCM (firmware since "
                   "session 2026-12-04 uses burst mode with minimum on-time rather than narrow pulses).")
    return out


def save_capture_csv(cap: Capture, path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        for k, v in cap.header.items():
            w.writerow(["#", k, v])
        w.writerow(["k", "t_ms", "vo_V", "ia_A", "ipk_A", "vref_V", "duty"])
        for row in zip(cap.k, cap.t_ms, cap.vo, cap.ia, cap.ipk, cap.vr, cap.duty):
            w.writerow([row[0], "%.4f" % row[1], "%.3f" % row[2], "%.3f" % row[3],
                        "%.3f" % row[4], "%.3f" % row[5], "%.4f" % row[6]])


def load_capture_csv(path: str) -> Capture:
    cap = Capture()
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.reader(fh):
            if not row:
                continue
            if row[0] == "#":
                try:
                    cap.header[row[1]] = float(row[2])
                except ValueError:
                    cap.header[row[1]] = row[2]
                continue
            if row[0] == "k":
                continue
            cap.k.append(int(row[0]))
            cap.vo.append(float(row[2]))
            cap.ia.append(float(row[3]))
            cap.ipk.append(float(row[4]))
            cap.vr.append(float(row[5]))
            cap.duty.append(float(row[6]))
    return cap


def diagnose(d, par: dict, trip: dict | None = None, hist=None) -> list[tuple[str, str]]:
    """Automated diagnostics on latest telemetry.

    d: latest Dat (or None), par: parsed PAR dict, trip: latest EVT,TRIP,
    hist: sequence of recent Dat samples (optional, for trend checks).
    Returns [(level, text)], level = ok | warn | err | muted.
    """
    from .protocol import FAULT_HINTS
    if d is None:
        return [("muted", "Waiting for telemetry from device.")]
    out = []
    if par.get("ina") == 0:
        out.append(("warn", "INA219 not detected (ina=0): INA V/I readings and auto CAL reference unavailable."))
    # ACS712-20A: ~0.1-0.2 A noise/offset is normal; warn only on obvious offset shift
    if d.state == 0 and d.ia < -0.5:
        out.append(("warn", "Negative ACS current (%.2f A) while IDLE. Check sensor GND then run ZERO." % d.ia))
    if d.state == 0 and d.ia > 0.5:
        out.append(("warn", "ACS reads %.2f A while output is OFF: offset drifted, run ZERO." % d.ia))
    uvlo = par.get("uvlo")
    if isinstance(uvlo, float) and 0.3 < d.vin < uvlo:
        out.append(("warn", "Vin %.2f V below UVLO %.1f V: ON command will be rejected." % (d.vin, uvlo)))
    if d.vin > 0.3 and d.vin - d.vout < 11.0 and d.state in (0, 1):
        out.append(("warn", "Vin - Vo = %.1f V < 11 V: PRECHARGE waiting for IR2113 bootstrap charge "
                    "(BOOTSTRAP trips after 10 s)." % (d.vin - d.vout)))
    if d.fault != 0:
        out.append(("err", "Active fault: %s. %s" % (d.fault_name, FAULT_HINTS.get(d.fault_name, ""))))
        if d.fault_name == "OCP_PEAK" and trip:
            out.append(("err", "Last trip: peak sample %s A (limit %s A), average %s A, Vo %s V, duty %s %%."
                        % (trip.get("ipk", "?"), trip.get("itrip", "?"), trip.get("iavg", "?"),
                           trip.get("vo", "?"), trip.get("duty", "?"))))
            try:
                if float(trip["ipk"]) - float(trip["iavg"]) > 1.0:
                    out.append(("warn", "Peak far above ADC window average: rapid current rise (short "
                                "circuit) or transient spike. Check Scope blackbox to distinguish."))
            except (KeyError, ValueError):
                pass
    if d.state == 2:
        err = d.vout - d.vset
        if abs(err) > max(0.3, d.vset * 0.1) and d.mode == 0:
            out.append(("warn", "Output deviates %.2f V from setpoint in CV mode." % err))
        io = d.iina if par.get("ina") != 0 else d.ia
        if d.mode == 1:
            out.append(("muted", "CC mode: current limited at %.2f A, Vo tracking load (%.2f ohm)."
                        % (d.ilim, d.vout / io if io > 0.05 else float("nan"))))
        if d.duty >= 89.5:
            out.append(("warn", "Duty %.1f %% at 90 %% ceiling: Vin too low for this setpoint." % d.duty))
        if par.get("ina") and d.vina > 1.0 and abs(d.vina - d.vout) > max(0.15, 0.03 * d.vout):
            out.append(("warn", "ADC (%.2f V) and INA219 (%.2f V) differ by %.2f V: consider CAL VO."
                        % (d.vout, d.vina, d.vout - d.vina)))
        if hist and len(hist) > 20:
            vs = [h.vout for h in hist[-30:] if h.state == 2]
            if len(vs) > 10:
                m = sum(vs) / len(vs)
                sd = math.sqrt(sum((v - m) ** 2 for v in vs) / (len(vs) - 1))
                if sd > max(0.05, 0.01 * m):
                    out.append(("warn", "Vo fluctuating (sigma %.0f mV in 3 s): check PI gains or load." % (sd * 1000)))
    for k in ("uerr", "udrop"):
        v = par.get(k)
        if isinstance(v, float) and v > 0:
            out.append(("muted", "ESP link: %d lines %s." % (v, "corrupt/dropped" if k == "uerr" else "buffer overflow")))
    isr, avg, miss = par.get("isr"), par.get("isravg"), par.get("miss")
    period_us = 1e6 / CTRL_HZ
    if isinstance(miss, float) and miss > 0:
        out.append(("warn", "%d control ticks missed since boot: CPU overloaded (max isr %s us, avg %s us, "
                    "period %.0f us)." % (miss, "%.1f" % isr if isinstance(isr, float) else "?",
                                          "%.1f" % avg if isinstance(avg, float) else "?", period_us)))
    elif isinstance(avg, float) and avg > 0.6 * period_us:
        out.append(("warn", "Average control ISR %.1f us of %.0f us period (%.0f %%): low CPU headroom."
                    % (avg, period_us, 100 * avg / period_us)))
    elif isinstance(isr, float) and isr > 0.9 * period_us and not isinstance(avg, float):
        out.append(("warn", "Longest control ISR %.1f us of %.0f us period (%.0f %%): low CPU headroom "
                    "(includes USB interrupt preemption)." % (isr, period_us, 100 * isr / period_us)))
    if not any(t in ("warn", "err") for t, _ in out):
        out.insert(0, ("ok", "No anomalies in latest telemetry."))
    return out
