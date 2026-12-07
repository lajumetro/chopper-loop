# Desain kontrol dan verifikasinya

Dokumen ini menjelaskan hukum kontrol firmware 1.4, kenapa ia menggantikan 1.3,
dan bagaimana perbedaannya dibuktikan **sebelum** board diflash. Semua angka di
bawah berasal dari uji firmware-in-the-loop dan simulasi, belum dari pengukuran
hardware.

> **Pembaruan 2026-12-04:** di chip, ISR 40 kHz terukur 28 us (periode 25 us), jadi
> firmware sekarang berjalan di **20 kHz** (`NS` 6). Angka 40 kHz dan hasil harness di
> bawah belum dihitung ulang untuk 20 kHz; tiga skenario preset Pi gagal di 20 kHz
> sampai gain dituning ulang. Lihat `PROGRESS.md`, bagian "Sesi 2026-12-04".
>
> **Gain 20 kHz:** default tetap `VLOOP 1.0`, `ILOOP 0.8 800`, terbukti di hardware (Vo tenang).
> Harness PC menyarankan `VLOOP 2.0`, `ILOOP 0.7 1000` (respons lonjakan sedikit lebih baik),
> tetapi di board nyata itu berosilasi (sigma Vo 58 mV): harness tidak punya noise sensor dan
> jitter. Jangan mengubah default hanya berdasarkan harness. Hasil nominal gain default di
> harness: 0.4->2.5 A Vmin 4.57 V (Pi menandai undervoltage di 4.63 V), 0.4->5 A Vmin 3.96 V,
> 5->0.4 A Vmax 6.69 V. Batas uji: lonjakan khas > 4.55 V, lonjakan penuh 5 A 3.9 sampai 6.7 V.

## Target

Board harus bisa menyalakan **Raspberry Pi** dari sumber 12 V, sampai **5 A**:

| Kebutuhan | Nilai | Sumber |
|---|---|---|
| Tegangan di Pi | 5.1 V nominal, ditandai undervoltage di bawah ~4.63 V | spesifikasi catu daya resmi Pi |
| Arus | Pi 4 sampai 3 A, Pi 5 sampai 5 A (dengan perangkat USB) | idem |
| Sifat beban | lonjakan cepat ~1–2 A (boot, beban CPU, perangkat USB dicolok) | |

Setelan yang dipakai: **VSET 5.2 V** (menutup rugi kabel), **ILIM 5.5 A**, **OVP 6.5 V**,
**PWM 100 kHz**. Tombol *Preset Raspberry Pi* di tab Kontrol mengirim semuanya.

## Plant

| Besaran | Nilai | Catatan |
|---|---|---|
| L1 / C1 | 47 uH / 220 uF | dikunci spesifikasi tugas (sama dengan XL4015) |
| Resonansi LC | 1/(2 pi sqrt(LC)) = 1.56 kHz | |
| Riak iL, Vin 12 V, Vo 5.2 V | 1.74 A p-p di 40 kHz, 0.69 A p-p di 100 kHz | |
| Batas arus kontinu (CCM) | 0.87 A di 40 kHz, 0.35 A di 100 kHz | di bawahnya induktor DCM |
| Riak Vo dari ESR 0.12 ohm | 208 mV p-p di 40 kHz, 83 mV p-p di 100 kHz | |
| ADC | scan 3 kanal kontinu, 8.16 us per scan, DMA melingkar | |

Satu batas fisik menentukan semuanya. Saat beban melonjak sebesar dI, kapasitor
C1 menanggung selisih arus sampai kontroler bereaksi:

```
dV  ~  dI x t_reaksi / C          (ditambah ESR x dI)
```

Untuk dI = 2.1 A dan C = 220 uF, setiap 100 us waktu reaksi memakan ~1 V.
Karena L dan C tidak boleh diubah, satu-satunya jalan adalah memperpendek t_reaksi.

## Kenapa hukum kontrol 1.3 tidak cukup

Firmware 1.3 memakai PI tegangan tunggal pada 4 kHz (dua loop CV/CC dengan
min-selector, lihat *Riwayat* di bawah). Kp loop tegangan hanya 0.1 V/V, jadi
responsnya nyaris murni integral, dan satu tick sudah 250 us. Pada profil Pi
di harness firmware-in-the-loop:

| Lonjakan (VSET 5.2 V) | 1.3 @ 40 kHz (default 1.3) | 1.3 @ 100 kHz | **1.4 @ 100 kHz** |
|---|---|---|---|
| 0.4 -> 2.5 A, Vmin | 3.23 V | 4.58 V | **4.76 V** |
| 2.5 -> 0.4 A, Vmax | 6.58 V | 6.10 V | **5.68 V** |
| 0.4 -> 5.0 A | Vmin 2.51 V | trip OCP_PEAK | **Vmin 4.30 V, tanpa fault** |
| Waktu pulih (+-0.1 V) | ~25 ms | ~5 ms | **0.6–3.4 ms** |

![v1.3 vs v1.4 pada beban Raspberry Pi](img/kontrol_v13_vs_v14_pi.png)

Gambar dari `docs/make_figures.py`. Kedua kurva adalah `ctrlISR()` **asli** dari
masing-masing versi firmware (1.3 diarsipkan di `firmware/archive/`), dijalankan
di harness dan model plant yang sama.

## Arsitektur 1.4: kaskade average-current-mode, 20 kHz (lihat catatan di atas; 40 kHz tidak muat di CPU)

```
                 io_est = iL - Kcf C dVo/dt
                          |
Vref --(+)-- Kpv --(+)----+--> jepit 0..ILIM --> iref --(+)-- PI arus --(+)--> u --> d = u / Vin
        |                                           |                     |
        Vo                                          iL                    Vo (feed-forward)
```

```cpp
icF += IC_ALPHA * (Kcf * C_OUT * (vo - voPrev) * CTRL_HZ - icF);   // arus kapasitor
const float io   = ia - icF;                                       // arus beban
const float iraw = io + Kpv * ev;                                  // loop tegangan
float iref = clamp(iraw, 0, ilim);                                 // CC = iref di ILIM
const float ei = iref - ia;                                        // loop arus
Ii += Kii * ei * TS;
float u = clamp(vo + Kpi * ei + Ii, 0, DMAX * vin);                // + anti-windup
```

Hal-hal yang membuatnya bekerja:

1. **Lonjakan beban terlihat dalam satu tick.** Saat beban naik, Vo mulai turun dan
   C dVo/dt langsung menaikkan io_est, sehingga iref ikut naik tanpa menunggu
   integrator. Loop arus kemudian menaikkan iL secepat yang diizinkan L.
2. **Batas arus adalah bagian struktur.** iref tidak pernah melebihi ILIM, jadi CC
   tidak butuh pemilih CV/CC, gerbang masuk, jendela anti-windup, atau pembatas
   laju u. Empat mekanisme 1.3 hilang dengan sendirinya. Hubung singkat ditahan di ILIM
   (seperti power supply lab); analog watchdog tetap menjadi pengaman kedua.
3. **Satu integrator.** Di mode CV, iL saling meniadakan sehingga hukum efektifnya
   PID tegangan: P = Kpi Kpv, I = Kii Kpv, D = Kpi Kcf C. Di mode CC ia menjadi PI
   arus murni. Integrator Ii dipakai bersama, sehingga perpindahan mode kontinu.
   Integrator tegangan terpisah sengaja tidak dipakai: dua integrator berantai
   ditambah resonansi LC membuat versi awal rancangan ini berosilasi.
4. **Loop 40 kHz, jendela ADC 3 scan (24.5 us).** Jendela sepanjang ~1 periode PWM
   40 kHz meniadakan riak, sekaligus menjaga keterlambatan sensor kecil (~12 us).
   Perekam dan proteksi berbasis tick ikut diturunkan dari milidetik.
5. **PWM default 100 kHz.** Di 40 kHz, beban Pi saat idle (~0.4 A) berada di DCM,
   penguatan plant berubah, dan transien memburuk (lonjakan 0.4 -> 2.5 A: 3.7 V).

| Gain | Default | Satuan | Perintah |
|---|---|---|---|
| Kpv | 1.0 | A/V | `VLOOP <kp>` |
| Kpi, Kii | 0.8, 800 | V/A, V/(A s) | `ILOOP <kp> <ki>` |
| Kcf | 1.0 | (bobot C dVo/dt) | `CFF <k>`, turunkan bila turunan Vo terlalu bising di hardware |

Gain dipilih dari sweep di harness (`Kpv` 0.5–2, `Kpi` 0.8–1.6, `Kii` 500–2000,
filter turunan 0.3–1), lalu diuji pada sudut toleransi komponen. Gain lebih agresif
(Kpi 1.3) memberi transien sedikit lebih baik di nilai nominal, tetapi berosilasi pada
ESR tinggi + L turun 20 %, jadi tidak dipakai.

## Verifikasi tanpa hardware

### Firmware-in-the-loop (`tests/host/test_control.cpp`)

`ctrlISR()`, `ADC_IRQHandler()`, `outputOn()` dan state machine proteksi
**diambil apa adanya dari `buck_ctrl.ino`** oleh `tests/host/extract.py`, lalu
dikompilasi dengan g++ di PC. Register (TIM1, GPIOB, ADC1) diganti struct tiruan.
Tiap tick, harness:

- menulis scan ADC (8.16 us per scan) ke buffer DMA melingkar dari keadaan plant;
  fase sampel terhadap PWM deterministik (ADC dan TIM1 dari satu kristal) ditambah
  jitter, dan Vo terukur membawa riak ESR,
- mengecek analog watchdog per scan, sehingga latensi trip realistis,
- mengintegrasi plant (CCM + DCM) dengan duty dari `TIM1->CCR1` dan pin SD.

Hasil 1.4 (`python tests/run_tests.py --host`), profil Pi pada 100 kHz:

| Lonjakan | Vmin | Vmax | Pulih |
|---|---|---|---|
| 0.4 -> 2.5 A | 4.76 V | 5.21 V | 0.6 ms |
| 2.5 -> 0.4 A | 5.16 V | 5.68 V | 0.9 ms |
| 1.0 -> 4.0 A | 4.60 V | 5.21 V | 0.8 ms |
| 4.0 -> 1.0 A | 5.19 V | 5.85 V | 0.7 ms |
| 0.4 -> 5.0 A | 4.30 V | 5.21 V | 1.1 ms |
| 5.0 -> 0.4 A | 5.04 V | 6.31 V | 3.4 ms |

Skenario lain yang ikut diuji di 40 dan 100 kHz: start dan ramp, regulasi di 90 %
ILIM, STEP naik/turun, masuk dan keluar CC, STEP turun dari CC, hubung singkat,
spike arus satu sampel (jalur AWD), dan UVLO.

### Ketahanan terhadap toleransi komponen

Delapan sudut C1 176/264 uF (+-20 %), ESR 0.05/0.30 ohm, L1 37.6/56.4 uH (+-20 %,
induktor yang mendekati saturasi kehilangan induktansi), profil Pi penuh:

| PWM | Vmin terburuk | Vmax terburuk | Pulih terburuk | Fault |
|---|---|---|---|---|
| 100 kHz | 4.00 V | 7.04 V | 6.9 ms | 0 |

Vmax 7.04 V terjadi saat beban 5 A dilepas seketika dengan C -20 %, ESR tinggi, dan L +20 %.
Karena itu preset Pi memasang OVP 6.5 V: di kondisi seburuk itu output diputus
daripada membiarkan 7 V sampai ke Pi.

### Simulator GUI (`gui/buckgui/sim.py`)

Logika kontrol yang sama ditulis ulang di Python untuk mode Simulasi di GUI. Uji
`tests/test_python.py` memastikan default gain, batas perintah, dan CTRL_HZ sama
dengan firmware, dan profil Pi di simulator memberi angka yang cocok dengan harness
(selisih < 0.1 V).

## Batasan yang tersisa

- **Semua angka berasal dari model.** Noise ACS712 nyata, induktansi parasit, rugi
  switching, dan saturasi L1 belum ikut. Langkah pertama di board: ukur `isr=` di
  PAR (durasi ISR, periode 50 us), lalu rekam lonjakan beban di tab Scope.
- **Lonjakan penuh 5 A dekat batas fisik.** Saat beban dilepas, iL hanya bisa turun
  secepat Vo / L (~110 A/ms), dan C1 menyerap sisanya. 6.3 V selama < 1 ms adalah
  hasil terbaik untuk L dan C ini. Lonjakan khas Pi (<= 2 A) tetap di 4.76–5.68 V.
- **40 kHz** tetap bisa dipakai untuk beban tetap, tetapi di bawah 0.87 A induktor
  DCM dan transien memburuk. Keluar dari CC di 40 kHz overshoot ~0.7 V
  (100 kHz < 0.1 V).
- Kapasitas hardware untuk 5 A kontinu (C9, L1, trace, pendinginan D1/Q2) belum
  terverifikasi, lihat [HARDWARE_5A.md](HARDWARE_5A.md).

## Riwayat: 1.2 -> 1.3

Sebelum arsitektur kaskade, firmware 1.3 menambal hukum PI tegangan 1.2 dengan empat
mekanisme. Semuanya ditemukan oleh uji firmware-in-the-loop:

| Gejala 1.2 | Perbaikan 1.3 |
|---|---|
| Vo turun ~3 % di 90 % ILIM (riak memindahkan loop ke CC) | gerbang masuk CC + histeresis |
| STEP 6 -> 5 V: Vo jatuh ke 1.4 V | jendela anti-windup u +- SELM |
| STEP 5 -> 7 V: iL ~3 A, trip OCP | pembatas laju naik u (USLEW) |
| STEP 7 -> 5 V dari CC: Vo jatuh ke 0 V | transfer bumpless integrator |

![v1.2 vs v1.3 (arsip)](img/kontrol_v12_vs_v13.png)

Tambalan itu memperbaiki skenario setpoint, tetapi tidak mengatasi akar masalah
untuk beban Pi, yaitu waktu reaksi. Firmware 1.4 menggantinya dengan struktur yang
tidak membutuhkan tambalan tersebut.
