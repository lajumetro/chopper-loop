# Test data

CSV recordings behind the results in the main README, taken on 20 and 22 December 2026.

| Folder | Content |
|---|---|
| `00-summary` | Steady-state result tables, including bench supply current |
| `01-line-variation` | Vin 11 to 18 V, 5 V output, 5 ohm load |
| `02-load-variation` | 20, 10, 5 and 3.33 ohm loads at 5 V |
| `03-setpoint-variation` | 3.3 to 10 V setpoints, 20 ohm load |
| `04-simulation` | Firmware-in-the-loop output for two gain sets, A (used) and B |
| `05-identification` | Setpoint steps at 10 and 5 ohm, with fitted models |
| `06-multimeter-validation` | Telemetry compared with a Sanwa CD800a |
| `07-real-loads` | Phone and power bank charging |
| `08-iot` | MQTT telemetry and latency recordings |

Main columns: `vin`, `vout` (ADC), `v_ina` and `i_ina` (INA219), `ia_acs` (ACS712), `duty_pct`.
`file-list.csv` maps each file to its original name. File names and notes are partly in Indonesian.
Repeated trials that were not used and the CC-CV recordings are not included.
