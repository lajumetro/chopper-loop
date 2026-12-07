# Protokol serial buck_ctrl (firmware 1.4)

Sumber kebenaran: komentar header `firmware/buck_ctrl/buck_ctrl.ino`. Konstanta,
parser, dan batas yang sama dipakai GUI di `gui/buckgui/protocol.py`.
`tests/test_python.py` mengecek bahwa keduanya tidak menyimpang (batas clamp,
daftar fault, whitelist ESP, STEP_MAX, DMAX, default gain).

## Lapisan fisik

| Port | Lokasi | Format baris |
|---|---|---|
| USB CDC | konektor USB-C Black Pill, VID 0x0483 | teks polos, diakhiri `\n` |
| USART2 | PA2 (TX) / PA3 (RX) ke ESP32-C3 GPIO20 / GPIO21 | `<payload>*HH\n` |

Keduanya 115200 8N1. Perintah tidak peka huruf besar/kecil. Balasan selalu
`OK ...` atau `ERR <kode>`, ke port asal perintah saja. Telemetri dan event
dikirim ke kedua port.

### Framing port ESP

`HH` = jumlah semua byte payload mod 256, ditulis dua digit hex huruf besar.

```
PING*2E      ->  PONG*34
```

Baris masuk tanpa checksum atau dengan checksum salah dibuang dan dihitung
(`PAR uerr=`). Ini termasuk log boot ROM ESP32-C3 yang keluar di GPIO21 saat ESP
menyala, jadi sampah tersebut tidak pernah dieksekusi sebagai perintah. Baris
keluar yang tidak muat di buffer TX dibuang utuh (`PAR udrop=`), tidak pernah
terkirim sepotong.

## Perintah

| Perintah | Rentang | Keterangan |
|---|---|---|
| `ON` / `OFF` / `CLR` | | output on, off, hapus fault. ON ditolak saat fault, sensor ACS tidak valid, atau Vin < UVLO |
| `VSET <V>` | 0 sampai 12 | setpoint, dirampa dengan laju SLEW |
| `ILIM <A>` | 0.1 sampai 6 | batas arus CC. Ambang analog watchdog = ILIM + 1.5 A |
| `SLEW <V/s>` | 0.1 sampai 100 | laju ramp setpoint |
| `VLOOP <kp>` | 0 sampai 5 A/V | loop tegangan luar: referensi arus per volt galat, default 1.0 |
| `ILOOP <kp> <ki>` | kp 0 sampai 5 V/A, ki 0 sampai 10000 V/(A s) | loop arus dalam, default 0.8 800 |
| `CFF <k>` | 0 sampai 2 | bobot estimasi arus kapasitor C dVo/dt, default 1.0 (lihat KONTROL.md) |
| `FREQ <Hz>` | 10000 sampai 100000 | frekuensi PWM, hanya saat OFF (`ERR OUTPUT_ON`), default 100000 |
| `OVP <V>` / `UVLO <V>` | 3 sampai 13 / 7 sampai 18 | proteksi tegangan keluar / masuk |
| `RATE <ms>` | 20 sampai 5000, 0 = mati | periode telemetri `DAT` |
| `WDT <ms>` | 200 sampai 60000, 0 = mati | comm watchdog: tanpa perintah selama ini, output OFF dan fault `COMM_TIMEOUT` |
| `ZERO` | | nol-kan offset ACS712. Hanya saat OFF, tanpa arus |
| `CAL VOZ [V]` | acuan < 2 V | offset PA0 dalam count. Tanpa argumen memakai INA219. Jalankan sebelum `CAL VO` |
| `CAL VO [V]` | Vo > 1 V | gain tegangan keluar. Tanpa argumen memakai INA219 |
| `CAL VI <V>` | Vin > 3 V | gain tegangan masuk, acuan wajib |
| `CAL IA [A]` | arus > 0.3 A | gain ACS712. Tanpa argumen memakai INA219 |
| `STEP <V>` | \|dV\| <= 3 V, hanya RUN | loncat setpoint tanpa ramp, memicu perekam |
| `CAP` | | status perekam |
| `CAP ARM [div] [pre]` | div 1 sampai 100 | rekam tiap `div` tick (20 kHz / div), `pre` sampel sebelum pemicu |
| `CAP TRIG` / `CAP DUMP` / `CAP OFF` | | picu manual, kirim isi, matikan |
| `GET` | | balas `PAR,...` |
| `PING` / `ID` / `RESET` | | `PONG`, info versi, reset MCU |

Kode `ERR`: `CMD`, `ARG`, `RANGE`, `BUSY` (sudah RUN, atau dump sedang berjalan),
`NOT_IDLE`, `NOT_RUN`, `OUTPUT_ON`, `STEP_TOO_BIG`, `NOT_ARMED`, `CAP_NOT_READY`,
`ADC_CLIP`, `NEED_V>1`, `NEED_V<2`, `NEED_V>3`, `NEED_I>0.3`. `ON` juga bisa ditolak
dengan `FAULT` (CLR dulu), `SENSOR` (ACS tidak valid), atau `UVLO` (Vin < UVLO).

## Keluaran

### Telemetri

```
DAT,ms,state,mode,fault,vset,ilim,vin,vout,i_acs,v_ina,i_ina,p_out,duty%
```

`state`: 0 IDLE, 1 PRECHARGE, 2 RUN, 3 FAULT. `mode`: 0 CV, 1 CC.
`fault`: indeks ke daftar fault di bawah.

### Event

```
EVT,STATE,<IDLE|PRECHARGE|RUN|FAULT>
EVT,FAULT,<kode>,<nama>
EVT,TRIP,peak=,avg=,lim=,zero=,ipk=,iavg=,itrip=,vo=,duty=,st=
EVT,CAP,DONE,reason=<MANUAL|STEP|FAULT>,n=<sampel>
```

`EVT,TRIP` menyusul `FAULT OCP_PEAK`. `peak`/`avg`/`lim`/`zero` dalam count ADC
kanal ACS (3 scan terakhir di buffer DMA saat trip), `ipk`/`iavg`/`itrip` dalam
ampere. Cara baca: `ipk` tinggi tetapi `iavg` dekat nol berarti satu spike (noise).
`iavg` ikut tinggi berarti arus nyata.

| Kode | Fault | Pemicu |
|---|---|---|
| 1 | `OVP_OUT` | Vo > OVP selama 1 ms |
| 2 | `OCP_PEAK` | satu sampel ADC ACS > ILIM + 1.5 A (analog watchdog, SD dinaikkan di ISR) |
| 3 | `OCP_AVG` | arus rata-rata > ILIM + 0.5 A selama 20 ms |
| 4 | `UVLO_IN` | Vin < UVLO selama 10 ms |
| 5 | `OVP_IN` | Vin > 21 V selama 2 ms (VCC IR2113) |
| 6 | `SENSOR` | sensor arus tidak valid |
| 7 | `SENSE_MISMATCH` | ADC dan INA219 berbeda > 1.5 V |
| 8 | `COMM_TIMEOUT` | WDT aktif dan tidak ada perintah |
| 9 | `STALL` | duty maksimum, Vo tertahan > 1 V di bawah setpoint, tanpa arus, 500 ms |
| 10 | `BOOTSTRAP` | Vin - Vo < 11 V terlalu lama, kapasitor bootstrap tidak terisi |

### Parameter (`GET`)

```
PAR,vset=,ilim=,slew=,freq=,kpv=,kpi=,kii=,cff=,ovp=,uvlo=,rate=,wdt=,
    gvo=,vooff=,gvi=,gia=,acszero=,acsdiv=,ina=,isr=,uerr=,udrop=
```

`isr` = durasi `ctrlISR` terlama sejak `GET` sebelumnya, dalam mikrodetik (diukur
dengan cycle counter DWT). Periode loop 50 us; GUI memberi peringatan di atas 60 %.

```
```

### Perekam (scope)

Perekam berjalan di ISR kontrol 20 kHz, 1024 sampel, laju 20 kHz / div. Sejak boot
ia aktif sebagai kotak hitam (div 4 = 10 kHz, sekitar 100 ms sebelum pemicu) dan
membeku saat fault. Jendela di GUI: div 1 / 4 / 20 / 80 = 26 ms / 102 ms / 512 ms / 2 s.
Rekaman yang belum di-dump tidak pernah ditimpa diam-diam.

```
CAP,HDR,n=,hz=,pre=,reason=,fault=,vset=,ilim=,kpv=,kpi=,kii=,cff=,freq=
CAP,<k>,<vo mV>,<ia mA>,<ipk mA>,<vref mV>,<duty 0.01%>
CAP,END
```

`k` = indeks relatif terhadap pemicu (negatif = sebelum). `ipk` = sampel ACS
tertinggi di jendela ADC satu tick, untuk membedakan spike dari arus rata-rata.

Alur uji step yang dipakai GUI:

1. `CAP ARM <div> <pre>`
2. tunggu `pre` sampel terisi (pre x div / 40000 detik)
3. `STEP <V>`
4. tunggu `EVT,CAP,DONE`
5. `CAP DUMP`

## Jembatan WiFi (ESP32-C3)

ESP tidak mengontrol apa pun: ia meneruskan perintah dan menyiarkan baris STM32.
Hanya perintah di whitelist `ALLOWED[]` (`esp_bridge.ino`) yang diteruskan,
dan satu perintah dalam perjalanan pada satu waktu (antrean 8, timeout 800 ms).

| Endpoint | Isi |
|---|---|
| `GET /` | dashboard web (`web_page.h`) |
| `GET /events` | Server-Sent Events, lihat bawah |
| `GET /cmd?c=VSET%205` | `Q <id>` (masuk antrean) atau `ERR <alasan>` |

```
data: <baris STM32 apa adanya>
event: ack    data: <id>|ok|err|timeout|<balasan>
event: link   data: online=,rx=,bad=,tx=,to=,q=,sse=,rssi=,ip=,sta=
```

GUI desktop (`transport.py`, mode WiFi) mengubah ack `timeout` dan penolakan `/cmd`
menjadi baris `ERR ESP_<alasan>` sehingga diproses sama seperti penolakan firmware.

Konsol USB ESP (115200): perintah STM32 diteruskan apa adanya, ditambah
`!stat`, `!mon`, `!wifi`, `!help`.
