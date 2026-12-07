"""Buck plant simulator + buck_ctrl firmware emulator for demo mode.

The plant uses a full-order averaged model of an asynchronous buck converter valid
in both CCM and DCM (Sun, Mitchell, Greuel, Krein, Bass, IEEE TPEL 2001): L 47 uH,
C 220 uF + ESR (matching the board / XL4015), catch diode, resistive load.
Firmware mirrors buck_ctrl.ino 1.4: 20 kHz cascaded average-current-mode control
(iref = io_est + Kpv ev clamped to ILIM, PI current loop with Vo feed-forward),
setpoint ramping, state machine, primary protections, capture recorder, and the
same serial protocol. Ideal for tuning practice and GUI demos, but NOT physical
measurement: switching ripple is computed analytically only for peak current, and
board parasitics are not modeled.
"""
from __future__ import annotations

import random
import threading
import time

from .protocol import CAP_N, CTRL_HZ, FAULT_NAMES, STATE_NAMES, STEP_MAX

TS = 1.0 / CTRL_HZ
SUB = 1                      # plant integration sub-steps per control tick (50 us)
IDLE, PRECHARGE, RUN, FAULT = range(4)
C_OUT, IC_ALPHA = 220e-6, 0.5  # capacitor current estimator, matches firmware
BB_DIV = 4                   # 10 kHz blackbox


def _ticks(ms):
    return max(1, int(CTRL_HZ * ms / 1000))


T_UVLO, T_OVP, T_OCP, T_PRE, T_STALL = _ticks(10), _ticks(1), _ticks(20), _ticks(30), _ticks(500)
CC_HOLD = CTRL_HZ // 2000
ACS_ZERO = 2068.2             # ADC counts, ACS712 at 0 A (example)
ACS_K = 3.3 / 4095 / (0.100 * 0.667)   # A per count: 100 mV/A, 0.667 divider
F = {n: i for i, n in enumerate(FAULT_NAMES)}


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def _f(v, d):
    return "%.*f" % (d, v)


class BuckSim:
    def __init__(self, emit, seed: int = 7):
        self.emit = emit
        self.rng = random.Random(seed)
        # plant
        self.L, self.C = 47e-6, 220e-6
        self.rl = 0.08               # inductor DCR + Rds(on), ohm
        self.esr = 0.12              # 220 uF electrolytic ESR, ohm
        self.vd = 0.45               # MBR2045CT diode forward drop
        self.rload = 10.0
        self.vin = 12.30
        self.il = 0.0
        self.vo = 0.0
        # firmware
        self.ms = 0.0
        self.state, self.fault, self.mode = IDLE, 0, 0
        self.vset, self.ilim, self.slew = 5.0, 1.0, 8.0
        self.kpv, self.kpi, self.kii, self.kcf = 1.0, 0.8, 800.0, 1.0
        self.ovp, self.uvlo, self.vin_ovp = 12.8, 10.0, 21.0
        self.freq, self.rate, self.wdt = 100000, 100, 0
        self.ii = self.vsetr = self.icf = self.vo_prev = 0.0
        self.cc_cnt = 0
        self.duty = 0.0
        self.c_ov = self.c_oc = self.c_uv = self.pre = self.stall = 0
        self.last_cmd = 0.0
        self.t_tele = 0.0
        self.meas = (0.0, 0.0, 0.0, 0.0)  # vo, vi, ia, ipk
        self.step_req = None
        # recorder
        self.cap_state, self.cap_reason = "ARMED", "MANUAL"
        self.cap_div, self.cap_pre, self.cap_cnt = BB_DIV, CAP_N - 32, 0
        self.cap_buf: list = []
        self.cap_trig_at = 0
        self.cap_post = 0
        self.cap_dumped = False
        self.lock = threading.Lock()
        self._evt_state = IDLE
        self._evt_fault = 0
        self._acc = 0.0
        self._prev_st = IDLE
        self._trip_at = (0.0, 0.0)
        self.gvo = self.gvi = self.gia = 1.0   # calibration gains (reported only)
        self.vooff = 0.0

    # ------------------------------------------------------------ plant
    def _dcm(self, d):
        """Steady-state DCM (i_dcm, d2) for current d and Vo, or None if CCM."""
        if d <= 0.0 or self.vin <= self.vo:
            return None
        d2 = d * (self.vin - self.vo) / (self.vo + self.vd)      # volt-second balance
        if d + d2 >= 1.0:
            return None
        return d * (self.vin - self.vo) * (d + d2) / (2.0 * self.L * self.freq), d2

    def _plant(self, d, awd=None):
        """Reduced-order averaged model: inductor ODE in CCM, algebraic current in DCM.
        (Full-order model is numerically stiff in DCM: current pole approaches fs.)
        awd: peak current threshold; if exceeded, PWM turns off within that sub-step,
        emulating the ADC analog watchdog reacting faster than a control tick.
        Returns peak current on trip, or None."""
        dt = TS / SUB
        for _ in range(SUB):
            if awd is not None and d > 0.0:
                pk = self._ipeak(d)
                if pk > awd:
                    self._trip_at = (self.il, self.vo)
                    return pk
            vl = d * self.vin - self.vo - (1.0 - d) * self.vd - self.rl * self.il
            il = max(0.0, self.il + vl / self.L * dt)
            dcm = self._dcm(d)
            if dcm is not None:
                ripple = (self.vin - self.vo) * d / (self.L * self.freq)
                if il < ripple / 2.0:                  # current hits zero each cycle
                    il = dcm[0]
            self.il = il
            self.vo += (self.il - self.vo / self.rload) / self.C * dt
            if self.vo < 0.0:
                self.vo = 0.0

    def _ipeak(self, d):
        """Peak inductor current within a single PWM cycle."""
        if d <= 0.0:
            return self.il
        ripple = max(0.0, self.vin - self.vo) * d / (self.L * self.freq)
        if self.il < ripple / 2.0:                     # DCM: ramps up from zero
            return ripple
        return self.il + ripple / 2.0

    # ------------------------------------------------------------ control
    def _emit_trip(self, ipk, iavg, vo, duty, st):
        """EVT,TRIP matching firmware ADC_IRQHandler (values in ACS ADC counts)."""
        z, k = ACS_ZERO, ACS_K
        lim = z + min(self.ilim + 1.5, 7.5) / k
        self._send("EVT,TRIP,peak=%d,avg=%.1f,lim=%d,zero=%.1f,ipk=%.3f,iavg=%.3f,itrip=%.3f,"
                   "vo=%.3f,duty=%.1f,st=%s" % (z + ipk / k, z + iavg / k, lim, z, ipk, iavg,
                                                (int(lim) - z) * k, vo, duty * 100, STATE_NAMES[st]))

    def _trip(self, code):
        self.state, self.fault = FAULT, code
        self.duty = 0.0

    def _tick(self):
        g = self.rng.gauss
        d = self.duty
        awd_pk = None
        if self.state == RUN:
            awd_pk = self._plant(d, min(self.ilim + 1.5, 7.5))
            if awd_pk is not None:
                self.duty = 0.0
                self._plant(0.0)                    # remainder of tick with PWM off (approx)
        else:
            self._plant(0.0)
        ipk = awd_pk if awd_pk is not None else self._ipeak(d if self.state == RUN else 0.0)
        vterm = self.vo + self.esr * (self.il - self.vo / self.rload)
        vo_m = vterm + g(0, 0.003)
        vi_m = self.vin + g(0, 0.01)
        ia_m = self.il + g(0, 0.012)
        ipk_m = ipk + abs(g(0, 0.02))
        self.meas = (vo_m, vi_m, ia_m, ipk_m)

        st = self.state
        if self.step_req is not None and st != RUN:
            self.step_req = None
        self._cap_record(vo_m, ia_m, ipk_m, self.duty, self.vsetr if st == RUN else 0.0)
        if st == FAULT and self._prev_st != FAULT:      # edge-triggered, matches firmware
            self._cap_trigger("FAULT", 32)
        self._prev_st = st

        if st in (PRECHARGE, RUN):
            if vi_m < self.uvlo:
                self.c_uv += 1
                if self.c_uv > T_UVLO:
                    return self._trip(F["UVLO_IN"])
            else:
                self.c_uv = 0
            if vo_m > self.ovp:
                self.c_ov += 1
                if self.c_ov > T_OVP:
                    return self._trip(F["OVP_OUT"])
            else:
                self.c_ov = 0
            if ia_m > self.ilim + 0.5:
                self.c_oc += 1
                if self.c_oc > T_OCP:
                    return self._trip(F["OCP_AVG"])
            else:
                self.c_oc = 0
            if awd_pk is not None or ipk_m > min(self.ilim + 1.5, 7.5):
                if awd_pk is not None:
                    self._emit_trip(awd_pk, self._trip_at[0], self._trip_at[1], d, st)
                else:
                    self._emit_trip(ipk_m, ia_m, vo_m, d, st)
                return self._trip(F["OCP_PEAK"])

        if st == PRECHARGE:
            self.duty = 0.0
            if vi_m - vo_m >= 11.0:
                self.pre += 1
                if self.pre >= T_PRE:
                    self.vsetr, self.ii, self.stall = vo_m, 0.0, 0
                    self.vo_prev, self.icf, self.cc_cnt = vo_m, 0.0, 0
                    self.mode = 0
                    self.state = RUN
            else:
                self.pre = 0
            return
        if st != RUN:
            self.duty = 0.0
            return

        if self.step_req is not None:
            self.vset = self.vsetr = self.step_req
            self.step_req = None
            self._cap_trigger("STEP", CAP_N - self.cap_pre)
        stp = self.slew * TS
        if self.vsetr < self.vset:
            self.vsetr = min(self.vset, self.vsetr + stp)
        else:
            self.vsetr = max(self.vset, self.vsetr - stp)
        vin = max(vi_m, 5.0)
        ev = self.vsetr - vo_m
        # load current estimation: iL - C dVo/dt (matches firmware 1.4)
        self.icf += IC_ALPHA * (self.kcf * C_OUT * (vo_m - self.vo_prev) * CTRL_HZ - self.icf)
        self.vo_prev = vo_m
        io = ia_m - self.icf
        # outer loop -> current reference clamped to 0..ILIM
        iraw = io + self.kpv * ev
        iref = _clamp(iraw, 0.0, self.ilim)
        if iraw >= self.ilim:
            self.cc_cnt = min(CC_HOLD, self.cc_cnt + 1)
        elif self.cc_cnt:
            self.cc_cnt -= 1
        if self.cc_cnt >= CC_HOLD:
            self.mode = 1
        elif self.cc_cnt == 0:
            self.mode = 0
        # current loop -> u, Vo feed-forward, tracking anti-windup
        ei = iref - ia_m
        self.ii += self.kii * ei * TS
        ii_max = 1.0 + 0.2 * max(ia_m, 0.0)     # integrator ceiling (firmware II_MAX_V, II_MAX_R)
        self.ii = min(self.ii, ii_max)
        uraw = vo_m + self.kpi * ei + self.ii
        u = _clamp(uraw, 0.0, 0.9 * vin)
        if u != uraw:
            self.ii = min(u - vo_m - self.kpi * ei, ii_max)
        dd = u / vin
        self.duty = 0.0 if dd < 0.02 else min(dd, 0.9)
        if u >= 0.9 * vin - 1e-3 and vo_m < self.vsetr - 1.0 and ia_m < 0.1:
            self.stall += 1
            if self.stall > T_STALL:
                self._trip(F["STALL"])
        else:
            self.stall = 0

    # ------------------------------------------------------------ recorder
    def _cap_record(self, vo, ia, ipk, duty, vr):
        if self.cap_state not in ("ARMED", "POST"):
            return
        self.cap_cnt += 1
        if self.cap_cnt < self.cap_div:
            return
        self.cap_cnt = 0
        self.cap_buf.append((vo, ia, ipk, vr, duty))
        if self.cap_state == "POST":
            self.cap_post -= 1
            if self.cap_post <= 0:
                self.cap_state = "DONE"
                extra = len(self.cap_buf) - CAP_N
                if extra > 0:                       # drop oldest samples, shift trigger index
                    del self.cap_buf[:extra]
                    self.cap_trig_at -= extra
                self._send("EVT,CAP,DONE,reason=%s,n=%d" % (self.cap_reason, len(self.cap_buf)))
        elif len(self.cap_buf) > 2 * CAP_N:
            del self.cap_buf[:CAP_N]

    def _cap_trigger(self, reason, post):
        if self.cap_state != "ARMED":
            return
        self.cap_reason = reason
        self.cap_trig_at = len(self.cap_buf)
        self.cap_post = max(1, post)
        self.cap_state = "POST"

    def _cap_arm(self, div, pre):
        self.cap_div, self.cap_pre, self.cap_cnt = div, pre, 0
        self.cap_buf = []
        self.cap_state = "ARMED"
        self.cap_dumped = False

    def _cap_dump(self):
        buf = self.cap_buf[-CAP_N:]
        total = len(self.cap_buf)
        start = total - len(buf)
        pre = max(0, self.cap_trig_at - start)
        hdr = ("CAP,HDR,n=%d,hz=%d,pre=%d,reason=%s,fault=%s,vset=%s,ilim=%s,kpv=%s,"
               "kpi=%s,kii=%s,cff=%s,freq=%d" % (len(buf), CTRL_HZ // self.cap_div, pre, self.cap_reason,
                                                 FAULT_NAMES[self.fault], _f(self.vset, 2), _f(self.ilim, 2),
                                                 _f(self.kpv, 4), _f(self.kpi, 4), _f(self.kii, 2),
                                                 _f(self.kcf, 2), self.freq))
        lines = [hdr]
        for i, (vo, ia, ipk, vr, du) in enumerate(buf):
            lines.append("CAP,%d,%d,%d,%d,%d,%d" % (i - pre, round(vo * 1000), round(ia * 1000),
                                                    round(ipk * 1000), round(vr * 1000),
                                                    round(du * 10000)))
        lines.append("CAP,END")
        self.cap_dumped = True
        self._cap_arm(BB_DIV, CAP_N - 32)       # re-arm blackbox after dump
        return lines

    # ------------------------------------------------------------ output
    def _send(self, line):
        self.emit(line)

    def _telemetry(self):
        vo, vi, ia, _ = self.meas
        io = self.vo / self.rload
        vina = self.vo + 0.033
        self._send("DAT,%d,%d,%d,%d,%s,%s,%s,%s,%s,%s,%s,%s,%s,1" % (
            self.ms, self.state, self.mode, self.fault, _f(self.vset, 2), _f(self.ilim, 2),
            _f(vi, 2), _f(vo, 3), _f(ia, 3), _f(vina, 3), _f(io, 3), _f(vina * io, 2),
            _f(self.duty * 100, 1)))

    def _events(self):
        if self.state != self._evt_state:
            self._evt_state = self.state
            self._send("EVT,STATE,%s" % STATE_NAMES[self.state])
        if self.fault != self._evt_fault:
            self._evt_fault = self.fault
            if self.fault:
                self._send("EVT,FAULT,%d,%s" % (self.fault, FAULT_NAMES[self.fault]))

    def boot(self):
        self._send("INF,BuckCtl,1.4-sim")
        self._send("INF,acs_zero=1.667V,acs_div=0.667,acs_vcc=5.00,acs_ok=1,ina_ok=1")

    def advance(self, seconds: float):
        with self.lock:
            self._acc += seconds * CTRL_HZ
            n = int(self._acc)
            self._acc -= n
            for _ in range(n):
                self._tick()
                self.ms += 1000.0 / CTRL_HZ
                if self.rate and self.ms - self.t_tele >= self.rate:
                    self.t_tele = self.ms
                    self._telemetry()
                if self.wdt and self.state == RUN and self.ms - self.last_cmd > self.wdt:
                    self._trip(F["COMM_TIMEOUT"])
            self._events()

    # ------------------------------------------------------------ commands
    def par(self):
        return ("PAR,vset=%s,ilim=%s,slew=%s,freq=%d,kpv=%s,kpi=%s,kii=%s,cff=%s,ovp=%s,uvlo=%s,"
                "rate=%d,wdt=%d,gvo=%s,vooff=%s,gvi=%s,gia=%s,acszero=2068.2,"
                "acsdiv=0.667,ina=1,isr=0.0,isravg=0.0,miss=0,uerr=0,udrop=0,simload=%s,simvin=%s" % (
                    _f(self.vset, 2), _f(self.ilim, 2), _f(self.slew, 2), self.freq,
                    _f(self.kpv, 4), _f(self.kpi, 4), _f(self.kii, 2), _f(self.kcf, 2),
                    _f(self.ovp, 2), _f(self.uvlo, 2), self.rate, self.wdt,
                    _f(self.gvo, 4), _f(self.vooff, 1), _f(self.gvi, 4), _f(self.gia, 4),
                    _f(self.rload, 2), _f(self.vin, 2)))

    def handle(self, line: str):
        with self.lock:
            for r in self._handle(line.strip()):
                self._send(r)

    def _handle(self, line):
        t = line.replace(",", " ").split()
        if not t:
            return []
        cmd = t[0].upper()
        a = t[1:]
        self.last_cmd = self.ms

        def num(i, default=None):
            try:
                return float(a[i])
            except (IndexError, ValueError):
                return default

        if cmd == "PING":
            return ["PONG"]
        if cmd == "ID":
            return ["INF,BuckCtl,1.4-sim"]
        if cmd == "GET":
            return [self.par()]
        if cmd == "ON":
            if self.state == FAULT:
                return ["ERR FAULT"]
            if self.state != IDLE:
                return ["ERR BUSY"]
            if self.vin < self.uvlo:
                return ["ERR UVLO"]
            if self.cap_state == "OFF" or (self.cap_state == "DONE" and self.cap_dumped):
                self._cap_arm(BB_DIV, CAP_N - 32)
            self.ii = self.icf = 0.0
            self.pre = self.stall = self.c_ov = self.c_oc = self.c_uv = 0
            self.state = PRECHARGE
            return ["OK ON"]
        if cmd == "OFF":
            if self.state != FAULT:
                self.state = IDLE
            self.duty = 0.0
            return ["OK OFF"]
        if cmd == "CLR":
            if self.state == FAULT:
                self.state, self.fault = IDLE, 0
            return ["OK CLR"]
        if cmd == "VSET" and a:
            self.vset = _clamp(num(0, self.vset), 0.0, 12.0)
            return ["OK VSET " + _f(self.vset, 2)]
        if cmd == "ILIM" and a:
            self.ilim = _clamp(num(0, self.ilim), 0.1, 6.0)
            return ["OK ILIM " + _f(self.ilim, 2)]
        if cmd == "SLEW" and a:
            self.slew = _clamp(num(0, self.slew), 0.1, 100.0)
            return ["OK SLEW " + _f(self.slew, 2)]
        if cmd == "VLOOP" and a:
            self.kpv = _clamp(num(0, self.kpv), 0, 5)
            return ["OK VLOOP " + _f(self.kpv, 3)]
        if cmd == "ILOOP" and len(a) >= 2:
            self.kpi, self.kii = _clamp(num(0, self.kpi), 0, 5), _clamp(num(1, self.kii), 0, 10000)
            return ["OK ILOOP"]
        if cmd == "BREF" and len(a) >= 2:
            return ["OK BREF"]
        if cmd == "CFF" and a:
            self.kcf = _clamp(num(0, self.kcf), 0.0, 2.0)
            return ["OK CFF " + _f(self.kcf, 2)]
        if cmd == "OVP" and a:
            self.ovp = _clamp(num(0, self.ovp), 3, 13)
            return ["OK OVP " + _f(self.ovp, 2)]
        if cmd == "UVLO" and a:
            self.uvlo = _clamp(num(0, self.uvlo), 7, 18)
            return ["OK UVLO " + _f(self.uvlo, 2)]
        if cmd == "RATE" and a:
            r = int(num(0, 100))
            self.rate = 0 if r <= 0 else int(_clamp(r, 20, 5000))
            return ["OK RATE"]
        if cmd == "WDT" and a:
            r = int(num(0, 0))
            self.wdt = 0 if r <= 0 else int(_clamp(r, 200, 60000))
            return ["OK WDT"]
        if cmd == "FREQ" and a:
            if self.state in (RUN, PRECHARGE):
                return ["ERR OUTPUT_ON"]
            self.freq = int(_clamp(num(0, self.freq), 10000, 100000))
            return ["OK FREQ"]
        if cmd == "ZERO":
            return ["ERR NOT_IDLE"] if self.state != IDLE else ["OK ZERO"]
        if cmd == "CAL" and a:
            # validation matches firmware; empty ref = "INA219" (true plant value)
            vo_m, vi_m, ia_m, _ = self.meas
            sub = a[0].upper()
            ref = num(1)
            if sub == "VO":
                ref = self.vo if ref is None else ref
                if vo_m < 1.0 or ref < 1.0:
                    return ["ERR NEED_V>1"]
                self.gvo *= ref / vo_m
                return ["OK CAL_VO gain " + _f(self.gvo, 4)]
            if sub == "VOZ":
                ref = self.vo if ref is None else ref
                if ref < 0 or ref > 2.0:
                    return ["ERR NEED_V<2"]
                self.vooff = round((vo_m - ref) / (3.3 / 4095 / (3.3 / 13.3)), 1)
                return ["OK CAL_VOZ offset " + _f(self.vooff, 1)]
            if sub == "VI":
                if ref is None or vi_m < 3.0 or ref < 3.0:
                    return ["ERR NEED_V>3"]
                self.gvi *= ref / vi_m
                return ["OK CAL_VI gain " + _f(self.gvi, 4)]
            if sub == "IA":
                ref = self.il if ref is None else ref
                if ia_m < 0.3 or ref < 0.3:
                    return ["ERR NEED_I>0.3"]
                self.gia *= ref / ia_m
                return ["OK CAL_IA gain " + _f(self.gia, 4)]
            return ["ERR ARG"]
        if cmd == "STEP" and a:
            v = num(0, -1)
            if self.state != RUN:
                return ["ERR NOT_RUN"]
            if self.step_req is not None:
                return ["ERR BUSY"]
            if v < 0 or v > 12 or v > self.ovp - 0.5:
                return ["ERR RANGE"]
            if abs(v - self.vset) > STEP_MAX:
                return ["ERR STEP_TOO_BIG"]
            self.step_req = v
            return ["OK STEP " + _f(v, 2)]
        if cmd == "CAP":
            sub = a[0].upper() if a else ""
            if not sub:
                return ["OK CAP state=%s,reason=%s,n=%d,div=%d,pre=%d" % (
                    self.cap_state, self.cap_reason, min(len(self.cap_buf), CAP_N),
                    self.cap_div, self.cap_pre)]
            if sub == "ARM":
                d, p = int(num(1, 1)), int(num(2, 128))
                if not (1 <= d <= 100 and 0 <= p < CAP_N):
                    return ["ERR RANGE"]
                self._cap_arm(d, p)
                return ["OK CAP ARM div=%d,pre=%d,hz=%d" % (d, p, CTRL_HZ // d)]
            if sub == "TRIG":
                if self.cap_state != "ARMED":
                    return ["ERR NOT_ARMED"]
                self._cap_trigger("MANUAL", CAP_N - self.cap_pre)
                return ["OK CAP TRIG"]
            if sub == "DUMP":
                if self.cap_state != "DONE":
                    return ["ERR CAP_NOT_READY"]
                return ["OK CAP DUMP %d" % min(len(self.cap_buf), CAP_N)] + self._cap_dump()
            if sub == "OFF":
                self.cap_state = "OFF"
                return ["OK CAP OFF"]
            return ["ERR ARG"]
        if cmd == "SIMLOAD" and a:
            self.rload = _clamp(num(0, self.rload), 0.1, 10000.0)
            return ["OK SIMLOAD " + _f(self.rload, 2)]
        if cmd == "SIMVIN" and a:
            self.vin = _clamp(num(0, self.vin), 0.0, 30.0)
            return ["OK SIMVIN " + _f(self.vin, 2)]
        if cmd == "RESET":
            return ["ERR SIM_NO_RESET"]
        return ["ERR CMD"]


class SimRunner:
    """Run BuckSim on a background thread; simulation time tracks wall time."""

    def __init__(self, emit):
        self.sim = BuckSim(emit)
        self._stop = threading.Event()
        self._th = None

    def start(self):
        self.sim.boot()
        self._th = threading.Thread(target=self._run, daemon=True)
        self._th.start()

    def _run(self):
        last = time.perf_counter()
        while not self._stop.is_set():
            time.sleep(0.02)
            now = time.perf_counter()
            dt = min(now - last, 0.1)       # never catch up more than 100 ms per step
            last = now
            self.sim.advance(dt)

    def send(self, line):
        self.sim.handle(line)

    def stop(self):
        self._stop.set()
