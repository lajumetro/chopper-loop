"""Analisis rekaman perekam: metrik respons step dan ringkasan kotak hitam."""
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
    v0: float               # V, rata-rata sebelum step
    v_target: float         # V, setpoint setelah step
    v_final: float          # V, rata-rata 10 % sampel terakhir
    rise_ms: float | None   # 10-90 %
    overshoot_pct: float    # terhadap besar step
    settling_ms: float | None   # masuk pita +-2 % (min 20 mV) dan tidak keluar lagi
    ess_mv: float           # galat tunak (target - final), mV
    i_peak: float           # A, ipk maksimum setelah step
    noise_mv: float         # simpangan baku Vo sebelum step
    duty_sat: bool          # duty sempat menyentuh DMAX
    window_ms: float        # panjang rekaman setelah step

    def rows(self):
        def f(v, fmt, unit):
            return "--" if v is None else (fmt % v) + unit
        return [
            ("Tegangan awal", f(self.v0, "%.3f", " V")),
            ("Target", f(self.v_target, "%.3f", " V")),
            ("Nilai akhir", f(self.v_final, "%.3f", " V")),
            ("Rise time 10-90%", f(self.rise_ms, "%.2f", " ms")),
            ("Overshoot", f(self.overshoot_pct, "%.1f", " %")),
            ("Settling 2%", f(self.settling_ms, "%.1f", " ms") if self.settling_ms is not None
             else "> %.0f ms" % self.window_ms),
            ("Galat tunak", f(self.ess_mv, "%+.0f", " mV")),
            ("Arus puncak", f(self.i_peak, "%.2f", " A")),
            ("Noise Vo (1 sigma)", f(self.noise_mv, "%.1f", " mV")),
            ("Duty jenuh", "ya, aktuator mentok" if self.duty_sat else "tidak"),
        ]


def step_metrics(cap: Capture) -> StepMetrics | None:
    """Metrik respons step. None bila rekaman tidak berisi step yang jelas."""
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
    """Ringkasan kotak hitam: apa yang terjadi sesaat sebelum fault."""
    pre = [i for i, k in enumerate(cap.k) if k < 0]
    if not pre:
        return ["Rekaman tidak berisi data sebelum pemicu."]
    last = pre[-min(len(pre), max(4, int(cap.hz * 0.01))):]   # 10 ms terakhir
    out = []
    ia = [cap.ia[i] for i in last]
    ipk = [cap.ipk[i] for i in last]
    vo = [cap.vo[i] for i in last]
    du = [cap.duty[i] for i in last]
    ms = len(last) * 1000.0 / cap.hz
    out.append("Fault: %s. Data %d sampel sebelum pemicu (%.0f ms)." %
               (cap.header.get("fault", "?"), len(pre), len(pre) * 1000.0 / cap.hz))
    out.append("%.0f ms terakhir sebelum fault: Vo %.3f sampai %.3f V, duty %.1f sampai %.1f %%." %
               (ms, min(vo), max(vo), min(du) * 100, max(du) * 100))
    out.append("Arus rata-rata %.3f sampai %.3f A, sampel puncak tertinggi %.3f A." %
               (min(ia), max(ia), max(ipk)))
    ratio_gap = max(ipk) - max(ia)
    if ratio_gap > 0.8:
        out.append("Sampel puncak jauh di atas rata-rata (selisih %.2f A). Bila rata-rata tetap rendah "
                   "sampai trip: spike/ringing sesaat. Bila rata-rata ikut naik di sampel terakhir: "
                   "arus beban naik sangat cepat (hubung singkat)." % ratio_gap)
    elif max(ia) > 0.5 * max(ipk) and max(ia) > 0.3:
        out.append("Rata-rata dan puncak sama tinggi: arus memang naik, bukan sekadar noise.")
    if max(du) < 0.025:
        out.append("Duty di bawah 2.5 %: konverter bekerja di beban sangat ringan / DCM (firmware sejak "
                   "sesi 2026-12-04 memakai burst dengan on-time minimum, bukan pulsa sempit).")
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
    """Pemeriksaan otomatis atas telemetri terakhir.

    d: Dat terakhir (atau None), par: hasil PAR, trip: EVT,TRIP terakhir,
    hist: urutan Dat beberapa detik terakhir (opsional, untuk tren).
    Mengembalikan [(tingkat, teks)], tingkat = ok | warn | err | muted.
    """
    from .protocol import FAULT_HINTS
    if d is None:
        return [("muted", "Menunggu telemetri dari perangkat.")]
    out = []
    if par.get("ina") == 0:
        out.append(("warn", "INA219 tidak terdeteksi (ina=0): nilai V/I INA dan acuan CAL otomatis tidak tersedia."))
    # ACS712-20A: noise dan offset ~0.1-0.2 A itu normal; peringatan hanya bila jelas bergeser
    if d.state == 0 and d.ia < -0.5:
        out.append(("warn", "Arus ACS negatif (%.2f A) saat IDLE. Cek GND sensor lalu jalankan ZERO." % d.ia))
    if d.state == 0 and d.ia > 0.5:
        out.append(("warn", "Arus ACS %.2f A padahal output mati: offset bergeser, jalankan ZERO." % d.ia))
    uvlo = par.get("uvlo")
    if isinstance(uvlo, float) and 0.3 < d.vin < uvlo:
        out.append(("warn", "Vin %.2f V di bawah UVLO %.1f V: perintah ON akan ditolak." % (d.vin, uvlo)))
    if d.vin > 0.3 and d.vin - d.vout < 11.0 and d.state in (0, 1):
        out.append(("warn", "Vin - Vo = %.1f V < 11 V: PRECHARGE menunggu bootstrap IR2113 terisi "
                    "(trip BOOTSTRAP setelah 10 s)." % (d.vin - d.vout)))
    if d.fault != 0:
        out.append(("err", "Fault aktif: %s. %s" % (d.fault_name, FAULT_HINTS.get(d.fault_name, ""))))
        if d.fault_name == "OCP_PEAK" and trip:
            out.append(("err", "Trip terakhir: sampel puncak %s A (batas %s A), rata-rata %s A, Vo %s V, duty %s %%."
                        % (trip.get("ipk", "?"), trip.get("itrip", "?"), trip.get("iavg", "?"),
                           trip.get("vo", "?"), trip.get("duty", "?"))))
            try:
                if float(trip["ipk"]) - float(trip["iavg"]) > 1.0:
                    out.append(("warn", "Puncak jauh di atas rata-rata jendela ADC: arus naik sangat cepat (hubung "
                                "singkat) atau spike sesaat. Lihat kotak hitam di Scope untuk membedakan."))
            except (KeyError, ValueError):
                pass
    if d.state == 2:
        err = d.vout - d.vset
        if abs(err) > max(0.3, d.vset * 0.1) and d.mode == 0:
            out.append(("warn", "Output menyimpang %.2f V dari setpoint di mode CV." % err))
        io = d.iina if par.get("ina") != 0 else d.ia
        if d.mode == 1:
            out.append(("muted", "Mode CC: arus dibatasi %.2f A, Vo turun mengikuti beban (%.2f ohm)."
                        % (d.ilim, d.vout / io if io > 0.05 else float("nan"))))
        if d.duty >= 89.5:
            out.append(("warn", "Duty %.1f %% di batas 90 %%: Vin terlalu rendah untuk setpoint ini." % d.duty))
        if par.get("ina") and d.vina > 1.0 and abs(d.vina - d.vout) > max(0.15, 0.03 * d.vout):
            out.append(("warn", "ADC (%.2f V) dan INA219 (%.2f V) berbeda %.2f V: pertimbangkan CAL VO."
                        % (d.vout, d.vina, d.vout - d.vina)))
        if hist and len(hist) > 20:
            vs = [h.vout for h in hist[-30:] if h.state == 2]
            if len(vs) > 10:
                m = sum(vs) / len(vs)
                sd = math.sqrt(sum((v - m) ** 2 for v in vs) / (len(vs) - 1))
                if sd > max(0.05, 0.01 * m):
                    out.append(("warn", "Vo berfluktuasi (sigma %.0f mV dalam 3 s): cek gain PI atau beban." % (sd * 1000)))
    for k in ("uerr", "udrop"):
        v = par.get(k)
        if isinstance(v, float) and v > 0:
            out.append(("muted", "Tautan ESP: %d baris %s." % (v, "rusak dibuang" if k == "uerr" else "tidak muat buffer")))
    isr, avg, miss = par.get("isr"), par.get("isravg"), par.get("miss")
    period_us = 1e6 / CTRL_HZ
    if isinstance(miss, float) and miss > 0:
        out.append(("warn", "%d tick kontrol terlewat sejak boot: CPU tidak mengejar (isr maks %s us, rata-rata %s us, "
                    "periode %.0f us)." % (miss, "%.1f" % isr if isinstance(isr, float) else "?",
                                           "%.1f" % avg if isinstance(avg, float) else "?", period_us)))
    elif isinstance(avg, float) and avg > 0.6 * period_us:
        out.append(("warn", "Rata-rata ISR kontrol %.1f us dari periode %.0f us (%.0f %%): sisa CPU tipis."
                    % (avg, period_us, 100 * avg / period_us)))
    elif isinstance(isr, float) and isr > 0.9 * period_us and not isinstance(avg, float):
        out.append(("warn", "ISR kontrol terlama %.1f us dari periode %.0f us (%.0f %%): sisa CPU tipis "
                    "(angka ini memuat waktu USB yang menyela)." % (isr, period_us, 100 * isr / period_us)))
    if not any(t in ("warn", "err") for t, _ in out):
        out.insert(0, ("ok", "Tidak ada anomali pada data terakhir."))
    return out
