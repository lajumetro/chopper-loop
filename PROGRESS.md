# Progress: Power Electronics (closed-loop buck, STM32F411)

Last updated: 2026-12-21. Handover notes for the next agent.
Clearly mark what is already proven on hardware and what is only an estimate.

## HANDOVER 2026-12-21, session 4 (read this first)

**MQTT bridge + web dashboard: working on hardware**
- ESP32-C3 publishes to EMQX Cloud Serverless (TLS 8883); web dashboard at buck-monitor-web.vercel.app
  (separate repo `buck-monitor-web`, sign-in screen, light theme default). Details: docs/MQTT.md.
- Root cause of "ESP offline / telemetry lost": the radio link ESP <-> laptop Windows hotspot dropped large
  frames (ping loss 2% @32 B, 20% @512 B, 95% @1000 B, 100% @1400 B). Moving the ESP to the campus
  UGM-IoT access point (WPA2/3-Personal, 2.4 GHz) fixed it immediately. Avoid the laptop hotspot.
- A Cloudflare WARP / MTU theory was tested and disproved (stalls persisted with WARP off; a 60 s MQTT-TLS
  soak test on 8883 from the laptop was clean). `WIFI_STA_MTU 1280` in config.h came from that theory; harmless.
- Firmware fixes in esp_bridge (local only, firmware/ is git-ignored):
  - loop() read `now` before linkRead(), so `now - lastRx` underflowed, STM32 flapped offline/online and a
    GET->PAR->GET storm (~28/s) flooded UART and MQTT. Fixed.
  - Publishing moved to a dedicated task fed by a queue (loop never blocks on TLS); telemetry 2 Hz;
    status publish rate-limited; HTTP served while MQTT is online; no GET on every reconnect.
  - Diagnostics without USB: `http://<esp-ip>/mqtt` (connect/disconnect counts, session length, publish
    latency, TLS/socket/CONNACK errors, WiFi drops + reason, heap, uptime, reset reason). Same via `!mqtt`.
  - Status LED (SuperMini GPIO8): fast blink = joining WiFi, slow blink = WiFi up / MQTT down, solid = online.
- Host test `test_link` had been broken since MQTT was added (extract.py grabbed the `finish` prototype,
  MQTT stubs missing). Fixed; all tests pass.
- Still open: OCP_PEAK on Start with a pod at ILIM 1 A (set ILIM 2.5-3 first); ILIM is not stored across
  power cycles.

## HANDOVER 2026-12-08, session 3 (read this first)

**Status at end of session 2e/3**
- Proven on hardware: start-up; charging a phone/pod at up to 2 A stable; WiFi AP SMARTBUCK (TX power 8.5 dBm);
  web commands reach the STM32. The earlier "no reply from STM32 (timeout)" was a hardware/connection fault, fixed.
- Raspberry Pi 5 as load: reaches the desktop, dies when opening Firefox. No STM32 fault, GUI current max ~1 A.
  Tried ILIM 5.5, VSET 5.2, Longwei / 12V 2A adapter / 12V 30A PSU: same. Cause NOT proven. Leading hypothesis:
  momentary undervoltage at the Pi pins during fast load steps (loop transient and/or USB-C cable drop), invisible
  in 100 ms telemetry. Pi 5 officially needs USB-C PD 5V 5A. Owner stopped here; treat as a known limitation.
  If resumed: on the Pi `watch -n 0.2 vcgencmd pmic_read_adc EXT5V_V` vs GUI Vo, `dmesg -w` for
  "Undervoltage detected", `CAP ARM 200 1000` then `CAP TRIG` right after the Pi dies, try a short thick
  cable or GPIO 5V pins, resistor test (2 ohm >= 25 W -> ~2.5 A) to prove steady current.
- ILIM/VSET are not stored: every power cycle returns ILIM to 1 A (repeatedly confused the owner). Candidate:
  `SAVE` command to flash, or default ILIM 3.
- Not yet verified on hardware: 2d/2e AWD spike filter at ILIM 3, INA219 recovery + `ina_ok`, ESP queue
  coalescing / OFF-first, PAR `urx=`.

**Repository (2026-12-07/08)**
- Project moved to `PBL-Hardware\Code\v.1 aman\` (old `Electronics Design\REVISI_1\Program\` is empty; delete).
  GUI shortcuts (project + Desktop) point to the new folder. Claude memory copied to the new project folder.
- KiCad copied to `hardware/kicad/buck_converter.*` (renamed, internal sheetfile/project refs updated, NOT yet
  opened in KiCad to confirm), old designs in `hardware/archive/`, PDFs in `hardware/`.
- WiFi password moved to `firmware/esp_bridge/secrets.h` (git-ignored, `secrets.example.h` as template);
  `config.h` uses `__has_include`. ESP build identical size 1,037,795 B. All tests pass in the new folder.
- Owner later edited `.gitignore` to keep firmware/, tests/, hardware/kicad etc. private (local only) and
  translated docs to English. Respect that choice.
- Repo name chosen by owner: around "chopper" (suggested `chopper` or `smart-chopper`). Not uploaded by Claude.

**Next plan: IoT dashboard (not started)**
- Method: MQTT. ESP in AP+STA (keep local AP dashboard as fallback), publish to a broker.
- Suggested stack: Mosquitto + Node-RED on the owner's Raspberry Pi 5; later InfluxDB + Grafana for history.
  Remote access via Tailscale or Cloudflare Tunnel (no router port forwarding). Alternatives: ThingsBoard,
  Blynk / Arduino Cloud (faster, less "own").
- Topics: `chopper/<id>/telemetry` (1 Hz, not 10 Hz), `chopper/<id>/status` (LWT online/offline),
  `chopper/<id>/cmd` + `chopper/<id>/ack` (reuse ESP command queue, whitelist and ack/timeout), `chopper/<id>/fault`.
- Safety: broker auth (TLS over internet), clamp VSET/ILIM for remote commands, confirm remote ON,
  enable STM32 `WDT` so output shuts off if the link drops.
- First step when resuming: add MQTT client to esp_bridge (credentials in secrets.h) + a Node-RED flow,
  plus a host test in test_link for the MQTT command path.

## HANDOVER 2026-12-04, session 2d (read this first)

Board with firmware 2c: start-up succeeded (owner). 11:03 OCP_PEAK while charging a device at ILIM 1 A: the loop
did hold 1 A (CC, Vo dropped to 4.5 V), ripple + noise hit AWD 2.5 A. Suggestion: ILIM 3. 11:06 with ILIM 3:
device plugged in, Vo recovered to 5.0 V at ~1.9 A (ACS) in ~3 ms, then ~40 ms normal, tripped on a single sample
4.59 A (threshold 4.49). Theoretical ripple 0.7 App (peak ~2.25 A); occasional 3.3-4.0 A samples = noise. At ILIM >= 2.5
the "ignore one" filter is off, and the 2c physical limit used on-time 2 d / f (2.7 A at d 46 %) so the spike slipped through.
Fix: window on-time = d / f (edge-aligned PWM, 8.16 us window < 10 us period; general formula n periods +
remainder for PWM > 122 kHz). Limit becomes ~1.65 A at 100 kHz. Harness 7b3 (100 kHz only; at 40 kHz a 2.7 A jump
is physically possible): +2.7 A spike at 1.9 A load does not trip, short circuit at ILIM 3 is still held/trips.
Old limit failed 7b3. All tests pass, firmware 67,860 B, not yet flashed.
Note: the `ina` column in telemetry is stuck at 1.684 A across all rows (even at ~0 load), INA219 appears to have stopped
being read/updated; not yet investigated. ACS noise on PA1 (+1.5..2.7 A spikes) is worth damping in hardware (RC on PA1).
ESP bridge: code unchanged for 2b-2d (BREF is already in the whitelist), but the ESP on the board still has an old build ->
needs reflashing. `config.h` is now AP `SMARTBUCK` / WPA2, password filled in by owner; STA is still empty (AP only,
http://192.168.4.1). Compile OK 1,036,801 B. Not yet flashed.

Session 2e:
- INA219 "stuck": when an I2C read failed, firmware previously kept sending the old vIna/iIna. Now:
  - `i2cRecover()` (9 SCL pulses + STOP) every 1 s retry.
  - Values are zeroed on failure.
  - DAT gets a 15th field `ina_ok`.
- GUI: current tile shows "INA x A · ACS x A · ILIM". INA graph is blanked when unreadable. `ina_valid()` in tabs.py, `Dat.ina_ok` (-1 = old firmware).
- Web ESP: INA shows "--" when ina_ok=0.
- Tests pass. STM32 68,260 B, ESP 1,037,181 B. Not yet flashed.
- WiFi (owner): AP SMARTBUCK is visible, but Windows says "can't connect" while ESP is mounted on the PCB. When ESP is removed from the PCB (USB power), it can connect.
- From kicad_pcb:
  - ESP 5V pin (U3) is on net `5V_SU`, shared with Black Pill pin 21, ACS712 Vcc, J3 pin 1, C16 100 uF, and J2 pin 2.
  - Powered by L7805 (net `5V`) through jumper J2 (PSU_LUAR).
  - There is a "nono" F.Cu/B.Cu keepout at x 187..213, y 87.7..93.9 (ESP is at 200.5, 79.9).
- `WIFI_TX_POWER` 8.5 dBm enabled in config.h. This is a classic SuperMini C3 symptom: association fails at full TX power, worsened near ground planes.
- Not yet proven. Next tests:
  - Compare buck OFF vs ON.
  - Measure 5V_SU while connecting.
  - Check that no metal/L1/heatsink is near the antenna.
  - Flash the ESP while detached from the PCB, so USB does not fight 5V from the L7805.
- Result (owner): WiFi connects after flashing (TX 8.5 dBm). Then the web page reports: "Rejected by ESP: ERR QUEUE_FULL".
  - The ESP queue (8) only sends one command per STM32 reply, 800 ms timeout. Full means STM32 is slow or
    not replying, while clicks/GUI keep adding entries.
  - Exact cause not yet known. Things to check in the web footer: `to=` (timeout) and `q=`, plus `uerr=` in PAR.
    If `to` keeps rising, the ESP TX -> PA3 path has an issue (J3 shares the net, USB-serial adapter on J3?).
  - Fixes on ESP:
    - Identical settings/reads (VSET, ILIM, ..., GET, PING, ID) still queued are overwritten with the latest value instead of taking a new slot.
    - OFF goes to the front and is always accepted; if full, the last entry is dropped with ack.
  - test_link section 10. ESP 1,037,793 B, not yet flashed.
- Follow-up (owner): ON from web -> "no reply from STM32 (timeout)". STM->ESP telemetry works
  (STM ONLINE), so the ESP->STM direction is failing; STM32 is not executing ON (if it received and rejected it,
  ERR would arrive).
  - PCB is correct: ESP GPIO21 (TX_ESP) -> U1 pad 32 = PA3 (RX USART2); GPIO20 <- pad 33 = PA2. Also J3 pins 2/3.
  - Protocol passed test_link end-to-end, so primary suspect is hardware: solder joint on ESP pin 21 / Black Pill A3, trace,
    or an adapter on J3 driving PA3.
  - Added PAR `urx=` (raw bytes entering the ESP port on STM). Test: GET over USB, press ON on web, GET again:
    - urx unchanged: no signal reaching PA3 (check solder/continuity, PA3 idles ~3.3 V).
    - urx & uerr rise: signal arrives but is corrupted.
    - urx rises, uerr unchanged: received; inspect further.
  - ESP `STM_LINE_MAX` increased 320 -> 420 (PAR is now ~305 chars; GET via web could be truncated).
  - STM32 68,284 B, ESP 1,037,795 B, not yet flashed.
- Result (owner): RESOLVED, cause was a hardware issue (connection), not firmware. ON from the web now works.
  Physical repair details were not reported. Proven on hardware: WiFi AP SMARTBUCK (TX 8.5 dBm) and web -> STM32
  commands. Not yet clearly reported as proven: 2d/2e spike filter (ILIM 3 while charging), INA ina_ok/i2cRecover,
  ESP queue (coalescing/OFF priority), `urx=`. Next steps: test charging a device at ILIM 3, check that the INA column
  moves and matches ACS proportionally.
- Raspberry Pi as load (owner): "only 0.5 A" on Longwei PSU, GUI shows 1 A. Capture 11:40: ilim=1.0
  (default at boot, ILIM is not saved), CC held 1 A, Vo dropped to ~4.5 V, then OCP_PEAK. 0.5 A on the PSU is
  INPUT current at 12 V (~6 W in vs ~4.5 W out), normal for a buck converter. Suggestion: ILIM 3 and VSET 5.1 after each boot;
  PSU current knob >= 2 A.
- Raspi 5 follow-up (owner): boots to desktop OK, opening Firefox -> Raspi shuts down. No fault on STM32. Tried
  ILIM 5.5, VSET 5.2, Longwei PSU / 12V 2A adapter / 12V 30A PSU: still shuts down, GUI current max ~1 A.
  Charging a 2 A pod is stable (proven). Hypothesis (NOT proven, no capture): momentary undervoltage at the Raspi
  pins during load spikes (loop transient response and/or cable drop), invisible in 100 ms telemetry.
  Owner stopped here. If resumed: `dmesg -w` on Raspi, CAP ARM 200 1000 + CAP TRIG, measure at GPIO
  pins, only then tune kpv/kpi/kii on the board. Official Raspi 5 requires USB-C PD 5V 5A: goes under "limitations/future work".
  Also: ILIM/VSET are not saved at boot (default 1 A) -> candidate for a SAVE command to flash.

## HANDOVER 2026-12-04, session 2c

Board result on firmware 2b (owner): immediate OCP_PEAK at ON, 4x in a row (captures 10:52:24..10:52:53).
All during start-up (Vo 0.6-0.9 V, vref 0.06-0.12 V), not during load disconnect. Capture contents: each 1 us burst
(10 % duty for one tick = 5 PWM periods) gives ipk 0.4-0.6 A, matching calculation (Vin/L x 1 us
stepped over 5 cycles, Vo rises ~0.1 V per burst = ~25 uC, also matches). Occasional single ACS sample at 3.0-3.7 A
with neighboring samples 0.1-0.4 A: physically impossible (max rise ~0.7 A per 8.16 us at 10 % duty), so it is
switching noise on PA1. Old filter (ignore one, trip if another within 2 ms) was overwhelmed because spikes appeared
almost every burst (10:52:43: two spikes 0.2 ms apart). Note: PAR in latest_fault.txt without `ton=`
means the GUI used was still an old instance; firmware was already 2b (10 % duty = 1 us).

Changes: `awdImpossibleStep()` in ADC_IRQHandler. Trigger sample (located from DMA NDTR) is compared
with the previous ACS sample; if the jump is > (Vin-Vo)/(0.8 L) x min(T_SCAN, 2d/f) x 1.5 + 0.3 A, it is
noise: counted in `awd=`, driver continues, not counted as an AWD event. Physically possible jumps
still go through the old logic (repeat within 2 ms). Real short circuits rise gradually across samples -> still trip.
Harness: DMA NDTR stub; 7b updated (single spike every 0.2 ms does not trip, sustained high current still
trips); new 7b2 = 10:52 capture (3.4 A spike in start-up burst). With the old filter 7b2 failed
(OCP_PEAK, Vo 0), with the new filter it passes. All tests pass, firmware 67,672 B. Not yet flashed.
What to check on the board: starts without fault, `awd=` increments (normal, those are filtered spikes), then test load
disconnect from session 2b. If `awd=` increments very rapidly during normal operation, the PA1 noise source needs inspection
(RC on ACS pin, ground routing), rather than raising the threshold.

## HANDOVER 2026-12-04, session 2b

Board result from session 2 fix (owner): load disconnect -> no longer faults, but Vo drops to 3-4 V.
Owner requested smoother transient and steady-state response. Changes (not yet flashed, not yet tested on board):
1. **Minimum HO pulse on-time 1 us** (`tonMin`, `BREF <us> <%> <ton_ns>`, PAR `ton=`, "Ton min ns" slider).
   Duty below this is emitted as bursts (inter-tick duty remainder accumulator). `DMIN` removed.
   Hypothesis (not yet measured): pulses < ~0.4 us do not turn on the MOSFET, D1 does not conduct, bootstrap does not
   charge, yet each pulse draws gate charge (~50 nC) from 1.1 uF. Capture: HO died right
   after 2-3 % duty (0.2-0.3 us) followed by 0 duty for 5 ms. The old 3 % refresh pulse (0.3 us) actually
   contributed to draining it. This model in the harness (`Boot::tCond`) reproduces the board event without forcing it.
2. **Refresh pulse at least minimum on-time, default every 1000 us** (previously 300 us): one 1 us
   refresh tick delivers ~0.9 uC; every 300 us = ~3 mA, causing Vo to creep upward without a bleeder.
3. **DCM duty feed-forward**: d_ff = min(Vo/Vin, sqrt(2 L f iref (Vo+Vd) / ((Vin-Vo)(Vin+Vd)))), iref
   filtered ~0.5 ms. Previously Ii had to traverse ~-Vo on every light-load change (duty dropped slowly over 10 ms).
Harness (new scenario 7e, 50 mA ESP unplugged, 550 ohm remaining, unforced): session 2 firmware -> HO dies,
Vo 2.8 V; now Vo 4.99..5.04 V, steady-state ripple ~16 mVpp, 40 and 100 kHz. Also passes with tCond
0.2..0.9 us and L +-20 %. 7c (0.5 A unplugged) Vmax 7.08 -> 5.76 V. Pi profile unchanged.
Note: with L +20 % across all scenarios, 4 Pi tests fail narrowly (identical without this change: tight test
limits) and STEP 7 V settles at 6.964 V in 400 ms (new, minor).
15 % duty on the board at "0.2 A" only matches L 47 uH if actual load is ~45 mA: ACS offset ~0.15 A.
**Check on board:** `build=`, `ton=1000`, `bref=1000`, `isravg`/`miss` (ISR added one sqrtf), then unplug
load: Vo should stay ~5 V and `hod=` should not increment. If Vo still drops: try `BREF 1000 3 1500`
(Ton slider) live; if that does not help, the narrow-pulse hypothesis is wrong -> scope VB-VS.

## HANDOVER 2026-12-04, session 2

**OCP_PEAK fix on load disconnect (not yet flashed, not yet tested on board).** Diagnosis from
`fault_20261204_015052.csv`: after unplugging the load, Vo falls at a steady rate ~40 V/s (only ~9 mA
bleeder current) even as duty ramps up to 90 %, then at Vo ~3.2 V iL jumps to 2.8 A in one tick -> OCP_PEAK.
The 3.2 V threshold matches VBS = Vin - Vf(D2) - Vo hitting the IR2113 VBS UVLO: once HO turns off,
the MOSFET does not switch, VS sits at Vo, and bootstrap cannot recharge until Vo drops. **What pulls
VBS below UVLO is still unknown** (needs an oscilloscope on VB-VS); what was fixed here
is the consequence:
1. Current integrator upper limit `Ii <= II_MAX_V + II_MAX_R * iL` (1.0 V + 0.2 ohm). In normal operation
   Ii < ~0.7 V; without a clamp Ii winds up to 90 % duty while HO is dead.
2. "High-side not responding" detection (Ii at limit, iL < 0.4 A, Vo < setpoint - 0.5 V for 2 ms):
   setpoint ramp is held at Vo and Ii = 0, so when HO revives the converter soft-starts from Vo
   (8 V/s) like a normal start-up. Without this the harness produces a 7-8 V overshoot. Counted in PAR `hod=`.
3. Stall is now also counted when Ii is at limit (not only when u is at DMAX).
Harness: IR2113 bootstrap model (UVLO 8.2/8.6 V from memory, not yet verified against datasheet) added to
`test_control.cpp`, scenario **7d** reproduces the board capture (old firmware: OCP_PEAK, iL 2.86 A)
and passes with the new firmware (iL max 0.5 A, Vmax 5.02 V, 40 and 100 kHz). Other scenarios are
unchanged (compared against II_MAX_V = 100). `hod=` is 0 in all normal scenarios including Pi spikes.
GUI simulator also uses the integrator limit. GUI saves `hod`, `bref`, `brefd` in `latest_fault.txt`.

**Expected on board after flashing:** unplug load while ON -> no fault; Vo may still drop
to ~3 V (HO still drops out, root cause not yet fixed), then slowly ramp back up to VSET; `hod=` increments by 1.
If `hod=` increments while Vo did not drop, false detection: report it. Check `build=` first.
The 01:54 UVLO_IN capture (Vin < 10 V for 10 ms during RUN, ~0.3 A load) is unexplained; that file was
written by an older GUI (without Vin telemetry), so actual Vin was not recorded.

## HANDOVER 2026-12-04 (session 1)

**Main open issue: unplugging load while ON -> OCP_PEAK.** Owner unplugged ESP32-C3 (~0.2 A load
at 5 V) while output was RUN; always faults. Data: `gui/captures/latest_fault.txt` and
`fault_*.csv` (6 identical captures). Sequence in blackbox: Vo bumps to 5.26 V, duty 0 for ~5 ms,
then Vo DROPS 5.2 -> 3.2 V over ~50 ms while duty ramps to 90 % and average current is ~0.1 A
(ACS noise), then at Vo ~3.23 V current spikes (3-7 A peak) -> OCP_PEAK. At duty >= 0.3 the converter
normally delivers ~0.5 W, so **the high-side is not delivering energy for ~50 ms**.
- **Ruled out:** Vin sag (owner: Vin always stable), bootstrap capacitor draining due to
  0 duty (C7 1 uF + C8 100 nF = 1.1 uF; drop ~1 V per 5 ms), PI gains (defaults used),
  ACS zero (re-measured on every ON), insufficient CPU (`miss=0`, `isravg` ~5 us).
- **Not yet ruled out:** gate/IR2113 driver path issue (HO not turning on), wrong Vo/current
  readings, poorly understood DCM dynamics. Test ideas: `BREF 0 0` (disable refresh
  pulse) vs `BREF 100 5` and compare; scope VB-VS and Q2 gate while
  Vo drops; add Vin and HO flag to blackbox. Do not conclude from captures alone:
  the 10 kHz recorder (BB_DIV 2) misses every-N-tick refresh pulses when N is even.

**Firmware status (build in `buck_ctrl.ino`, 20 kHz, default gains 1.0 / 0.8 800 / 1.0):**
zero ACS on every ON; AWD spike filter (active only when ILIM+1.5 < 4 A); `miss=`/`isravg=`/`awd=`;
`iref` allowed negative down to -3 A (no-load does not run away to Vin); bootstrap refresh pulse
(`BREF`, default 300 us 3 %); `build=` in `ID`. TIM4 tick priority must remain 2 (1 makes
Vo oscillate). High gains (VLOOP 2.0, ILOOP 0.7 1000) oscillate on the board even though they pass the harness.
Owner claimed to have flashed the latest build, but this is **not yet verified via `build=`**.

**GUI:** Live Gain sliders + Refresh (Monitor tab), current display uses INA219, automatic fault
captures to `gui/captures/`, ISR warnings use `miss`/`isravg`. Close old GUI instances before
opening a new one (Python loads constants once).

**Other items not yet proven on hardware:** L1 may saturate around ~3 A (2-3 A USB pod triggered
OCP_PEAK, ILIM recommended at 2.5 A); Vo rise when 0.5 A is unplugged in harness is 7.15 V (Pi preset
OVP 6.5 V can trip); ESP bridge has not been reflashed for the `BREF` command; Vo reading ~0.5 V when
OFF has not been checked against a multimeter.

**Process pitfalls:** (1) the test harness has no sensor noise/jitter—gains from a harness sweep
previously caused oscillation on the board; (2) writing `\n` in C++ strings via a Python heredoc
in this session turned into an actual newline: use the Edit tool for strings containing `\n`;
(3) `python tests/run_tests.py` requires `export PATH=/c/msys64/ucrt64/bin:$PATH` in bash.

## Assignment goal (from lecturer, relayed by owner)

Mimic the XL4015 buck module: **L and C are intentionally matched** to the XL4015 (L1 47 uH,
C1 220 uF), but the control IC is replaced by a **microcontroller** (STM32F411) running
its own closed-loop control, complete with a monitoring and control GUI.

Additional target from owner (2026-12-03): **capable of 5 A and powering a Raspberry Pi**.

Implications for the next agent:
- **Do not suggest changing L/C.** That is part of the assignment specification. Optimization
  may use switching frequency (`FREQ`), PI gains, and protections, not L/C values.
- A fair benchmark is the behavior of the XL4015 module (Vin/Vout range, CC current limit,
  stability, ripple), rather than maximum efficiency.
- A comparison of the genuine XL4015 vs this board may be requested for the report. XL4015 specs
  below are from memory and **not yet verified against the datasheet**:
  fixed switching around 180 kHz, Vin around 8 to 36 V, maximum output current
  around 5 A. Verify before using in the report.

## Structure

```
PBL-Hardware\Code\v.1 aman\   (moved 2026-12-07 from Electronics Design\REVISI_1\Program\)
  README.md                    project summary for portfolio (architecture, results, usage)
  PROGRESS.md                  (this file)
  Buck Monitor.lnk             shortcut to gui\buck_monitor.py (also on Desktop), already pointed to new folder
  firmware\buck_ctrl\          STM32 (STM32duino): control, protection, recorder, protocol
  firmware\esp_bridge\         ESP32-C3: UART <-> HTTP/SSE bridge + web dashboard
  firmware\archive\            buck_ctrl_v1.3.ino (baseline comparison for docs/make_figures.py)
  gui\buck_monitor.py          GUI 2.0 entry point (--sim / --usb / --wifi)
  gui\buckgui\                 GUI package: app, tabs, widgets, transport, sim, analysis, report
  gui\assets\, gui\tools\      buck.ico/png logos, make_icon.py, install_shortcut.py
  gui\legacy\                  old GUI 1.x (buck_monitor_v1.py) and buck_monitor.html, archive
  tests\                       C++ host tests (firmware-in-the-loop, link, recorder) + Python
  docs\                        KONTROL.md, HARDWARE_5A.md, PROTOCOL.md, img\, make_figures.py
```

KiCad schematics/PCB were copied (2026-12-07) from `Electronics Design\REVISI_1\` to `hardware\kicad\`
and renamed `buck_converter.kicad_*` (sheetfile references and `(project ...)` inside the files were also
updated). Older designs: `hardware\archive\` (early_single_board, stacked_top_board, stacked_bottom_board).
The original `Electronics Design\` folder was left untouched. Not yet opened in KiCad after renaming.
Old `REVISI_1\Program\` (and `REVISI_1\buck_ctrl\`) folders are already empty but may still exist (locked
by a shell during the move). Delete manually.

## Hardware (confirmed by owner)

- MCU: STM32F411CEU6 (Black Pill), STM32duino core, USB CDC port (VID 0x0483).
- MOSFET Q2: **STP65NF06**. Current sensor: **ACS712-20A**. INA219: shunt replaced with **R010 (0.01 ohm)**.
- Other components per schematic: L1 47 uH, C1 220 uF (output), C9 470 uF, D1 MBR2045CT,
  IR2113S (U4), F1 6 A fuse, L7805 (U6), ESP32-C3 SuperMini on UART.
- Topology: asynchronous buck (one high-side NMOS + catch diode D1).

## Findings from PCB netlist (regex-parsed, rough, verify in KiCad)

- ACS712: R8 10k (ACS_OUT to tap), R9 10k + R15 10k in series to GND, so divider
  = 20k/30k = **0.667**. Matches `ACS_DIV_A` in firmware.
- ACS712 IP pins are between L1 and VOUT (measuring inductor/output current).
- IR2113: VCC (pin 3) connects directly to **F_VIN** (input voltage, no regulator),
  logic VDD (pin 11) to 3V3, bootstrap D2 (FR107) from F_VIN to VB. LO is unused.
  Gate: HO to R1 22 ohm to GATE, R2 10k from GATE to NodeSW.
- INA219 shunt is in the output path (VIN+ to VOUT, VIN- to VOUT_M, then J4).
- L7805 is supplied from F_VIN.
- Not yet found: bootstrap capacitor value (VB to VS), RC filters on PA0/PA1/PA4.

## Session 2026-12-04 (first bring-up: OCP_PEAK at ON, resolved)

**Proven on hardware (owner):** after the two fixes below, ON with no load ran
without faulting. The first fix alone was insufficient (the fault shifted to the second symptom), so
only the combination is proven. The `isr=` value after switching to 20 kHz has not been reported yet.

### Mistakes made, and rules to prevent recurrence

1. **ACS712 zero was only measured once at boot.** Boot (USB only): 1783.6 counts; after
   12 V Vin was applied: 1975.8 (192 count difference, ~2.7 A). ACS712 is ratiometric; its Vcc
   shifted (~4.3 V then 4.77 V), shifting zero along with it.
   - Symptom: `FAULT OCP_PEAK` on the first RUN tick with `duty=0.0` and `iavg` ~1.1 A
     at no load. **0 duty with high measured current means sensor, not load.**
   - Fix: `outputOn()` calls `zeroAcs()` on every `ON` (while driver is still off), and
     rejects with `ERR SENSOR` if sensor Vcc is outside 4.2..5.8 V.
   - Rule: manual `ZERO` calibration must also be performed with Vin live, without ON.
2. **Control ISR took 28 us in a 40 kHz loop (25 us period), 112 %.** Firmware 1.4 was released
   at 40 kHz without ever measuring ISR duration on the chip. The PC harness cannot
   measure CPU load.
   - Symptom: OCP_PEAK with `duty=45.7 %`, Vo 3.28 V, peak far above average;
     GUI diagnosis displayed "Control ISR 28.0 us out of 25 us period (112 %)".
   - Fix: `CTRL_HZ` 40000 -> **20000**, `NS` 3 -> 6, `BB_DIV` 4 -> 2 (blackbox
     remains 10 kHz). `outputOn()` now requires a `zeroAcs()` stub in `test_control.cpp`.
   - `gui/buckgui/protocol.py` has its own `CTRL_HZ` (used for `isr=` warnings, Scope
     time scale, and simulator). **Update it together with firmware `CTRL_HZ`**, otherwise
     the GUI continues comparing `isr=` against the old period (what happened: GUI reported "113 %"
     of 25 us when firmware was already 20 kHz; actual was 28.3 us of 50 us = 57 %).
   - Rule: **after any flash that touches the ISR, read `isr=` from GET before ON.**
     Safe limit is 60 % of period (GUI warns). Cause of the 28 us (thousands of cycles for
     one ISR) is not yet profiled; possibly FPU/compiler flags or preemption by other ISRs.
3. **"All tests pass" does not mean "hardware ready".** The FIL harness does not model sensor Vcc
   drift, CPU execution time, or USB-then-12 V power-up sequencing. Every new firmware release must follow
   the bring-up sequence below, and never call a feature "working" before testing on the board.
4. How to read trip logs: `EVT,TRIP` includes `zero`, `peak`, `avg`, `vo`, `duty`. Compare
   `zero` with the latest `ZERO` value, and check whether current is present when `duty=0`.

### Still open from this session

- Python test (`test_raspberry_pi_load_steps`, GUI simulator) also failed on 0.4->5.0 A
  (Vmin 4.16 V, limit 4.2 V) for the same reason; the other 24 Python tests pass.
- **Default gains remain 1.0 / 0.8 800 (proven on hardware).** Briefly changed to `VLOOP 2.0`,
  `ILOOP 0.7 1000` from a PC harness sweep (passed all tests, better nominal numbers), but on the
  real board Vo oscillated (sigma 58 mV over 3 s) and GUI diagnosis warned. The harness-derived
  gains were **reverted**. Lesson: the harness has no sensor noise/jitter, so
  gains higher than what is already proven should only be suggested to try live
  via `VLOOP`/`ILOOP` (without flashing), never set as defaults before testing on the board.
  Consequence: 0.4->2.5 A step Vmin in harness is 4.57 V (< 4.63 V Pi threshold), 0.4->5 A
  is 3.96 V, 5->0.4 A Vmax is 6.69 V without faulting at OVP 6.5 V; test limits are 4.55 / 3.9 / 6.7 V.
- **`isr=` is not an honest measure of CPU load.** It reports worst-case duration and includes USB
  interrupts preempting it (rose 28 -> 31 -> 42 us as the GUI sent more data). Firmware now also
  reports `isravg=` (average ISR, us) and `miss=` (missed ticks since boot, inter-tick
  interval > 1.5 periods). **`miss=` is the true danger indicator**: 0 means the control loop
  keeps up. GUI warns only when `miss` > 0 or `isravg` > 60 % of period.
- **Output current display uses INA219** (10 mohm shunt, 1 mA resolution), not ACS712-20A
  (noise and ~0.1 A offset, constantly jittering when OFF). Monitor tiles and circuit diagram
  use INA when `ina=1` in PAR; ACS still appears small and remains used for the control loop and
  fast protection. "ACS in IDLE" warning now triggers only above 0.5 A (was 0.2 A).
  Note from owner: Vo reads ~0.5 V when OFF; not yet compared against a multimeter
  (if multimeter reads ~0 V, calibrate `CAL VOZ`).
- **AWD spike filter (not yet flashed, not yet tested on board).** OCP_PEAK occurred again with
  2.72 A peak, 0.59 A window average, 3.5 % duty, 2.98 V Vo (mid-ramp, default gains):
  one ACS sample caught a spike, not real current. After unplugging/replugging STM it did not recur
  (reset also re-zeros and clears faults). Firmware now: first AWD
  is ignored and counted (`awd=` in PAR), driver is re-enabled; a second AWD within 2 ms
  = real overcurrent -> fault as before. Filter is only active when ILIM + 1.5 A < 4 A
  (at high ILIM, ~2 A noise spikes do not reach the threshold). Cost: response to a
  real short circuit is delayed by ~1 ADC sample (~8 us), peak current rises ~2 A
  higher than without the filter; short-circuit test still passes (iL < 3.2 A at ILIM 1 A).
  If `awd=` rises quickly on the board while idle, PA1 noise needs to be addressed in hardware
  (RC capacitor on PA1 or ACS_OUT trace).
- **Fault captures are saved automatically** in `gui/captures/`: `fault_<timestamp>.csv` and
  `latest_fault.txt` (PAR, TRIP, blackbox summary). Next agent: read
  `gui/captures/latest_fault.txt` first before asking the owner to copy logs.
  Real-load finding (2026-12-04, USB pod): OCP_PEAK with ILIM 5.5 A, 3 A average, 7.3 A
  peak; suspected L1 saturation (small toroid, Isat not yet verified), ILIM 2.5 A recommended
  until L1 is verified. ESP32-C3 unplugged while ON -> fault (type not yet sent).
- **Load unplugged -> bootstrap drained -> OCP_PEAK (diagnosis from `gui/captures/`, not yet flashed).**
  Two identical fault captures (ESP32-C3 unplugged while ON, ILIM 2 A): Vo bumps to 5.36 V, duty 0 for
  tens of ms, then Vo DROPS 5 -> 3.2 V while duty ramps to 90 % and current ~0 (HO off), then
  at Vo 3.23 V current suddenly appears (90 % duty + saturated integrator) and OCP_PEAK. Hypothesis
  (unproven, IR2113 UVLO from memory ~8.2-8.6 V): bootstrap only charges while D1 conducts;
  during prolonged 0 duty the capacitor drains, VBS max = Vin - 0.7 - Vo < high-side UVLO, HO cannot turn on
  and no pulse recharges it until Vo drops to ~3.2 V (VBS ~ 8.4 V). Firmware fix:
  3 % refresh pulse every 1 ms when duty is 0 (`BOOT_REFRESH_*`). Confirmation: check
  `acszero`, Vin, and repeat load disconnect; if Vo no longer drops, the hypothesis holds.
- **No-load unregulated (found by harness).** `iref` was clamped to minimum 0: at no load
  ia = 0, current error 0, integrator freezes and Vo runs away toward Vin (12.3 V). On the board it passed only
  because of ~0.1 A positive ACS offset. Now `iref` can go negative down to -3 A (`IREF_NEG_MAX`)
  so Ii decreases and duty goes to 0. Harness: 0.5 A load unplugged -> Vo max 7.15 V (instead of
  12.3 V); Pi preset (OVP 6.5 V) can still trip OVP_OUT if a >0.5 A load is fully disconnected
  with no residual load. All other tests unchanged.
- **Verify board build = latest build.** Two load-disconnect attempts after the "bootstrap
  fix" turned out to still be running old firmware: captures showed duty at exactly 0.0000 for 6 ms
  with no 3 % refresh pulse. Now `ID`/`INF` includes `build=<compile date time>` and the
  GUI status bar displays it. Before drawing any conclusions from board test results,
  match that build against the last compile time. The bootstrap hypothesis is completely untested:
  both attempts ran the old build.
- **Blackbox captures CANNOT prove presence/absence of refresh pulses**: the recorder logs
  every 2 ticks (BB_DIV 2) while pulses occur every N ticks; if N is even, the pulse always falls on
  an unrecorded tick. Do not conclude "old firmware" from its absence (mistake made in
  session 2026-12-04). Check `build=` in the GUI status bar / `ID` reply.
- **Refresh pulse can be tuned live**: `BREF <us> <percent>` (default 300 us, 3 %, 0 % = off,
  `bref=`/`brefd=` in PAR), "Refresh us" and "Refresh %" sliders in the Live Gain panel. If the
  bootstrap capacitor drains faster than the interval, the pulse arrives too late (HO is already off and
  cannot turn on the MOSFET to recharge). Try 100-200 us and 3-5 % during load disconnect.
  Bootstrap only charges when D1 conducts (VS ~ 0), so this circuit needs continuous switching.
- **Bootstrap hardware data (from owner, 2026-12-04):** C7 1 uF (VB-VS) in parallel with C8 100 nF = 1.1 uF;
  D2 FR107 from F_VIN to VB; C4 10 uF + C5 100 nF driver VCC decoupling; C14 3V3 decoupling.
  With 1.1 uF, VBS drop from IR2113 quiescent current (max ~230 uA, from memory) is only ~1 V per
  5 ms: **the "bootstrap drains in 5 ms" hypothesis is weak**. What remains solid from the data: at duty >=
  0.3 the converter should deliver ~0.5 W yet Vo keeps dropping, so the high-side is not
  delivering energy (cause unknown). Candidates not yet ruled out: Vin also
  sags (blackbox did not record Vin; `latest_fault.txt` now includes the last 15 telemetry lines
  including Vin), or a gate/driver path issue.
- **"Live Gain" sliders** (Monitor tab, right panel, `GainLab` in `gui/buckgui/tabs.py`): voltage Kp,
  current Kp, current Ki, CFF. Dragging sends `VLOOP`/`ILOOP`/`CFF` directly (120 ms
  debounce, all changed sliders are sent), values track the board via GET, Default
  button. Amber above voltage Kp 2.0, current Kp 0.9, Ki 1500 (harness limits; gains that
  oscillated on the board: 2.0 / 0.7 / 1000, so the real limit is likely lower).
  To tune gains on the real board without system identification: move one slider, watch Vo
  and "Auto-check". Gains are not saved in flash (lost on reset).
- **Control tick priority: DO NOT lower to 1.** Initial guess: `isr=` 28 us was only
  USB/UART (priority 1) preempting ctrlISR (tick at priority 2). Moving tick to 1 so it wouldn't
  be preempted caused **Vo to oscillate** on the board (sigma 58 mV) even after reverting gains to
  default: USB then delayed tick start randomly, shifting the ADC window phase relative to 100 kHz PWM
  ripple, feeding ripple into readings. Reverted to 2 (proven quiet). Thus `isr=` in this
  firmware is an upper bound including USB time; 20 kHz stays. Measuring pure CPU
  load requires another method (e.g. cycle-counting the ISR only while USB is idle, or GPIO pin + oscilloscope).
- README, `docs/KONTROL.md` (old table), and the "Session 2026-12-03 continued" section still
  contain 40 kHz harness numbers. What applies to current firmware is in the
  "Tuning 20 kHz" notes in KONTROL.md.
- `vo=10.198 V` in the first trip log (duty 0) was never explained. If it recurs,
  compare GUI Vo with a multimeter before ON and check `CAL_VOZ`.
- Bash in this session lacks g++ in PATH: `export PATH=/c/msys64/ucrt64/bin:$PATH`
  before `python tests/run_tests.py --host`.

## Session 2026-12-03 continued (firmware 1.4: Raspberry Pi 5 A target, GUI)

All passed `python tests/run_tests.py` when written (40 kHz; see session 2026-12-04 for the
change to 20 kHz).

Why: the Raspberry Pi load profile (0.4 -> 2.5 A step) in the harness dropped firmware 1.3
Vo to 3.2 V (Pi undervoltage ~4.63 V). Root cause: 4 kHz loop response time
that was almost purely integral. With C1 locked at 220 uF, dV ~ dI x t_response / C.

Firmware 1.4 (65.7 KB flash), details in `docs/KONTROL.md`:
- **40 kHz cascaded average-current-mode** (TIM4), 3-scan ADC window (NS 3):
  `iref = (iL - Kcf C dVo/dt) + Kpv ev` clamped 0..ILIM, `u = Vo + Kpi (iref - iL) + Ii`.
  CC comes automatically from clamping iref; short circuits are now **held at ILIM** (previously tripped).
  CC_BAND, SELM, USLEW, bumpless transfer, and voltage integrator removed.
- Commands: `VLOOP <kp>` (A/V, default 2.0 since 20 kHz), `ILOOP <kp> <ki>` (default 0.7 1000), new
  `CFF <k>` (C dVo/dt weight, default 1). SELM/USLEW removed (also from ESP whitelist).
- New PAR: `cff=`, `isr=` (max ISR duration, us, measured by DWT; 25 us period).
- Default FREQ **100 kHz** (CCM above 0.35 A). Blackbox div 4 = 10 kHz (~100 ms).
- CV/CC mode flag has 0.5 ms hysteresis (display only).
- Harness results, 100 kHz Pi profile: 0.4->2.5 A Vmin 4.76 V, 2.5->0.4 A Vmax 5.68 V,
  0.4<->5 A Vmin 4.30 / Vmax 6.31 V, recovery <= 3.4 ms. C/ESR/L +-20 % tolerance corners:
  worst case 4.00 / 7.04 V without fault.
- FIL harness: ADC sample phase is now deterministic (ADC and TIM1 share one crystal),
  Vo carries ESR ripple, spike injection for testing AWD path, `pi` mode (gain sweep) and
  `trace` (plot). v1.3 archived and compared in `docs/img/kontrol_v13_vs_v14_pi.png`.

Hardware for 5 A (`docs/HARDWARE_5A.md`, from PCB parsing + calculations):
- **C9 470 uF 8 mm radial is at risk**: 2.5 A RMS input ripple at 5 A. C9 is not L1/C1,
  parallel input capacitors may be added.
- L1 toroid 16 mm footprint: measure saturation. D1 needs a heatsink (~1.3 W), Q2 ~0.6 W.
- Net VOUT has a 0.6 mm trace and 28 mm2 pour: check in KiCad whether it carries load current.

GUI:
- Header: mode selector became a dropdown; connection status uses a plug icon (instead of a dot);
  English connection labels (Connect/Disconnect/Connected/...); brand subtitle removed.
- USB mode only lists STM32 ports (VID 0x0483) and becomes "Connected" only after
  the board replies `INF,BuckCtl` (or valid DAT) within 3 s; commands are held before that.
- Control tab: cascade gains + CFF, **Raspberry Pi Preset** (VSET 5.2, ILIM 5.5,
  OVP 6.5, FREQ 100 kHz). Monitor: 30 s/60 s/5 min range buttons moved above
  the plot, current-based sim loads 0.5/2.5/5 A. Scope: 26 ms/102 ms/512 ms/2 s windows.
  Diagnosis warns if `isr=` > 60 % of period.
- Launcher: logo (`gui/assets/buck.ico`), window and taskbar icon, Desktop +
  Start Menu + Program folder shortcuts via `gui/tools/install_shortcut.py`.

## Session 2026-12-03 (control 1.3, ESP bridge, GUI 2.0, tests, docs)

**Nothing flashed yet.** Everything below verified via compile, simulation, and automated
tests (`python tests/run_tests.py`, all pass).

STM Firmware 1.3 (65.9 KB flash, 17.7 KB RAM):
- `<payload>*HH` framing on ESP port (USART2), USB remains plain text. Lines without
  checksum are discarded (`uerr=`), including ESP32-C3 ROM boot logs.
- 4 kHz 1024-sample recorder: `CAP ARM/TRIG/DUMP/OFF`, `STEP <V>`, fault blackbox
  active from boot. Event `EVT,CAP,DONE`.
- Control law changed after firmware-in-the-loop tests uncovered 1.2 bugs (details and
  plots: `docs/KONTROL.md`): CC entry gate (`CC_BAND` 0.1 A), u +- `SELM` anti-windup
  window (new command, default 0.10 V), `USLEW` u rise-rate limiter (new command,
  default 0.4 V/ms), bumpless transfer on STEP out of CC, default Kpi 0.05 -> 0.10.
- Fault events are now edge-triggered (do not repeat every tick).

ESP32-C3 (`firmware/esp_bridge`, 1.04 MB, 79 %):
- "ID" from owner interpreted as **WiFi credentials**. `config.h` intentionally left blank,
  so ESP creates an **open AP** `BUCK-xxxx`. Fill in `WIFI_AP_PASS` before demoing outside
  the workbench.
- Command whitelist, queue of 8, one command in flight, 800 ms timeout,
  SSE `/events`, `/cmd?c=`, web dashboard, USB console `!stat !mon !wifi`.
- PCB note: header J3 shares the UART net with ESP. Do not plug a USB-serial adapter
  into J3 while ESP is installed.

GUI 2.0 (`gui/buckgui`): rewritten as a package. USB/WiFi/Simulation modes, tabs
Monitor/Control/Scope/Calibration/Log, fault banner, WDT heartbeat, JSON profiles, CSV
recording, PNG export. Plant simulator (CCM + DCM) uses the same control logic as
firmware. Layout checked via screenshots in both themes (`docs/img/gui_*.png`).

Tests (`tests/`): firmware-in-the-loop (real ISR functions extracted from .ino, 9 scenarios
at 40 and 100 kHz), STM<->ESP link with virtual wire, recorder, and Python tests
including cross-firmware consistency (clamp limits, ESP whitelist, fault names, default gains).

## Session 2026-12-02 (firmware 1.3 + GUI)

Nothing tested on hardware yet. Firmware 1.3 replaces 1.2 (1.2 was never flashed).

Firmware 1.3 (`buck_ctrl.ino`), clean compile (62 KB, 11%):
- **`EVT,TRIP`** sent after `EVT,FAULT,2,OCP_PEAK`. Contains
  `peak=,avg=,lim=,zero=` (ADC counts), `ipk=,iavg=,itrip=` (amperes), `vo=,duty=,st=`.
  `peak`/`avg` = max/average of 16 ACS channel samples in the DMA buffer at trip
  (~130 us window). `ADC1->DR` intentionally not read in ISR (DMA overrun risk).
  How to read: high `ipk` with `iavg` near zero = single spike (noise). High `iavg`
  as well = real current. Also captures trips occurring during IDLE (`st=IDLE`), since
  AWD is always active.
- **`CAL VOZ [V]`**: PA0 offset in counts, `vo = (raw - voOff) * kVo`. Without arguments
  uses INA219. Rejected if reference > 2 V (`ERR NEED_V<2`) or ADC rails at 0
  (`ERR ADC_CLIP`, in which case run at a small VSET, e.g. 0.5 V, during RUN).
  Order: `CAL VOZ` first, then `CAL VO` (gain) above 1 V. `PAR` now includes `vooff=`.
  Note: old data matches a constant offset, not a gain error. ADC read
  ~35 mV lower both at 0 V (0.005 vs multimeter 0.041) and at 5 V
  (5.003 vs INA219 5.036). Each is only a single data point, and GND measurement point
  differences could also contribute.

GUI:
- Control tab: **FREQ (kHz)** field 10 to 100, sent in Hz, then automatic `GET`.
- Calibration tab: `CAL VOZ` field and active "Offset Vo (ADC)" readout.
- `EVT,TRIP` parsed and summarized in Auto-check (Monitor tab) during OCP_PEAK fault.
- PI Gain text updated to 4 kHz. Connection status label background now tracks card color
  (previously turned into `bg` after switching themes).
- Layout checked via screenshots with mock data, dark and light themes.
- Known (pre-existing): at minimum window height, the "Last reply" card
  in the Control tab is clipped at the bottom. Auto-check box is only 2 lines tall.

## Session 2026-12-01

### GUI (`gui\buck_monitor.py`)
- Header: **POWER ELECTRONICS** wordmark, Connection card (USB icon, status, port,
  Refresh, Connect), separate Demo mode card, sun/moon icon theme toggle
  (drawn on Canvas, keyboard-focusable).
- "Converter" strip below header with one "Buck converter" chip. Designed so the
  UI can accommodate other converters (no converter selection mechanism yet).
- Automatic port detection: STM port (VID 0x0483 / "STMicro") placed at top and
  auto-selected, rescanned every 2 s in a separate thread.
- Port opened in a thread (does not freeze UI), `write_timeout=0.5`.
- Control tab: **PI Gain** card (voltage Kp/Ki -> `VLOOP`, current -> `ILOOP`), local
  range validation, auto-populated from `PAR` replies.
- Graph/gauge redraws coalesced every 150 ms, `_poll` capped at 200 lines/tick
  (root cause of previous "Not Responding").
- ILIM range 0.1 to 6 A, current gauge scale 0 to 6 A.
- Cleanup: dead imports/variables removed, `pyflakes` clean.
- Old bug fixed: `insert` into Entry with state=disabled was ignored by Tk, so PAR values
  never appeared before connecting. Now state is toggled temporarily.

### Firmware (`firmware\buck_ctrl\buck_ctrl.ino`, version 1.2)
- Sampling bug: ADC block 64 samples x 3 channels x 96 cycles @25 MHz = 737 us, longer
  than the 500 us ISR period (DMA buffer overwritten while read). Patch: `NS` 64 -> 16,
  `SMPR2` code 3 (56 cycles), `CTRL_HZ` 2000 -> 4000.
- All tick-based protection timeouts are now derived from ms (UVLO 10 ms, Vin OVP 2 ms,
  OVP 1 ms, average OCP 20 ms, stall 500 ms, precharge 30 ms, bootstrap 10 s) so they
  do not shift when `CTRL_HZ` changes.
- INA219 for R010 shunt: `INA_RSHUNT=0.010`, `INA_CUR_LSB=0.001` (cal = 4096, max ~32 A).
- `ILIM_MAX` 3 -> **6 A**, `ITRIP_ABS` 5 -> **7.5 A** (= ILIM_MAX + AWD_MARGIN 1.5).
- Clean compile for `STMicroelectronics:stm32:GenF4:pnum=BLACKPILL_F411CE,usb=CDCgen,xserial=generic`
  (61 KB flash, 11%).

## Verification status

Proven on hardware (board reported firmware **1.1**):
- GUI connects to STM COM port, DAT/PAR telemetry reads cleanly.
- With Vin 12.3 V and 2x1k parallel load (500 ohm): RUN state, CV mode, output
  5.003 V (INA219 5.036 V), duty 5.3%, no faults.

**Not yet** tested on hardware:
- Firmware **1.4** (all 1.2/1.3 features: INA219 R010, ILIM_MAX 6 A, ITRIP 7.5 A, `EVT,TRIP`,
  `CAL VOZ`, ESP framing, recorder/STEP, plus 40 kHz cascade control) not yet flashed.
- 40 kHz ISR CPU load on STM32F411: unmeasured. Check `isr=` in PAR after flashing.
- ESP32-C3 bridge has never been flashed. STM<->ESP UART link only tested in simulation.
- Any high current (above 1 A). `CAL IA` calibration with real load.
- Cascade gains. 1.4 defaults: Kpv 1.0 A/V, Kpi 0.8 V/A, Kii 800, CFF 1.0. All numbers
  are model-derived (CCM + DCM, FIL harness), not measured.
- Continuous 5 A current (see `docs/HARDWARE_5A.md`) and real Raspberry Pi.

## Open issues

1. **OCP_PEAK at no load.** Output rises to 5 V then faults OCP_PEAK right at the peak.
   Does not occur with a 500 ohm load. Cause unproven. Suspects: discontinuous conduction
   mode at no load (required duty ~1.2% below `DMIN` 2%), or
   noise spike on PA1 (trips on a single ADC sample, unfiltered, buck_ctrl.ino
   `ADC_IRQHandler`). Firmware 1.3 already sends `EVT,TRIP` (see session 2026-12-02).
   Flash, repeat the no-load case, then compare `ipk` vs `iavg`.
   Rough calculation (unmeasured): a 2% DMIN pulse at 40 kHz (0.5 us) with Vin 12 V,
   Vo 5 V, and L 47 uH only increases current by ~0.07 A per pulse. Far below the
   ~2.5 A trip threshold (ILIM 1 A + 1.5), so noise is the more plausible suspect.

   Remaining options since L/C are locked (calculated for Vin 12 V, Vout 5 V, L 47 uH,
   nominal estimates, unmeasured):

   | PWM Frequency | Inductor current ripple (p-p) | Minimum load for continuous conduction |
   |---|---|---|
   | 40 kHz (current default, `pwmFreq`) | 1.55 A | 0.78 A |
   | 100 kHz (`FREQ` upper limit) | 0.62 A | 0.31 A |
   | 180 kHz (approx. XL4015, unverified) | 0.35 A | 0.17 A |

   Firmware supports `FREQ <Hz>` (OFF only, range 10 to 100 kHz). GUI field has
   existed since 2026-12-02. Raising frequency lowers ripple and shrinks the
   discontinuous conduction zone, at the cost of higher STP65NF06 and D1 switching losses (check temp).
   Not yet tested on hardware. 100 kHz range is firmware-capped; 180 kHz requires
   changing `constrain(..., 10000, 100000)` in the `FREQ` handler and checking TIM1 timer.
   Model-derived PI gains depend only on L and C, so they do not change with `FREQ`.
2. **ADC offset near 0 V.** Multimeter measured 0.041 V, GUI 0.005 V. Firmware only
   has gain (`gVo`), no offset. `CAL VO` rejects below 1 V.
   Correction from earlier notes: **STM32F4 has no hardware ADC calibration**
   (`ADC_CR2_CAL` exists only on the F1 series). Earlier suggestion to use it was wrong. The fix
   must be in software. Included in 1.3 as `CAL VOZ` (untested).
3. **ACS712 offset at low currents.** Reads 0.115 A at only 10 mA load (1 ADC count
   is ~12 mA). Run `ZERO` (Calibration tab) while OFF with Vin connected.
   `acszero` shifts if Vin/5 V changes, so re-run ZERO after Vin stabilizes.
4. **6 A limit not yet component-validated.** Needed: L1 Isat (47 uH toroid), STP65NF06
   Rds(on)/Id/Qg (from memory 60 V, 60 A, Rds(on) in the teens of mohm; verify
   datasheet), power trace width and copper thickness, J1/J4 ratings, F1 6 A equals the
   operating limit.
5. **Gate drive = Vin.** IR2113 VCC comes directly from F_VIN and firmware Vin OVP limit is 21 V.
   STP65NF06 max Vgs is ~+-20 V (verify), so at Vin 19-21 V gate drive
   approaches the absolute limit. Consider a lower Vin limit or a gate zener.
6. PI gains are not saved (no EEPROM). Lost on every reset; resend from GUI.
7. (done 2026-12-03) Old GUI and `buck_monitor.html` moved to `gui/legacy/`.
   Active web dashboard is now on the ESP (`web_page.h`).
8. (1.4) The 1.3 CC issue on 6–10 ohm loads and DCM -> CCM dip are no longer relevant
   with cascade control. What remains at 40 kHz: light loads (< 0.87 A) enter DCM,
   Pi load steps worsen (Vmin 3.7 V), and exiting CC overshoots ~0.7 V.
   Hence default FREQ is 100 kHz.
9. Full 5 A -> 0.4 A step gives transient Vo of 6.3 V (nominal) up to 7 V (tolerance
   corner) because iL can only slew down at Vo / L. Pi preset sets OVP to 6.5 V.
10. Input capacitor C9 (470 uF 8 mm radial) likely exceeds ripple current rating at 5 A
    (2.5 A RMS). See `docs/HARDWARE_5A.md`.

## Important operational rules

- Vin must be >= ~11.5 V for ON to be accepted (default UVLO 10 V, and during PRECHARGE
  Vin - Vout >= 11 V). A 5 V PSU cannot run the converter. DMAX 0.9.
- After a fault: press CLR fault first, then ON. `ERR BUSY` means output is already RUN.
- Only one program may hold the COM port (GUI or Arduino IDE Serial Monitor).
- Safe sequence: 12 V input PSU (1 A current limit), CLR, VSET/ILIM/SLEW, then ON.

## Useful commands

```
# compile firmware
arduino-cli compile --fqbn "STMicroelectronics:stm32:GenF4:pnum=BLACKPILL_F411CE,usb=CDCgen,xserial=generic" <sketch folder>

# compile ESP32-C3
arduino-cli compile --fqbn "esp32:esp32:esp32c3:CDCOnBoot=cdc" firmware\esp_bridge

# GUI
python gui\buck_monitor.py          # or Buck Monitor.lnk shortcut; --sim without board
python -m pyflakes gui\buckgui

# tests and figures
python tests\run_tests.py           # --host (needs g++, msys64 ucrt64) / --py
python docs\make_figures.py         # v1.2 vs v1.3 plots
```

Upload: STM32CubeProgrammer (DFU), hold BOOT0 then reset. Serial protocol is in the
`buck_ctrl.ino` header comment, summarized in `docs/PROTOCOL.md`.

## Next steps (bring-up sequence)

1. Flash STM 1.4 without ESP attached. Over USB: `ID` must report 1.4, `GET` must include
   `cff=` and `isr=`, INA219 `ina=1`. **`isr=` must be under 60 % of the control period**
   (now 50 us, so under 30 us; 40 kHz failed at 28 us out of 25 us).
2. Turn on 12 V Vin first, without ON: `ZERO`. Check ACS current near 0 A in the Monitor tab
   and `acszero` near 2000 counts (not ~1780 as on USB only).
3. 12 V PSU with 1 A current limit, 10 ohm load, VSET 5, ILIM 1, ON (default FREQ
   100 kHz). Compare Vo with a multimeter, then run the Calibration wizard (VOZ, VO, VI, IA).
4. Repeat the no-load case (open issue 1). If it trips, read `EVT,TRIP` in Log and
   the blackbox in the Scope tab (auto-dumped).
5. Scope tab: test 5 -> 6 -> 5 V step with 10 ohm load (26 ms window). Save CSV.
   If Vo rings: lower `CFF` (0.5) or Kpi (ILOOP 0.5 500). Data for report.
6. CC test: 3 ohm load with ILIM 1 A, then brief short circuit (must be held at
   1 A, not trip).
7. Scaling to 5 A: follow `docs/HARDWARE_5A.md` (D1/Q2 heatsinks, add input capacitance,
   step up 1 -> 5 A gradually, log L1, Q2, D1, C9 temperatures).
8. Raspberry Pi: **Raspberry Pi Preset** button in Control tab (5.2 V, ILIM 5.5 A,
   OVP 6.5 V, 100 kHz). Connect Pi while OFF, then ON. Capture boot spike
   in Scope (Manual trigger) and compare with `docs/img/kontrol_v13_vs_v14_pi.png`.
9. Flash ESP, mount it, check `!stat` on ESP USB console (rx increments, bad stays 0). Connect
   to AP `BUCK-xxxx`, open `http://192.168.4.1`, then test GUI WiFi mode.
10. For the report: comparison data against XL4015 (original datasheet) and measured results from this
    board (ripple, load regulation, Pi load steps, CC current limit). Harness plots in
    `docs/img/` can be used as predictions to compare against measured results.
