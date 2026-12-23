# Closed-Loop Buck Converter

A 12 V to 5 V buck converter with digital cascade control on an STM32F411, a desktop GUI, and a web dashboard over MQTT.

[Results](#test-results) · [Control](#control-design) · [Desktop GUI](#desktop-gui) · [Web dashboard](#web-dashboard) · [Hardware](#hardware) · [Documentation](#documentation)

<p align="center">
  <img src="docs/img/hardware_3d_iso.png" alt="3D render of the buck converter board" width="720">
</p>

The converter uses the same inductor and output capacitor values as the common XL4015 module (47 µH, 220 µF), but replaces the control IC with a microcontroller. An outer loop regulates the output voltage and an inner loop regulates the inductor current, both computed at 20 kHz.

Developed as a project-based learning assignment in Power Electronics at the Vocational College, Universitas Gadjah Mada.

## Specifications

| Parameter | Value |
|---|---|
| Input voltage | 11.5 to 21 V design range, tested from 11 to 18 V |
| Output voltage | Adjustable up to 12 V, tested from 3.3 to 10 V |
| Output current | Tested up to 1.53 A, 5 A design target checked in simulation |
| Switching frequency | 100 kHz |
| Control loop | 20 kHz cascade PI, automatic constant-voltage and constant-current modes |
| Power stage | STP65NF06 MOSFET, MBR2045CT diode, IR2113 gate driver |
| Sensing | Resistor dividers (Vin, Vout), ACS712 (inductor current), INA219 (monitoring) |
| Protection | Overcurrent, input and output overvoltage, undervoltage lockout, sensor mismatch, watchdog |
| Interfaces | USB serial, Wi-Fi, MQTT over TLS |

## System overview

<p align="center">
  <img src="docs/img/electronic_diagram.png" alt="Block diagram of the power path, sensors, controllers and user interfaces" width="820">
</p>

- **STM32F411** runs all control and protection. It does not depend on the network.
- **ESP32-C3** forwards telemetry and a limited set of commands between the STM32 and the network.
- **Desktop GUI** connects over USB or Wi-Fi. The **web dashboard** connects through an MQTT broker.

## Test results

Measured on the board on 20 and 22 December 2026. The recordings are in [`data/`](data/README.md).

| Test | Condition | Result |
|---|---|---|
| Step response | 5 V, 10 Ω | Rise time 0.46 ms, overshoot 4.4%, settling time 1.5 ms |
| Closed-loop bandwidth | 5 V, 10 Ω | 647 Hz |
| Simulation compared with board | Setpoint step, 10 Ω | 86.6% fit |
| Line regulation | 11 to 18 V input, 5 Ω | 17.8 mV/V (ADC), 21.2 mV/V (INA219) |
| Load regulation | 0.26 to 1.53 A at 5 V | 41.5 mV/A (ADC), 65.8 mV/A (INA219) |
| Setpoint error | 3.3 to 10 V, 20 Ω | At most 0.67% (ADC), 0.40% (INA219) |
| Efficiency at 5 V | 20 Ω to 3.33 Ω | 75.2% to 91.3% |
| Efficiency at 10 V | 20 Ω | 95.8% |

Efficiency covers the power stage, gate driver, indicator LED and dividers. The microcontrollers and sensors were powered from USB and are not included. Regulation is the largest minus the smallest output voltage, divided by the tested range.

**Load variation at 5 V**

![Output voltage and efficiency against load current](docs/img/result_load.png)

**Step response at 10 Ω**

<p align="center">
  <img src="docs/img/result_step.png" alt="Measured step response with first-order model" width="640">
</p>

## Control design

The outer voltage loop sets a target for the inductor current, limited to the configured current limit. The inner current loop then adjusts the duty cycle. The gains follow from the component values and the chosen loop speeds:

| Gain | Value | Basis |
|---|---|---|
| Current loop, proportional | 0.8 | 2π × 2.7 kHz × 47 µH |
| Current loop, integral | 800 | 2π × 160 Hz × 0.8 |
| Voltage loop, proportional | 1.0 | 2π × 720 Hz × 220 µF |

Candidate gains were compared by running the actual firmware control code against a converter model. Set B responds faster but keeps oscillating when the capacitor is 20% below nominal with low ESR, so set A is used.

![Simulated load step for two gain sets](docs/img/result_simulation.png)

See [KONTROL.md](docs/KONTROL.md) for the full design and tolerance tests.

## Desktop GUI

![Buck Monitor, Monitor tab](docs/img/gui_monitor.png)

Requires Python 3. Simulation mode works without any hardware.

```bash
pip install pyserial matplotlib
python gui/buck_monitor.py --sim   # simulation
python gui/buck_monitor.py         # choose USB or Wi-Fi in the header
```

| Tab | Purpose |
|---|---|
| Monitor | Live voltage, current and duty plots, diagnostics, CSV recording |
| Control | Setpoints, protection limits, gains, saved profiles, command terminal |
| Scope | Step tests from the 20 kHz capture buffer, with rise time, overshoot and settling time |
| Ident | Averaged step response and transfer function fit |
| Calibration | Guided sensor calibration |
| Log | Fault history and export |

The **OFF** button is always visible and also responds to `Esc`.

<details>
<summary>More screenshots</summary>

| Control | Scope |
|---|---|
| ![Control tab](docs/img/gui_kontrol.png) | ![Scope tab](docs/img/gui_scope_compare.png) |
| **Calibration** | **Fault diagnosis** |
| ![Calibration tab](docs/img/gui_kalibrasi.png) | ![Fault diagnosis](docs/img/gui_fault.png) |

</details>

## Web dashboard

A [live page](https://buck-monitor-web.vercel.app), with its source in [`web/buck-monitor-web/`](web/buck-monitor-web/README.md), that connects to the MQTT broker over a secure WebSocket. It requires a broker account and also has a simulation mode. Remote commands are limited to basic operation, so control gains cannot be changed from the web.

Broker setup, topics and access rules are described in [MQTT.md](docs/MQTT.md).

## Hardware

| Top | Bottom |
|---|---|
| ![PCB top view](docs/img/hardware_3d_top.png) | ![PCB bottom view](docs/img/hardware_3d_bottom.png) |

The [3D model](hardware/buck_converter_3d.stl) can be rotated directly on GitHub.

## Repository structure

```
gui/        Desktop GUI (Buck Monitor 2.0)
web/        Web dashboard
tools/      MQTT command test
data/       Test recordings and result tables
docs/       Design notes, protocol, setup guides, images
hardware/   3D model of the board
```

Firmware source, automated tests, schematics and KiCad files are kept private and are not part of this repository.

## Documentation

| Document | Content |
|---|---|
| [KONTROL.md](docs/KONTROL.md) | Control loop design and verification |
| [PROTOCOL.md](docs/PROTOCOL.md) | Serial, Wi-Fi and MQTT protocol |
| [MQTT.md](docs/MQTT.md) | Broker setup and troubleshooting (in Indonesian) |
| [HARDWARE_5A.md](docs/HARDWARE_5A.md) | Readiness analysis for 5 A operation |
| [PROGRESS.md](PROGRESS.md) | Engineering log |
