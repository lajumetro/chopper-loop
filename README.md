# Closed-Loop Buck Converter

Asynchronous buck converter built around **the same L and C as the XL4015 module** (47 uH,
220 uF), replacing the dedicated control IC with a microcontroller running cascaded digital
control (an inner current loop inside an outer voltage loop) at 20 kHz. Target application:
**powering a Raspberry Pi at 5 V up to 5 A** from a 12 V supply. This package also includes
a WiFi bridge and a desktop GUI for monitoring, tuning, calibration, and step-response testing.

![Buck Monitor GUI, Monitor tab](docs/img/gui_monitor.png)

| | |
|---|---|
| Input | 11.5 to 21 V (default UVLO 10 V, input OVP 21 V for IR2113 VCC) |
| Output | 0 to 12 V, ILIM 0.1 to 6 A, automatic CV/CC mode |
| Power stage | STP65NF06 high-side MOSFET (IR2113 + bootstrap), MBR2045CT catch diode, L1 47 uH, C1 220 uF |
| Sensing | STM32 ADC for Vin/Vo, ACS712-20A for iL, INA219 (10 mohm shunt) as independent reference |
| Control | 20 kHz cascaded average-current-mode (voltage loop -> current reference clamped to ILIM -> current loop), load-current estimation via C dVo/dt, Vo and Vin feed-forward; PWM 10 to 100 kHz (default 100) |
| Protection | Peak OCP via ADC analog watchdog (SD asserted in ISR, ~8 us latency), average OCP, output/input OVP, UVLO, stall, bootstrap, sensor mismatch, comm watchdog, IWDG |
| Interfaces | USB CDC, checksummed UART to ESP32-C3, web dashboard + Server-Sent Events, MQTT over TLS |

> **Status:** firmware 1.4, ESP bridge, and GUI 2.0 compile cleanly and pass all automated
> tests (simulation and firmware-in-the-loop), but **have not yet been flashed to the board**.
> Hardware was last tested with firmware 1.1. MQTT support was added to the ESP bridge on
> 2026-12-20 and runs on hardware over a campus WiFi access point (2026-12-21). See [PROGRESS.md](PROGRESS.md) for the
> bring-up sequence and [docs/MQTT.md](docs/MQTT.md) for EMQX Cloud setup.

## Architecture

```
              USB CDC (plain text)                 UART 115200, <line>*HH
   PC  <------------------------------>  STM32F411  <-------------------->  ESP32-C3
 Buck Monitor                           buck_ctrl.ino                      esp_bridge.ino
  (Tkinter)    <----- HTTP /cmd + SSE /events (WiFi) -------------------->  web dashboard
                                            |
                         TIM1 PWM PA8 -> IR2113 -> Q2 -> L1/C1 -> load
                         ADC1 + DMA (Vo, iL, Vin), INA219 (I2C)
```

- **The STM32 owns all control and protection.** The ESP only forwards whitelisted commands
  and broadcasts telemetry. Even if the ESP crashes or sends garbage, checksum framing rejects
  it and the converter keeps running safely.
- Protocol source of truth: [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Control Design

With L and C locked, one physical limit governs everything: during a load step dI, the 220 uF
capacitor supplies the current deficit until the controller reacts
(dV ~ dI x t_react / C, roughly 1 V per 100 us at 2 A). A Raspberry Pi flags undervoltage
below ~4.63 V. Firmware 1.3 (voltage PI at 4 kHz) reacted in ~1 ms, so a Pi load step
dropped Vo down to 3.2 V.

Firmware 1.4 uses **cascaded average-current-mode control at 20 kHz**. Load steps are detected
via C dVo/dt within a single tick (50 us), the current loop immediately ramps up iL, and
current limiting is built directly into the structure (current reference clamped to ILIM;
short circuits are held safely in CC).

![v1.3 vs v1.4 on Raspberry Pi load profile](docs/img/kontrol_v13_vs_v14_pi.png)

| Pi Profile (VSET 5.2 V, ILIM 5.5 A) | v1.3 @ 40 kHz | v1.3 @ 100 kHz | **v1.4 @ 100 kHz** |
|---|---|---|---|
| 0.4 -> 2.5 A, Vmin | 3.23 V | 4.58 V | **4.76 V** |
| 2.5 -> 0.4 A, Vmax | 6.58 V | 6.10 V | **5.68 V** |
| 0.4 -> 5.0 A | Vmin 2.51 V | OCP trip | **Vmin 4.30 V, no fault** |
| Settling time (+-0.1 V) | ~25 ms | ~5 ms | **0.6–3.4 ms** |

The curves above come from the **actual** `ctrlISR()` implementations of both versions running
in the firmware-in-the-loop harness, not a separate simplified simulation. Design rationale,
component-tolerance corner tests (C, ESR, L +-20 %), and remaining limitations are documented
in [docs/KONTROL.md](docs/KONTROL.md). Board readiness for continuous 5 A operation (input
capacitor, inductor, PCB traces, cooling) is covered in [docs/HARDWARE_5A.md](docs/HARDWARE_5A.md).

## GUI (Buck Monitor 2.0)

```
pip install pyserial matplotlib
python gui/buck_monitor.py            # choose USB / WiFi / Simulation in the header
python gui/buck_monitor.py --sim      # launch directly into simulator, no board needed
python gui/tools/install_shortcut.py  # Windows: shortcut with icon on Desktop + Start Menu
```

**Simulation** mode runs the same plant model used in automated tests, allowing all features
to be explored without hardware—including current-based load presets (0.5 / 2.5 / 5 A) that
emulate a Raspberry Pi. USB mode lists only STM32 ports and waits until the board identifies
itself as BuckCtl firmware before marking the link connected.

| Tab | Contents |
|---|---|
| Monitor | 6 KPI cards, synchronized V/I/duty plots with crosshair, animated circuit diagram, live diagnostics (fault diagnosis, sensor offsets, bootstrap, duty saturation, ADC/INA219 mismatch), CSV recording |
| Control | setpoints, protection thresholds, cascade gains, **Raspberry Pi preset** (5.2 V, ILIM 5.5 A, OVP 6.5 V, 100 kHz), JSON profiles, command terminal with history |
| Scope | step testing via the 20 kHz firmware capture buffer (26 ms to 2 s windows), automated step metrics (rise, overshoot, settling, steady-state error, noise), reference overlay, PNG/CSV export, automatic fault blackbox |
| Calibration | 5-step guided wizard (ZERO, CAL VOZ, CAL VO, CAL VI, CAL IA) with preconditions checked live from telemetry |
| Log | fault history, message filters, log export |

The **OFF (Esc)** emergency stop button is always visible. Ctrl+1 through 5 switch tabs,
and F5 reads parameters. Active faults display a red banner with a CLR button. An automatic
heartbeat keeps the firmware comm watchdog satisfied. Dark and light themes are included.

![Scope: 5 -> 7 V step in 26 ms window, default Kpv 1 (green) vs Kpv 0.3 (blue)](docs/img/gui_scope_compare.png)

| | |
|---|---|
| ![Calibration](docs/img/gui_kalibrasi.png) | ![Fault OCP_PEAK + diagnosis (10 kHz PWM intentionally set, ripple hits AWD threshold)](docs/img/gui_fault.png) |
| ![Control](docs/img/gui_kontrol.png) | ![Light theme](docs/img/gui_monitor_light.png) |

## Hardware

A detailed readiness analysis for continuous 5 A output is in [docs/HARDWARE_5A.md](docs/HARDWARE_5A.md).
Schematics and editable KiCad source files are kept private; below are the 3D PCB renders
and an interactive 3D model:

- **[Interactive 3D Model (STL)](hardware/buck_converter_3d.stl)** — open this link on GitHub to rotate and zoom the 3D PCB model directly in your browser.

![3D PCB Preview of Closed-Loop Buck Converter (isometric view)](docs/img/hardware_3d_iso.png)

| | |
|---|---|
| ![Top view (THT components & modules)](docs/img/hardware_3d_top.png) | ![Bottom view (SMD components & silkscreen)](docs/img/hardware_3d_bottom.png) |

## Structure

> Note: This public repository includes the desktop GUI source code (`gui/`), documentation,
> and 3D PCB previews/model. Firmware source code (`firmware/`), test harnesses (`tests/`),
> and KiCad schematic/source files are kept private.

```
gui/buck_monitor.py              GUI entry point (run with --sim for simulation mode)
gui/buckgui/                     app, tabs, widgets, transport (USB/WiFi/sim), sim, analysis, report
gui/assets/, gui/tools/          icon assets (buck.ico/png) and Windows shortcut installer
gui/captures/                    sample fault CSV captures
gui/legacy/                      archived GUI 1.x
docs/KONTROL.md                  cascaded control loop design and verification
docs/HARDWARE_5A.md              5 A hardware readiness analysis
docs/PROTOCOL.md                 serial, WiFi, and MQTT protocol specification
docs/MQTT.md                     EMQX Cloud setup, topics, ACLs, and hardware test
docs/img/                        GUI screenshots, control plots, and 3D PCB renders
hardware/buck_converter_3d.stl   interactive 3D PCB model (Binary STL)
PROGRESS.md                      engineering log and hardware bring-up history
```
