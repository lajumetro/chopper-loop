"""Three transports to firmware behind a single interface.

    SerialTransport  STM32 USB CDC (plain text, 115200)
    WifiTransport    ESP32-C3 bridge: Server-Sent Events /events + GET /cmd?c=
    SimTransport     BuckSim on a background thread (no hardware)

All call on_line(str) for each line from firmware and on_status(str, err) for
connection changes, both from background threads: GUI must marshal them to the
Tk thread (see App._poll). send() returns None on success or a short error message.
"""
from __future__ import annotations

import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .protocol import BAUD
from .sim import SimRunner

try:
    import serial
    from serial.tools import list_ports
    HAVE_SERIAL = True
except Exception:                      # pyserial not installed: USB mode disabled
    serial = None
    list_ports = None
    HAVE_SERIAL = False


class Transport:
    kind = "base"

    def __init__(self, on_line, on_status):
        self.on_line = on_line
        self.on_status = on_status
        self.alive = False

    def start(self):
        raise NotImplementedError

    def send(self, line: str) -> str | None:
        raise NotImplementedError

    def close(self):
        self.alive = False

    @property
    def label(self) -> str:
        return self.kind


# --------------------------------------------------------------------- USB
def list_serial_ports():
    """[(device, description, is_stm)] with STM32 ports sorted first."""
    if not HAVE_SERIAL:
        return []
    try:
        ports = list(list_ports.comports())
    except Exception:
        return []
    out = []
    for p in ports:
        desc = p.description if p.description and p.description != "n/a" else ""
        is_stm = p.vid == 0x0483 or "STMicro" in desc or "STM32" in desc
        out.append((p.device, desc, is_stm))
    out.sort(key=lambda x: (not x[2], x[0]))
    return out


class SerialTransport(Transport):
    kind = "usb"

    def __init__(self, on_line, on_status, port: str):
        super().__init__(on_line, on_status)
        self.port = port
        self.ser = None
        self._lock = threading.Lock()

    @property
    def label(self):
        return "USB " + self.port

    def start(self):
        if not HAVE_SERIAL:
            raise RuntimeError("pyserial is not installed (pip install pyserial)")
        self.ser = serial.Serial(self.port, BAUD, timeout=0.1, write_timeout=0.5)
        self.alive = True
        threading.Thread(target=self._reader, daemon=True).start()
        # "Connected" status is announced by App after the board replies as BuckCtl

    def _reader(self):
        buf = b""
        while self.alive:
            try:
                chunk = self.ser.read(4096)
            except Exception as e:
                if self.alive:
                    self.alive = False
                    self.on_status("Port lost: %s" % e, True)
                break
            if not chunk:
                continue
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("ascii", "replace").strip()
                if line:
                    self.on_line(line)
            if len(buf) > 4096:                    # garbage without newline
                buf = b""

    def send(self, line):
        if not self.alive:
            return "not connected"
        try:
            with self._lock:
                self.ser.write((line + "\n").encode("ascii", "replace"))
            return None
        except Exception as e:
            return str(e)

    def close(self):
        self.alive = False
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass


# -------------------------------------------------------------------- WiFi
class WifiTransport(Transport):
    """ESP32 bridge client. Telemetry via SSE, commands via GET /cmd.

    STM replies (both OK and ERR) are already broadcast as regular lines, so
    ack ok/err is ignored. Ack timeout and /cmd rejections are converted into
    'ERR ESP_<reason>' lines so GUI handles them identically to firmware errors.
    """
    kind = "wifi"

    def __init__(self, on_line, on_status, host: str):
        super().__init__(on_line, on_status)
        host = host.strip().rstrip("/")
        if not host.startswith("http"):
            host = "http://" + host
        self.base = host
        self.link = {}
        self._resp = None

    @property
    def label(self):
        return "WiFi " + self.base.split("//", 1)[-1]

    def start(self):
        self.alive = True
        threading.Thread(target=self._events, daemon=True).start()

    def _events(self):
        backoff = 1.0
        while self.alive:
            try:
                req = urllib.request.Request(self.base + "/events",
                                             headers={"Accept": "text/event-stream"})
                self._resp = urllib.request.urlopen(req, timeout=10)
                self.on_status("Connected " + self.label, False)
                backoff = 1.0
                event, data = None, []
                for raw in self._resp:
                    if not self.alive:
                        break
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if line == "":
                        if data:
                            self._dispatch(event, "\n".join(data))
                        event, data = None, []
                    elif line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        data.append(line[5:].lstrip())
                if self.alive:
                    self.on_status("ESP stream lost, reconnecting", True)
            except Exception as e:
                if self.alive:
                    self.on_status("ESP unreachable (%s), retry in %.0f s" %
                                   (getattr(e, "reason", e), backoff), True)
            if self.alive:
                time.sleep(backoff)
                backoff = min(backoff * 2, 8.0)

    def _dispatch(self, event, data):
        if event is None:
            self.on_line(data)
        elif event == "ack":
            parts = data.split("|", 2)
            if len(parts) >= 2 and parts[1] == "timeout":
                self.on_line("ERR ESP_STM_TIMEOUT")
        elif event == "link":
            from .protocol import parse_kv
            self.link = parse_kv("link," + data)
            self.on_line("LINK," + data)

    def send(self, line):
        if not self.alive:
            return "not connected"
        url = self.base + "/cmd?c=" + urllib.parse.quote(line)

        def go():
            try:
                with urllib.request.urlopen(url, timeout=3) as r:
                    body = r.read().decode("utf-8", "replace").strip()
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace").strip()
            except Exception as e:
                body = "ERR NET_%s" % type(e).__name__.upper()
            if body.startswith("ERR "):
                self.on_line("ERR ESP_" + body[4:].replace(" ", "_"))
        threading.Thread(target=go, daemon=True).start()
        return None

    def close(self):
        self.alive = False
        try:
            if self._resp:
                self._resp.close()
        except Exception:
            pass


# --------------------------------------------------------------- simulator
class SimTransport(Transport):
    kind = "sim"

    def __init__(self, on_line, on_status):
        super().__init__(on_line, on_status)
        self.runner = SimRunner(self.on_line)

    @property
    def label(self):
        return "Simulation"

    @property
    def sim(self):
        return self.runner.sim

    def start(self):
        self.alive = True
        self.runner.start()
        self.on_status("Simulation running", False)

    def send(self, line):
        if not self.alive:
            return "not running"
        self.runner.send(line)
        return None

    def close(self):
        self.alive = False
        self.runner.stop()
