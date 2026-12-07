# Closed-Loop Buck Converter

Buck converter asinkron dengan **L dan C yang sama seperti modul XL4015** (47 uH,
220 uF). Bedanya, IC kontrolnya diganti mikrokontroler yang menjalankan kontrol
digital kaskade (loop arus di dalam loop tegangan) pada 20 kHz. Target pemakaian:
**menyalakan Raspberry Pi 5 V sampai 5 A** dari sumber 12 V. Paket ini juga berisi
jembatan WiFi dan aplikasi desktop untuk memantau, menyetel, mengkalibrasi, dan
menguji respons step.

![GUI Buck Monitor, tab Monitor](docs/img/gui_monitor.png)

| | |
|---|---|
| Masukan | 11.5 sampai 21 V (UVLO default 10 V, OVP masuk 21 V untuk VCC IR2113) |
| Keluaran | 0 sampai 12 V, ILIM 0.1 sampai 6 A, mode CV/CC otomatis |
| Daya | STP65NF06 high-side (IR2113 + bootstrap), dioda MBR2045CT, L1 47 uH, C1 220 uF |
| Sensor | ADC STM32 untuk Vin/Vo, ACS712-20A untuk iL, INA219 (shunt 10 mohm) sebagai acuan independen |
| Kontrol | kaskade average-current-mode 20 kHz (loop tegangan -> referensi arus dijepit ILIM -> loop arus), estimasi arus beban dari C dVo/dt, feed-forward Vo dan Vin; PWM 10 sampai 100 kHz (default 100) |
| Proteksi | OCP puncak lewat analog watchdog ADC (SD di ISR, latensi sekitar 8 us), OCP rata-rata, OVP keluar/masuk, UVLO, stall, bootstrap, ketidakcocokan sensor, comm watchdog, IWDG |
| Antarmuka | USB CDC, UART berchecksum ke ESP32-C3, dashboard web + Server-Sent Events |

> **Status:** firmware 1.4, jembatan ESP, dan GUI 2.0 sudah dikompilasi dan lolos
> seluruh uji otomatis (simulasi dan firmware-in-the-loop), tetapi **belum diflash
> ke board**. Hardware terakhir diuji dengan firmware 1.1. Lihat
> [PROGRESS.md](PROGRESS.md) untuk urutan bring-up.

## Arsitektur

```
              USB CDC (teks)                      UART 115200, <baris>*HH
   PC  <------------------------------>  STM32F411  <-------------------->  ESP32-C3
 Buck Monitor                           buck_ctrl.ino                      esp_bridge.ino
 (Tkinter)    <----- HTTP /cmd + SSE /events (WiFi) --------------------->  dashboard web
                                            |
                         TIM1 PWM PA8 -> IR2113 -> Q2 -> L1/C1 -> beban
                         ADC1 + DMA (Vo, iL, Vin), INA219 (I2C)
```

- **STM32 memegang semua kontrol dan proteksi.** ESP hanya meneruskan perintah yang
  ada di whitelist dan menyiarkan telemetri. Kalau ESP mati atau mengirim sampah,
  checksum menolaknya dan konverter tetap jalan.
- Sumber kebenaran protokol: [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Desain kontrol

Dengan L dan C terkunci, satu batas fisik menentukan segalanya: saat beban melonjak
dI, kapasitor 220 uF menanggung selisih arus selama kontroler belum bereaksi
(dV ~ dI x t_reaksi / C, sekitar 1 V per 100 us untuk 2 A). Raspberry Pi menandai
undervoltage di bawah ~4.63 V. Firmware 1.3 (PI tegangan, 4 kHz) bereaksi dalam
~1 ms, jadi lonjakan beban Pi menjatuhkan Vo sampai 3.2 V.

Firmware 1.4 memakai **kaskade average-current-mode pada 20 kHz**. Lonjakan beban
terdeteksi lewat C dVo/dt dalam satu tick (50 us), loop arus langsung menaikkan iL,
dan batas arus menjadi bagian struktur (referensi arus dijepit ILIM, hubung singkat
ditahan di CC).

![v1.3 vs v1.4 pada beban Raspberry Pi](docs/img/kontrol_v13_vs_v14_pi.png)

| Profil Pi (VSET 5.2 V, ILIM 5.5 A) | v1.3 @ 40 kHz | v1.3 @ 100 kHz | **v1.4 @ 100 kHz** |
|---|---|---|---|
| 0.4 -> 2.5 A, Vmin | 3.23 V | 4.58 V | **4.76 V** |
| 2.5 -> 0.4 A, Vmax | 6.58 V | 6.10 V | **5.68 V** |
| 0.4 -> 5.0 A | Vmin 2.51 V | trip OCP | **Vmin 4.30 V, tanpa fault** |
| Waktu pulih (+-0.1 V) | ~25 ms | ~5 ms | **0.6–3.4 ms** |

Kurva di atas adalah `ctrlISR()` **asli** kedua versi yang dijalankan di harness
firmware-in-the-loop, bukan simulasi terpisah. Desain, alasan, uji ketahanan terhadap
toleransi komponen (C, ESR, L +-20 %), dan batasannya ada di
[docs/KONTROL.md](docs/KONTROL.md). Kesiapan board untuk 5 A kontinu (kapasitor
input, induktor, trace, pendinginan) ada di [docs/HARDWARE_5A.md](docs/HARDWARE_5A.md).

## GUI (Buck Monitor 2.0)

```
pip install pyserial matplotlib
python gui/buck_monitor.py            # pilih USB / WiFi / Simulasi di header
python gui/buck_monitor.py --sim      # langsung ke simulator, tanpa board
python gui/tools/install_shortcut.py  # Windows: shortcut berlogo di Desktop + Start Menu, klik 2x
```

Mode **Simulasi** menjalankan model plant yang sama dengan uji otomatis, jadi
semua fitur bisa dicoba tanpa hardware, termasuk beban berbasis arus (0.5 / 2.5 / 5 A)
untuk meniru Raspberry Pi. Mode USB hanya menampilkan port STM32 dan baru
menganggap tersambung setelah board menjawab sebagai firmware BuckCtl.

| Tab | Isi |
|---|---|
| Monitor | 6 kartu KPI, grafik V/I/duty bertaut dengan crosshair, diagram rangkaian beranimasi, pemeriksaan otomatis (diagnosis fault, offset sensor, bootstrap, saturasi duty, ketidakcocokan ADC/INA219), rekam CSV |
| Kontrol | setpoint, proteksi, gain kaskade, **preset Raspberry Pi** (5.2 V, ILIM 5.5 A, OVP 6.5 V, 100 kHz), profil JSON, terminal dengan riwayat |
| Scope | uji step dengan perekam 20 kHz di firmware (jendela 26 ms sampai 2 s), metrik otomatis (rise, overshoot, settling, galat tunak, noise), overlay pembanding, ekspor PNG/CSV, kotak hitam fault otomatis |
| Kalibrasi | wizard 5 langkah berurutan (ZERO, CAL VOZ, CAL VO, CAL VI, CAL IA) dengan syarat yang dicek langsung dari telemetri |
| Log | riwayat fault, filter pesan, simpan |

Tombol **OFF (Esc)** selalu terlihat. Ctrl+1 sampai 5 berpindah tab, F5 membaca
parameter. Fault aktif memunculkan banner merah dengan tombol CLR. Heartbeat
otomatis menjaga comm watchdog firmware. Tema gelap/terang tersedia.

![Scope: step 5 -> 7 V di jendela 26 ms, Kpv 1 default (hijau) vs Kpv 0.3 (biru)](docs/img/gui_scope_compare.png)

| | |
|---|---|
| ![Kalibrasi](docs/img/gui_kalibrasi.png) | ![Fault OCP_PEAK + diagnosis (PWM 10 kHz sengaja, riak melewati ambang AWD)](docs/img/gui_fault.png) |
| ![Kontrol](docs/img/gui_kontrol.png) | ![Tema terang](docs/img/gui_monitor_light.png) |

## Hardware

Ringkasan analisis kesiapan arus 5 A ada di [docs/HARDWARE_5A.md](docs/HARDWARE_5A.md).
File skematik dan sumber proyek KiCad tidak dipublikasikan di repository ini; berikut
tampilan preview 3D PCB beserta model interaktifnya:

- **[Model 3D Interaktif (STL)](hardware/buck_converter_3d.stl)** — buka tautan ini di GitHub untuk memutar/zoom model 3D PCB langsung di browser.

![Preview 3D PCB Closed-loop Buck Converter (tampak isometrik)](docs/img/hardware_3d_iso.png)

| | |
|---|---|
| ![Tampak atas (komponen THT & modul)](docs/img/hardware_3d_top.png) | ![Tampak bawah (komponen SMD & silkscreen)](docs/img/hardware_3d_bottom.png) |

## Struktur

> Catatan: Repository publik ini memuat source code GUI (`gui/`), dokumentasi, serta
> gambar preview dan model 3D PCB. Source code firmware (`firmware/`), skrip uji (`tests/`),
> dan file skematik/sumber KiCad disimpan secara privat.

```
gui/buck_monitor.py          titik masuk GUI (jalankan dengan --sim untuk mode simulasi)
gui/buckgui/                 app, tabs, widgets, transport (USB/WiFi/sim), sim, analysis, report
gui/assets/, gui/tools/      logo (buck.ico/png) dan skrip pemasang shortcut
gui/captures/                rekaman sampel fault CSV
gui/legacy/                  GUI 1.x (arsip)
docs/KONTROL.md              desain dan analisis loop kontrol kaskade
docs/HARDWARE_5A.md          analisis kesiapan hardware 5 A
docs/PROTOCOL.md             spesifikasi protokol serial & WiFi
docs/img/                    tangkapan layar GUI, kurva kontrol, dan render 3D PCB
hardware/buck_converter_3d.stl   model 3D PCB interaktif (Binary STL)
PROGRESS.md                  catatan kerja dan riwayat pengujian hardware
```
