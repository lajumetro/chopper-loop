"""buck_ctrl serial protocol (STM32 firmware): constants, parser, command limits.

Single source of truth for all line formats shared by GUI, simulator, and tests.
See also docs/PROTOCOL.md.
"""
from __future__ import annotations

from dataclasses import dataclass, field

CTRL_HZ = 20000
BAUD = 115200

STATE_NAMES = ["IDLE", "PRECHARGE", "RUN", "FAULT"]
MODE_NAMES = ["CV", "CC"]
FAULT_NAMES = ["NONE", "OVP_OUT", "OCP_PEAK", "OCP_AVG", "UVLO_IN", "OVP_IN",
               "SENSOR", "SENSE_MISMATCH", "COMM_TIMEOUT", "STALL", "BOOTSTRAP"]
FAULT_HINTS = {
    "OVP_OUT": "Output voltage exceeded the OVP limit.",
    "OCP_PEAK": "Instantaneous current exceeded ILIM + 1.5 A (ADC analog watchdog).",
    "OCP_AVG": "Average current stayed above ILIM + 0.5 A for 20 ms.",
    "UVLO_IN": "Vin dropped below UVLO for 10 ms.",
    "OVP_IN": "Vin exceeded 21 V (IR2113 VCC limit).",
    "SENSOR": "Current sensor reading invalid.",
    "SENSE_MISMATCH": "ADC and INA219 voltage readings differ by more than 1.5 V.",
    "COMM_TIMEOUT": "No command received within the WDT period.",
    "STALL": "Maximum duty reached with no current and voltage failing to rise.",
    "BOOTSTRAP": "Vin - Vout stayed below 11 V too long; bootstrap capacitor did not charge.",
}

# (command, lower bound, upper bound, unit) - must match firmware clamps
LIMITS = {
    "vset": ("VSET", 0.0, 12.0, "V"),
    "ilim": ("ILIM", 0.1, 6.0, "A"),
    "slew": ("SLEW", 0.1, 100.0, "V/s"),
    "freq": ("FREQ", 10.0, 100.0, "kHz"),     # GUI in kHz, firmware in Hz
    "ovp": ("OVP", 3.0, 13.0, "V"),
    "uvlo": ("UVLO", 7.0, 18.0, "V"),
    "kpv": ("VLOOP", 0.0, 5.0, "A/V"),
    "kpi": ("ILOOP", 0.0, 5.0, "V/A"),
    "kii": ("ILOOP", 0.0, 10000.0, "V/As"),
    "cff": ("CFF", 0.0, 2.0, ""),
}
STEP_MAX = 3.0          # V, max delta per STEP (firmware rejects larger)
CAP_N = 1024
DMAX = 0.90


def checksum(payload: str) -> str:
    """ESP port framing checksum: sum of bytes mod 256, 2 hex digits."""
    return "%02X" % (sum(payload.encode("latin-1")) & 0xFF)


def frame(payload: str) -> str:
    return "%s*%s\n" % (payload, checksum(payload))


def unframe(line: str) -> str | None:
    """Strip and verify '*HH'. Returns None if invalid."""
    i = line.rfind("*")
    if i <= 0 or len(line) - i != 3:
        return None
    body = line[:i]
    return body if checksum(body) == line[i + 1:].upper() else None


def parse_kv(line: str, skip: int = 1) -> dict:
    """'PAR,a=1,b=x' -> {'a': 1.0, 'b': 'x'}"""
    out = {}
    for part in line.split(",")[skip:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        try:
            out[k] = float(v)
        except ValueError:
            out[k] = v
    return out


@dataclass
class Dat:
    t: int
    state: int
    mode: int
    fault: int
    vset: float
    ilim: float
    vin: float
    vout: float
    ia: float
    vina: float
    iina: float
    pout: float
    duty: float
    ina_ok: int = -1        # 1/0 from firmware 2e+; -1 = legacy firmware (not sent)

    @property
    def state_name(self) -> str:
        return STATE_NAMES[self.state] if 0 <= self.state < len(STATE_NAMES) else str(self.state)

    @property
    def mode_name(self) -> str:
        return MODE_NAMES[self.mode] if 0 <= self.mode < len(MODE_NAMES) else "--"

    @property
    def fault_name(self) -> str:
        return FAULT_NAMES[self.fault] if 0 <= self.fault < len(FAULT_NAMES) else str(self.fault)


def parse_dat(line: str) -> Dat | None:
    f = line.split(",")
    if len(f) < 14 or f[0] != "DAT":
        return None
    try:
        n = [float(x) for x in f[1:14]]
    except ValueError:
        return None
    ina_ok = -1
    if len(f) > 14:
        try:
            ina_ok = int(f[14])
        except ValueError:
            pass
    return Dat(int(n[0]), int(n[1]), int(n[2]), int(n[3]), *n[4:13], ina_ok)


@dataclass
class Capture:
    """Single firmware capture (CAP,HDR ... CAP,END), sample rate CTRL_HZ / div."""
    header: dict = field(default_factory=dict)
    k: list = field(default_factory=list)       # sample index relative to trigger
    vo: list = field(default_factory=list)      # V
    ia: list = field(default_factory=list)      # A, single-tick ADC window average
    ipk: list = field(default_factory=list)     # A, peak sample per tick
    vr: list = field(default_factory=list)      # V, effective setpoint (0 when not RUN)
    duty: list = field(default_factory=list)    # 0..1
    label: str = ""

    @property
    def hz(self) -> float:
        return float(self.header.get("hz", CTRL_HZ)) or CTRL_HZ

    @property
    def reason(self) -> str:
        return str(self.header.get("reason", "?"))

    @property
    def t_ms(self) -> list:
        dt = 1000.0 / self.hz
        return [k * dt for k in self.k]

    def __len__(self) -> int:
        return len(self.k)


class CaptureAssembler:
    """Assemble CAP,* lines into a Capture. feed() returns Capture on CAP,END."""

    def __init__(self):
        self.cur: Capture | None = None
        self.expected = 0

    @property
    def active(self) -> bool:
        return self.cur is not None

    @property
    def progress(self) -> float:
        if not self.cur or not self.expected:
            return 0.0
        return len(self.cur) / self.expected

    def feed(self, line: str) -> Capture | None:
        if not line.startswith("CAP,"):
            return None
        if line.startswith("CAP,HDR,"):
            self.cur = Capture(header=parse_kv(line, 2))
            self.expected = int(self.cur.header.get("n", 0) or 0)
            return None
        if self.cur is None:
            return None
        if line == "CAP,END":
            cap, self.cur = self.cur, None
            return cap
        f = line.split(",")
        if len(f) < 7:
            return None
        try:
            k, vo, ia, ipk, vr, du = (int(x) for x in f[1:7])
        except ValueError:
            return None
        c = self.cur
        c.k.append(k)
        c.vo.append(vo / 1000.0)
        c.ia.append(ia / 1000.0)
        c.ipk.append(ipk / 1000.0)
        c.vr.append(vr / 1000.0)
        c.duty.append(du / 10000.0)
        return None


def is_reply(line: str) -> bool:
    """Command reply line (not telemetry or event)."""
    return (line.startswith(("OK", "ERR")) or line == "PONG"
            or line.startswith("PAR,") or line.startswith("INF,BuckCtl,"))


def validate(key: str, value: float) -> str | None:
    """Returns None if valid, otherwise an error message."""
    cmd, lo, hi, unit = LIMITS[key]
    if value != value or value < lo or value > hi:
        return "%s must be %g to %g %s" % (key.upper(), lo, hi, unit)
    return None
