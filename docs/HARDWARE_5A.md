# Hardware Readiness for 5 A (Raspberry Pi)

Firmware 1.4 can regulate 5 A in simulation (see [KONTROL.md](KONTROL.md)).
This document checks whether the **PCB and components** can handle 5 A continuously.
Sources: the KiCad PCB file (`hardware/kicad/buck_converter.kicad_pcb`, parsed automatically),
component list, and thermal/loss estimates. Component ratings written from memory are marked
*not yet verified against datasheet*.

Operating point: Vin 12 V, Vo 5.2 V, Io 5 A, PWM 100 kHz, duty ~0.48.

## Summary

| Part | Status | Reason |
|---|---|---|
| F1 6 A (input path) | OK | input current ~2.5 A at 26 W output |
| J1, J4 (9.5 mm terminals) | OK | high-current barrier terminal blocks |
| ACS712-20A, INA219 10 mohm shunt | OK | 0.03 W and 0.25 W dissipation |
| Q2 STP65NF06 | needs small heatsink | ~0.6 W (conduction + switching at 100 kHz) |
| D1 MBR2045CT | **heatsink required** | ~1.3 W; bare TO-220 rises ~80 °C above ambient |
| C9 470 uF radial 8 mm (input) | **at risk** | 2.5 A RMS ripple current, well above 8 mm capacitor rating |
| L1 47 uH toroid (16 mm footprint) | **measure** | 5.35 A peak current; saturation and DCR unknown |
| VOUT net traces | **verify in KiCad** | contains 0.6 mm segments and only 28 mm2 copper pour |

## Input Capacitor C9

A buck converter draws pulsed input current. RMS ripple current in the input capacitor:

```
Irms = Io x sqrt(D (1 - D)) = 5 x sqrt(0.48 x 0.52) = 2.5 A
```

An 8 mm radial electrolytic capacitor is typically rated around 0.5–1 A RMS. At 2.5 A it
will overheat, degrade rapidly, and potentially bulge. This is not C1 (which is locked by
assignment specs), so it may be upgraded: add parallel input capacitance (low-ESR electrolytic
rated >= 25 V and/or 10 uF X7R ceramics close to Q2/D1), or use a 12 V supply with short
leads. Monitor C9 temperature during 3, 4, and 5 A tests.

## Inductor L1

- Peak current: 5 A + ripple/2 = 5.35 A at 100 kHz (5.87 A at 40 kHz).
- A 16 x 8 mm toroid footprint is quite compact for 5 A. Near saturation, inductance drops
  and current ripple rises. Firmware has been tested stable down to -20 % L, but severe
  saturation pushes peak current into the AWD trip threshold (ILIM + 1.5 A = 7 A).
- Check without an oscilloscope: in the Scope tab, compare *Peak per tick* against *Average*.
  A widening gap that grows disproportionately with current indicates core saturation.
- DCR loss is unknown. At 40 mohm, 5 A dissipates 1 W in L1.

## Semiconductors and Cooling

| Component | Loss (est.) | Calculation basis |
|---|---|---|
| D1 MBR2045CT | ~1.3 W | Vf ~0.5 V x 5 A x (1 - D); Vf not yet verified |
| Q2 conduction | ~0.3 W | hot Rds(on) ~26 mohm x 5^2 x D; not yet verified |
| Q2 switching | ~0.3 W | 0.5 x 12 V x 5 A x ~100 ns x 100 kHz (22 ohm gate resistor) |
| L1 DCR | ~1 W | assumed 40 mohm |
| C9 ESR | 0.6–1.2 W | 2.5^2 x 0.1–0.2 ohm |
| Shunt + ACS712 | ~0.3 W | |
| **Total** | **~4 W** | ~86 % efficiency at 26 W output |

A bare TO-220 package has ~60 °C/W thermal resistance: D1 rises ~80 °C above ambient. A small
clip-on heatsink (~20 °C/W) cuts this down to ~25 °C rise. Q2 should also get a heatsink.

## PCB Traces

Parsed from the KiCad PCB file. All power nets have copper pours on B.Cu, but also include
narrow trace segments:

| Net | Trace width | Copper pour |
|---|---|---|
| VOUT | 0.6–3.0 mm | 28 mm2 |
| VOUT_M (shunt -> J4) | 3.0 mm | - |
| NodeSW | 0.6–1.0 mm | 67 mm2 |
| F_VIN | 0.8–2.0 mm | 76 mm2 |
| GND | 0.8 mm | 10 932 mm2 |

Temperature rise for 1 oz external copper traces at 5 A (IPC-2221):

| Width | 0.6 mm | 0.8 mm | 1.0 mm | 2.0 mm | 3.0 mm |
|---|---|---|---|---|---|
| Temp rise | ~124 °C | ~77 °C | ~53 °C | ~17 °C | ~9 °C |

Narrow segments carrying only sense signals (VO_MEAS, VS to IR2113) are fine.
Check in KiCad whether any < 2 mm segment sits **in the main load current path**
(L1 -> ACS712 -> shunt -> J4) or switch node (Q2 -> L1 / D1). If so, reinforce it with
heavy solder or copper wire along the trace.

## Raspberry Pi

- **VSET 5.2 V** compensates for cable drop. A 1 m USB cable at 3 A can drop ~0.3 V;
  use a short, thick cable. The board has no remote voltage sensing.
- **Pi 5 over USB-C:** this board does not negotiate USB-PD. Pi 5 still boots,
  but limits its USB port current (~600 mA) unless `usb_max_current_enable=1` is set in
  `config.txt` (check official Raspberry Pi documentation). Pi 4 does not require PD.
- **OVP 6.5 V** in preset: on an abrupt 5 A load dump, Vo can briefly spike to 6.3 V
  (nominal) or 7 V (tolerance corner). OVP shuts down output if high voltage lasts > 1 ms.
- Connect the Pi while output is **OFF**, then turn ON: soft start (SLEW 8 V/s) ramps
  voltage smoothly in ~0.65 s without inrush current into the Pi's input capacitors. Shut
  down the Pi cleanly before turning output OFF.

## Step-Up Test Sequence Toward 5 A

1. 1 A into a 5 ohm resistive load at 100 kHz. Record D1, Q2, L1, C9 temperatures after 5 min.
2. Step up to 2, 3, 4, then 5 A (1.04 ohm load at 5.2 V, rated >= 30 W). Stop if any
   component exceeds 80 °C, or if the gap between *Peak per tick* and *Average* jumps sharply.
3. Capture load-step response in the Scope tab (26 ms window) and compare against
   `docs/img/kontrol_v13_vs_v14_pi.png`.
4. Only after passing those steps, connect the Raspberry Pi.
