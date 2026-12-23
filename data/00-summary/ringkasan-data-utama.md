# Ringkasan Data Utama Buck Converter

Nilai GUI adalah median lima detik terakhir RUN. Iin berasal dari display PSU. Efisiensi mencakup rangkaian daya, gate driver, LED, dan pembagi tegangan. STM32, ESP32-C3, dan sensor disuplai dari USB sehingga tidak termasuk.

## Variasi Vin

Kondisi: beban 5 ohm, VSET 5,00 V, batas arus tercatat 2,00 A.

| Titik | File utama | Vin GUI (V) | Iin PSU (A) | Vout ADC (V) | V INA219 (V) | I INA219 (A) | Pout (W) | Duty (%) | Pin (W) | Efisiensi (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 11 V | 11V_Vintelemetry_20261220_194158.csv | 10,96 | 0,500 | 4,946 | 4,896 | 1,007 | 4,93 | 48,3 | 5,48 | 89,96 |
| 12 V | 12V_telemetry_20261220_195137.csv | 11,88 | 0,460 | 4,924 | 4,876 | 1,009 | 4,92 | 44,3 | 5,46 | 90,03 |
| 13 V | 13V_telemetry_20261220_195634.csv | 13,01 | 0,421 | 4,918 | 4,864 | 1,008 | 4,91 | 40,7 | 5,48 | 89,64 |
| 14 V | 14V_telemetry_20261220_195740.csv | 14,06 | 0,403 | 4,955 | 4,902 | 1,015 | 4,98 | 37,15 | 5,67 | 87,89 |
| 15 V | 15V_3telemetry_20261220_200631.csv | 15,14 | 0,390 | 5,004 | 4,968 | 1,031 | 5,125 | 34,2 | 5,90 | 86,80 |
| 16 V | 16V_2telemetry_20261220_202615.csv | 16,14 | 0,375 | 5,046 | 5,016 | 1,036 | 5,19 | 32,0 | 6,05 | 85,75 |
| 17 V | 17V_telemetry_20261220_202849.csv | 17,16 | 0,350 | 4,975 | 4,940 | 1,024 | 5,06 | 30,4 | 6,01 | 84,25 |
| 18 V | 18V_telemetry_20261220_202937.csv | 18,14 | 0,335 | 4,981 | 4,936 | 1,021 | 5,04 | 28,7 | 6,08 | 82,94 |

Ringkasan: line regulation ADC 17,8 mV/V, INA219 21,2 mV/V, efisiensi 82,94 sampai 90,03 persen, rata-rata 87,16 persen. Titik 19 V fault proteksi arus puncak dan tidak dimasukkan.

## Variasi Beban

Kondisi: Vin target 12 V, VSET 5,00 V.

| Beban nominal | Konfigurasi | File utama | Batas arus (A) | Vin GUI (V) | Iin PSU (A) | Vout ADC (V) | V INA219 (V) | I INA219 (A) | Pout (W) | Duty (%) | Pin (W) | Efisiensi (%) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 20 ohm | Dua resistor 10 ohm seri | 20Ohm_telemetry_20261220_203828.csv | 2,50 | 12,26 | 0,140 | 5,001 | 5,020 | 0,257 | 1,29 | 42,0 | 1,72 | 75,16 |
| 10 ohm | Satu resistor 10 ohm | 10Ohm_telemetry_20261220_204031.csv | 2,50 | 12,22 | 0,250 | 5,009 | 5,016 | 0,516 | 2,59 | 42,3 | 3,06 | 84,78 |
| 5 ohm | Dua resistor 10 ohm paralel | 5Ohm_telemetry_20261220_204453.csv | 2,40 | 12,19 | 0,470 | 5,054 | 5,008 | 1,024 | 5,105 | 43,2 | 5,73 | 89,10 |
| 3,33 ohm | Tiga resistor 10 ohm paralel | Series3telemetry_20261220_205428.csv | 4,00 | 12,19 | 0,680 | 5,004 | 4,936 | 1,533 | 7,57 | 43,1 | 8,29 | 91,32 |
| 2,50 ohm | Empat resistor 10 ohm paralel | Tidak dilakukan |  |  |  |  |  |  |  |  |  |  |

Ringkasan: load regulation ADC 41,5 mV/A dan INA219 65,8 mV/A. Titik 2,50 ohm tidak dilakukan karena resistor sangat panas.

## Variasi Setpoint

Kondisi: Vin target 12 V, beban 20 ohm nominal, batas arus tercatat 4,00 A.

| VSET (V) | Target Iout (A) | File utama | Vin GUI (V) | Iin PSU (A) | Vout ADC (V) | V INA219 (V) | I INA219 (A) | Pout (W) | Duty (%) | Pin (W) | Efisiensi (%) | Error ADC (%) | Error INA219 (%) | Req terukur (ohm) |
|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3,30 | 0,165 | 3V3telemetry_20261220_210534.csv | 12,27 | 0,075 | 3,278 | 3,308 | 0,168 | 0,550 | 26,0 | 0,920 | 59,77 | -0,67 | +0,24 | 19,69 |
| 4,00 | 0,200 | 4Vtelemetry_20261220_210817.csv | 12,26 | 0,100 | 4,000 | 4,016 | 0,204 | 0,820 | 33,4 | 1,226 | 66,88 | 0,00 | +0,40 | 19,69 |
| 4,50 | 0,225 | telemetry_20261220_211144.csv | 12,26 | 0,119 | 4,499 | 4,516 | 0,230 | 1,040 | 37,8 | 1,459 | 71,28 | -0,02 | +0,36 | 19,63 |
| 5,00 | 0,250 | telemetry_20261220_211353.csv | 12,25 | 0,140 | 4,997 | 5,016 | 0,256 | 1,280 | 41,9 | 1,715 | 74,64 | -0,06 | +0,32 | 19,59 |
| 5,20 | 0,260 | telemetry_20261220_211934.csv | 12,25 | 0,150 | 5,199 | 5,216 | 0,267 | 1,390 | 43,5 | 1,838 | 75,65 | -0,02 | +0,31 | 19,54 |
| 6,00 | 0,300 | telemetry_20261220_212046.csv | 12,24 | 0,187 | 6,000 | 6,016 | 0,308 | 1,850 | 50,0 | 2,289 | 80,83 | -0,01 | +0,27 | 19,53 |
| 7,00 | 0,350 | telemetry_20261220_212231.csv | 12,22 | 0,240 | 6,997 | 7,012 | 0,360 | 2,530 | 58,1 | 2,933 | 86,27 | -0,04 | +0,17 | 19,48 |
| 8,00 | 0,400 | telemetry_20261220_212358.csv | 12,21 | 0,300 | 8,002 | 8,016 | 0,413 | 3,310 | 66,2 | 3,663 | 90,36 | +0,03 | +0,20 | 19,41 |
| 9,00 | 0,450 | telemetry_20261220_212603.csv | 12,19 | 0,370 | 8,999 | 9,020 | 0,465 | 4,200 | 74,4 | 4,510 | 93,12 | -0,01 | +0,22 | 19,40 |
| 10,00 | 0,500 | telemetry_20261220_212814.csv | 12,17 | 0,445 | 9,998 | 10,024 | 0,518 | 5,190 | 82,6 | 5,416 | 95,83 | -0,02 | +0,24 | 19,35 |

Ringkasan: error maksimum absolut ADC 0,67 persen dan INA219 0,40 persen.
