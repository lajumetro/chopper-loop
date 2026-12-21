# buck_ctrl Serial Protocol (Firmware 1.4)

Source of truth: header comments in `firmware/buck_ctrl/buck_ctrl.ino`. The exact same
constants, parser, and limits are used by the GUI in `gui/buckgui/protocol.py`.
`tests/test_python.py` verifies both stay in sync (clamp bounds, fault list, ESP whitelist,
STEP_MAX, DMAX, default gains).

## Physical Layer

| Port | Location | Line format |
|---|---|---|
| USB CDC | Black Pill USB-C connector, VID 0x0483 | plain text, `\n`-terminated |
| USART2 | PA2 (TX) / PA3 (RX) to ESP32-C3 GPIO20 / GPIO21 | `<payload>*HH\n` |

Both run at 115200 8N1. Commands are case-insensitive. Replies are always `OK ...` or
`ERR <code>`, sent only to the originating port. Telemetry and events go to both ports.

### ESP Port Framing

`HH` = sum of all payload bytes mod 256, formatted as two uppercase hex digits.

```
PING*2E      ->  PONG*34
```

Incoming lines without a checksum or with an invalid checksum are dropped and counted
(`PAR uerr=`). This includes ESP32-C3 ROM boot logs arriving on GPIO21 at startup, so boot
garbage is never executed as commands. Outgoing lines that do not fit in the TX buffer are
dropped cleanly as whole lines (`PAR udrop=`), never truncated mid-line.

## Commands

| Command | Range | Description |
|---|---|---|
| `ON` / `OFF` / `CLR` | | output on, off, clear fault. ON is rejected during fault, invalid ACS sensor, or Vin < UVLO |
| `VSET <V>` | 0 to 12 | output voltage setpoint, ramped at SLEW rate |
| `ILIM <A>` | 0.1 to 6 | CC current limit. Analog watchdog threshold = ILIM + 1.5 A |
| `SLEW <V/s>` | 0.1 to 100 | setpoint ramp rate |
| `VLOOP <kp>` | 0 to 5 A/V | outer voltage loop: current reference per volt of error, default 1.0 |
| `ILOOP <kp> <ki>` | kp 0 to 5 V/A, ki 0 to 10000 V/(A s) | inner current loop, default 0.8 800 |
| `CFF <k>` | 0 to 2 | capacitor-current C dVo/dt feed-forward weight, default 1.0 (see KONTROL.md) |
| `FREQ <Hz>` | 10000 to 100000 | PWM frequency, only while OFF (`ERR OUTPUT_ON`), default 100000 |
| `OVP <V>` / `UVLO <V>` | 3 to 13 / 7 to 18 | output overvoltage / input undervoltage thresholds |
| `RATE <ms>` | 20 to 5000, 0 = off | `DAT` telemetry period |
| `WDT <ms>` | 200 to 60000, 0 = off | comm watchdog: if idle for this period, output turns OFF with `COMM_TIMEOUT` |
| `ZERO` | | zero ACS712 offset. Only while OFF with zero load current |
| `CAL VOZ [V]` | reference < 2 V | PA0 offset in ADC counts. Defaults to INA219 if omitted. Run before `CAL VO` |
| `CAL VO [V]` | Vo > 1 V | output voltage gain. Defaults to INA219 if omitted |
| `CAL VI <V>` | Vin > 3 V | input voltage gain, reference value required |
| `CAL IA [A]` | current > 0.3 A | ACS712 gain. Defaults to INA219 if omitted |
| `STEP <V>` | \|dV\| <= 3 V, RUN only | instant setpoint step without ramp, triggers recorder |
| `CAP` | | recorder status |
| `CAP ARM [div] [pre]` | div 1 to 100 | record every `div` ticks (20 kHz / div), `pre` pre-trigger samples |
| `CAP TRIG` / `CAP DUMP` / `CAP OFF` | | manual trigger, stream buffer, disable |
| `GET` | | reply with `PAR,...` |
| `PING` / `ID` / `RESET` | | `PONG`, firmware info, MCU reset |

`ERR` codes: `CMD`, `ARG`, `RANGE`, `BUSY` (already RUN, or dump in progress),
`NOT_IDLE`, `NOT_RUN`, `OUTPUT_ON`, `STEP_TOO_BIG`, `NOT_ARMED`, `CAP_NOT_READY`,
`ADC_CLIP`, `NEED_V>1`, `NEED_V<2`, `NEED_V>3`, `NEED_I>0.3`. `ON` can also reject with
`FAULT` (send CLR first), `SENSOR` (ACS invalid), or `UVLO` (Vin < UVLO).

## Outputs

### Telemetry

```
DAT,ms,state,mode,fault,vset,ilim,vin,vout,i_acs,v_ina,i_ina,p_out,duty%
```

`state`: 0 IDLE, 1 PRECHARGE, 2 RUN, 3 FAULT. `mode`: 0 CV, 1 CC.
`fault`: index into the fault table below.

### Events

```
EVT,STATE,<IDLE|PRECHARGE|RUN|FAULT>
EVT,FAULT,<code>,<name>
EVT,TRIP,peak=,avg=,lim=,zero=,ipk=,iavg=,itrip=,vo=,duty=,st=
EVT,CAP,DONE,reason=<MANUAL|STEP|FAULT>,n=<samples>
```

`EVT,TRIP` follows `FAULT OCP_PEAK`. `peak`/`avg`/`lim`/`zero` are raw ACS ADC counts
(last 3 scans in DMA buffer at trip), and `ipk`/`iavg`/`itrip` are in amperes. Interpretation:
high `ipk` with near-zero `iavg` means a single noise spike; high `iavg` means real overcurrent.

| Code | Fault | Trigger condition |
|---|---|---|
| 1 | `OVP_OUT` | Vo > OVP for 1 ms |
| 2 | `OCP_PEAK` | single ACS ADC sample > ILIM + 1.5 A (analog watchdog, SD set in ISR) |
| 3 | `OCP_AVG` | average current > ILIM + 0.5 A for 20 ms |
| 4 | `UVLO_IN` | Vin < UVLO for 10 ms |
| 5 | `OVP_IN` | Vin > 21 V for 2 ms (IR2113 VCC rating) |
| 6 | `SENSOR` | invalid current sensor reading |
| 7 | `SENSE_MISMATCH` | ADC and INA219 differ by > 1.5 V |
| 8 | `COMM_TIMEOUT` | WDT enabled and no command received in time |
| 9 | `STALL` | max duty with no current and Vo stuck > 1 V below setpoint for 500 ms |
| 10 | `BOOTSTRAP` | Vin - Vo < 11 V too long; bootstrap capacitor cannot recharge |

### Parameters (`GET`)

```
PAR,vset=,ilim=,slew=,freq=,kpv=,kpi=,kii=,cff=,ovp=,uvlo=,rate=,wdt=,
    gvo=,vooff=,gvi=,gia=,acszero=,acsdiv=,ina=,isr=,uerr=,udrop=
```

`isr` = longest `ctrlISR` execution time since the previous `GET`, in microseconds (measured
with the DWT cycle counter). Control period is 50 us; GUI warns above 60 %.

### Recorder (Scope)

The recorder runs inside the 20 kHz control ISR: 1024 samples at 20 kHz / div. From boot it
remains armed as a fault blackbox (div 4 = 10 kHz, ~100 ms pre-trigger) and freezes on fault.
GUI presets: div 1 / 4 / 20 / 80 = 26 ms / 102 ms / 512 ms / 2 s. Un-dumped captures are
never silently overwritten.

```
CAP,HDR,n=,hz=,pre=,reason=,fault=,vset=,ilim=,kpv=,kpi=,kii=,cff=,freq=
CAP,<k>,<vo mV>,<ia mA>,<ipk mA>,<vref mV>,<duty 0.01%>
CAP,END
```

`k` = sample index relative to trigger (negative = pre-trigger). `ipk` = highest ACS sample
in the single-tick ADC window, distinguishing spikes from average current.

Step-test sequence used by the GUI:

1. `CAP ARM <div> <pre>`
2. wait for `pre` samples to fill (`pre x div / 20000` s)
3. `STEP <V>`
4. wait for `EVT,CAP,DONE`
5. `CAP DUMP`

## WiFi Bridge (ESP32-C3)

The ESP performs no power control: it forwards commands and broadcasts STM32 lines.
Only commands in the `ALLOWED[]` whitelist (`esp_bridge.ino`) are forwarded, one command
in flight at a time (queue depth 8, 800 ms timeout).

| Endpoint | Contents |
|---|---|
| `GET /` | web dashboard (`web_page.h`) |
| `GET /events` | Server-Sent Events stream (see below) |
| `GET /cmd?c=VSET%205` | `Q <id>` (queued) or `ERR <reason>` |

```
data: <raw STM32 line>
event: ack    data: <id>|ok|err|timeout|<reply>
event: link   data: online=,rx=,bad=,tx=,to=,q=,sse=,rssi=,ip=,sta=
```

The desktop GUI (`transport.py`, WiFi mode) translates `timeout` acks and `/cmd` rejections
into `ERR ESP_<reason>` lines so they are handled identically to firmware rejections.

ESP USB console (115200): STM32 commands are forwarded verbatim, plus `!stat`, `!mon`,
`!wifi`, and `!help`.

## MQTT Bridge (ESP32-C3)

MQTT is an additional ESP-side transport. It does not change the STM32 UART
protocol. Commands received from MQTT enter the same queue as web and USB
commands, so checksum framing, one-command-in-flight behavior, `OFF` priority,
latest-value coalescing, and the 800 ms reply timeout remain unchanged.

The prepared broker is EMQX Cloud Serverless over TLS port 8883 with spend limit
0. Setup, ACLs, payload examples, and hardware test steps are in
[MQTT.md](MQTT.md).

| Topic | Direction | QoS | Retained |
|---|---|---:|---|
| `buck/buck01/telemetry` | ESP to client | 0 | No |
| `buck/buck01/status` | ESP to client | 0 | Yes |
| `buck/buck01/event` | ESP to client | 0 | No |
| `buck/buck01/params` | ESP to client | 0 | Yes |
| `buck/buck01/cmd` | Client to ESP | 1 | No |
| `buck/buck01/ack` | ESP to client | 0 | No |
| `buck/buck01/availability` | ESP to client | 1 | Yes |

Command envelope:

```json
{"id":"mqttx-0001","cmd":"VSET 5.2"}
```

Ack envelope:

```json
{"id":"mqttx-0001","cmd":"VSET 5.2","result":"ok","reply":"OK VSET 5.200"}
```

MQTT command whitelist: `ON`, `OFF`, `CLR`, `VSET`, `ILIM`, `SLEW`, `GET`, and
`PING`. Retained commands are rejected. Telemetry is compact JSON at 2 Hz
(`MQTT_TELEMETRY_MS`) to keep the EMQX free traffic quota low.
