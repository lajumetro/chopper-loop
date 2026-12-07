# Progress: Power Electronics (closed-loop buck, STM32F411)

Terakhir diperbarui: 2026-12-04. Catatan serah terima untuk agent berikutnya.
Tandai jelas mana yang sudah terbukti di hardware dan mana yang cuma perkiraan.

## SERAH TERIMA 2026-12-04, sesi 2d (baca ini dulu)

Board dengan firmware 2c: start-up beres (pemilik). 11:03 OCP_PEAK saat ngecas perangkat di ILIM 1 A: loop
memang menahan 1 A (CC, Vo turun 4.5 V), riak + derau menyentuh AWD 2.5 A. Saran: ILIM 3. 11:06 dengan ILIM 3:
perangkat dicolok, Vo pulih ke 5.0 V di ~1.9 A (ACS) dalam ~3 ms, lalu ~40 ms normal, trip di satu sampel
4.59 A (ambang 4.49). Riak teoretis 0.7 App (puncak ~2.25 A); sampel 3.3-4.0 A sesekali = derau. Di ILIM >= 2.5
filter "abaikan satu" mati, dan batas fisik 2c memakai on-time 2 d / f (2.7 A di d 46 %) sehingga spike lolos.
Perbaikan: on-time jendela = d / f (PWM edge-aligned, jendela 8.16 us < periode 10 us; rumus umum n periode +
sisa untuk PWM > 122 kHz). Batas jadi ~1.65 A di 100 kHz. Harness 7b3 (hanya 100 kHz; di 40 kHz lompatan 2.7 A
memang mungkin secara fisik): spike +2.7 A di beban 1.9 A tidak trip, hubung singkat ILIM 3 tetap ditahan/trip.
Batas lama gagal di 7b3. Semua tes lolos, firmware 67,860 B, belum diflash.
Catatan: kolom `ina` di telemetri macet 1.684 A di semua baris (juga saat beban ~0), INA219 tampaknya berhenti
terbaca/terupdate; belum diselidiki. Derau ACS di PA1 (spike +1.5..2.7 A) layak diredam di hardware (RC di PA1).
ESP bridge: kode tidak berubah untuk 2b-2d (BREF sudah di whitelist), tetapi ESP di board masih build lama ->
perlu diflash ulang. `config.h` kini AP `SMARTBUCK` / WPA2, password diisi pemilik; STA masih kosong (hanya AP,
http://192.168.4.1). Kompilasi OK 1,036,801 B. Belum diflash.

Sesi 2e:
- INA219 "macet": bila baca I2C gagal, firmware dulu terus mengirim vIna/iIna lama. Sekarang:
  - `i2cRecover()` (9 pulsa SCL + STOP) tiap retry 1 s.
  - Nilai di-nol-kan saat gagal.
  - DAT dapat field ke-15 `ina_ok`.
- GUI: tile arus menampilkan "INA x A · ACS x A · ILIM". Grafik INA dikosongkan saat tidak terbaca. `ina_valid()` di tabs.py, `Dat.ina_ok` (-1 = firmware lama).
- Web ESP: INA ditampilkan "--" saat ina_ok=0.
- Tes lolos. STM32 68,260 B, ESP 1,037,181 B. Belum diflash.
- WiFi (pemilik): AP SMARTBUCK terlihat, tapi Windows "can't connect" saat ESP terpasang di PCB. Saat ESP dicabut dari PCB (daya USB), bisa konek.
- Dari kicad_pcb:
  - Pin 5V ESP (U3) ada di net `5V_SU`, bersama Black Pill pin 21, Vcc ACS712, J3 pin 1, C16 100 uF dan J2 pin 2.
  - Sumbernya L7805 (net `5V`) lewat jumper J2 (PSU_LUAR).
  - Ada keepout "nono" F.Cu/B.Cu di x 187..213, y 87.7..93.9 (ESP di 200.5, 79.9).
- `WIFI_TX_POWER` 8.5 dBm diaktifkan di config.h. Ini gejala khas SuperMini C3: association gagal di daya pancar penuh, makin parah dekat bidang ground.
- Belum terbukti. Uji berikutnya:
  - Bandingkan buck OFF vs ON.
  - Ukur 5V_SU saat konek.
  - Cek tidak ada logam/L1/heatsink dekat antena.
  - Flash ESP saat dilepas dari PCB, supaya USB tidak beradu dengan 5V dari L7805.
- Hasil (pemilik): WiFi bisa konek setelah flash (TX 8.5 dBm). Lalu halaman web: "Ditolak ESP: ERR QUEUE_FULL".
  - Antrean ESP (8) hanya mengirim satu perintah per balasan STM32, timeout 800 ms. Penuh berarti STM32 lambat atau
    tidak membalas, dan klik/GUI terus menambah.
  - Penyebab pastinya belum diketahui. Yang perlu dilihat di footer web: `to=` (timeout) dan `q=`, serta `uerr=` di PAR.
    Bila `to` naik terus, jalur ESP TX -> PA3 bermasalah (J3 berbagi net, adaptor USB-serial di J3?).
  - Perbaikan di ESP:
    - Setelan/baca yang sama (VSET, ILIM, ..., GET, PING, ID) yang masih antre diganti nilai terbaru, tidak menambah slot.
    - OFF masuk paling depan dan selalu diterima; bila penuh, entri terakhir dibuang dengan ack.
  - test_link bagian 10. ESP 1,037,793 B, belum diflash.
- Lanjutan (pemilik): ON dari web -> "tidak ada balasan dari STM32 (timeout)". Telemetri STM->ESP jalan
  (STM ONLINE), jadi arah ESP->STM yang gagal; STM32 tidak menjalankan ON (bila menerima tapi menolak,
  ERR akan sampai).
  - PCB benar: ESP GPIO21 (TX_ESP) -> U1 pad 32 = PA3 (RX USART2); GPIO20 <- pad 33 = PA2. Juga J3 pin 2/3.
  - Protokol lolos test_link end-to-end, jadi dugaan utama hardware: solder pin 21 ESP / A3 Black Pill, jalur,
    atau adaptor di J3 yang ikut menggerakkan PA3.
  - Ditambah PAR `urx=` (byte mentah masuk port ESP di STM). Uji: GET lewat USB, tekan ON di web, GET lagi:
    - urx tetap: tidak ada sinyal sampai PA3 (cek solder/kontinuitas, PA3 idle ~3.3 V).
    - urx & uerr naik: sinyal sampai tapi rusak.
    - urx naik, uerr tetap: diterima; periksa lagi.
  - STM_LINE_MAX ESP dinaikkan 320 -> 420 (PAR kini ~305 karakter; GET lewat web bisa terpotong).
  - STM32 68,284 B, ESP 1,037,795 B, belum diflash.
  - Hasil (pemilik): BERES, penyebabnya masalah hardware (sambungan), bukan firmware. ON dari web sekarang jalan.
    Detail perbaikan fisik tidak dilaporkan. Terbukti di hardware: WiFi AP SMARTBUCK (TX 8.5 dBm) dan perintah
    web -> STM32. Belum jelas dilaporkan terbukti: filter spike 2d/2e (ILIM 3 saat ngecas), INA ina_ok/i2cRecover,
    antrean ESP (coalescing/OFF di depan), `urx=`. Langkah berikut: uji ngecas perangkat di ILIM 3, cek kolom INA
    bergerak dan sebanding dengan ACS.
- Raspberry Pi sebagai beban (pemilik): "cuma 0.5 A" di PSU Longwei, GUI 1 A. Rekaman 11:40: ilim=1.0
  (default saat boot, ILIM tidak disimpan), CC menahan 1 A, Vo turun ke ~4.5 V, lalu OCP_PEAK. 0.5 A di PSU adalah
  arus INPUT di 12 V (~6 W in vs ~4.5 W out), wajar untuk buck. Saran: ILIM 3 dan VSET 5.1 setelah tiap boot;
  knob arus PSU >= 2 A.
- Lanjutan Raspi 5 (pemilik): masuk desktop OK, buka Firefox -> Raspi mati. Tidak ada fault di STM32. Sudah dicoba
  ILIM 5.5, VSET 5.2, PSU Longwei / adaptor 12V 2A / PSU 12V 30A: tetap mati, arus di GUI maks ~1 A.
  Ngecas pod 2 A stabil (terbukti). Dugaan (BELUM terbukti, tidak ada rekaman): undervoltage sesaat di pin
  Raspi saat lonjakan beban (respons transien loop dan/atau drop kabel), tak terlihat di telemetri 100 ms.
  Pemilik berhenti di sini. Bila dilanjutkan: `dmesg -w` di Raspi, CAP ARM 200 1000 + CAP TRIG, ukur di pin
  GPIO, lalu baru setel kpv/kpi/kii di board. Raspi 5 resmi butuh USB-C PD 5V 5A: masuk "batasan/future work".
  Juga: ILIM/VSET tidak disimpan saat boot (default 1 A) -> kandidat perintah SAVE ke flash.

## SERAH TERIMA 2026-12-04, sesi 2c

Hasil board firmware 2b (pemilik): langsung OCP_PEAK saat ON, 4x berturut-turut (captures 10:52:24..10:52:53).
Semua saat start-up (Vo 0.6-0.9 V, vref 0.06-0.12 V), bukan saat cabut beban. Isi rekaman: tiap burst 1 us
(duty 10 % selama satu tick = 5 periode PWM) memberi ipk 0.4-0.6 A, cocok dengan hitungan (Vin/L x 1 us
bertingkat 5 siklus, Vo naik ~0.1 V per burst = ~25 uC, juga cocok). Sesekali satu sampel ACS 3.0-3.7 A
dengan sampel tetangga 0.1-0.4 A: mustahil secara fisik (naik maks ~0.7 A per 8.16 us di duty 10 %), jadi
derau switching di PA1. Filter lama (abaikan satu, trip bila ada lagi dalam 2 ms) kalah karena spike muncul
hampir tiap burst (10:52:43: dua spike berjarak 0.2 ms). Catatan: PAR di latest_fault.txt tanpa `ton=`
berarti GUI yang dipakai masih instance lama; firmware sudah 2b (duty 10 % = 1 us).

Perubahan: `awdImpossibleStep()` di ADC_IRQHandler. Sampel pemicu (dicari dari DMA NDTR) dibandingkan
dengan sampel ACS sebelumnya; bila lompatannya > (Vin-Vo)/(0.8 L) x min(T_SCAN, 2d/f) x 1.5 + 0.3 A, itu
derau: dihitung di `awd=`, driver lanjut, tidak dihitung sebagai kejadian AWD. Lompatan yang mungkin secara
fisik tetap lewat logika lama (repeat 2 ms). Hubung singkat nyata naik bertahap antar sampel -> tetap trip.
Harness: stub DMA NDTR; 7b diperbarui (spike tunggal tiap 0.2 ms tidak trip, arus tinggi beruntun tetap
trip); 7b2 baru = rekaman 10:52 (spike 3.4 A di burst saat start-up). Dengan filter lama 7b2 gagal
(OCP_PEAK, Vo 0), dengan filter baru lolos. Semua tes lolos, firmware 67,672 B. Belum diflash.
Yang perlu dicek di board: start tanpa fault, `awd=` naik (wajar, itu spike yang disaring), lalu uji cabut
beban dari sesi 2b. Bila `awd=` naik sangat cepat saat kerja normal, sumber derau PA1 perlu dilihat
(RC di pin ACS, routing ground), bukan dinaikkan ambangnya.

## SERAH TERIMA 2026-12-04, sesi 2b

Hasil board dari perbaikan sesi 2 (pemilik): cabut beban -> tidak fault lagi, tetapi Vo turun ke 3-4 V.
Pemilik minta transien dan respons tunak lebih halus. Perubahan (belum diflash, belum diuji di board):
1. **On-time minimum pulsa HO 1 us** (`tonMin`, `BREF <us> <%> <ton_ns>`, PAR `ton=`, slider "Ton min ns").
   Duty di bawahnya dikeluarkan sebagai burst (akumulator sisa duty antar-tick). `DMIN` dihapus.
   Hipotesis (belum diukur): pulsa < ~0.4 us tidak menyalakan MOSFET, D1 tidak konduksi, bootstrap tidak
   terisi, tetapi tiap pulsa mengambil muatan gerbang (~50 nC) dari 1.1 uF. Rekaman: HO mati tepat
   setelah duty 2-3 % (0.2-0.3 us) lalu duty 0 selama 5 ms. Denyut penyegar 3 % lama (0.3 us) justru
   ikut menguras. Model ini di harness (`Boot::tCond`) mereproduksi kejadian board tanpa paksaan.
2. **Denyut penyegar paling sedikit on-time minimum, default tiap 1000 us** (dulu 300 us): satu tick
   penyegar 1 us menyalurkan ~0.9 uC; tiap 300 us = ~3 mA, Vo merambat naik tanpa bleeder.
3. **Feed-forward duty DCM**: d_ff = min(Vo/Vin, sqrt(2 L f iref (Vo+Vd) / ((Vin-Vo)(Vin+Vd)))), iref
   difilter ~0.5 ms. Dulu Ii harus menempuh ~-Vo tiap perubahan beban ringan (duty turun pelan 10 ms).
Harness (skenario 7e baru, ESP 50 mA dicabut, sisa 550 ohm, tanpa paksaan): firmware sesi 2 -> HO mati,
Vo 2.8 V; sekarang Vo 4.99..5.04 V, riak tunak ~16 mVpp, 40 dan 100 kHz. Lolos juga dengan tCond
0.2..0.9 us dan L +-20 %. 7c (0.5 A dicabut) Vmaks 7.08 -> 5.76 V. Profil Pi tidak berubah.
Catatan: dengan L +20 % di semua skenario, 4 tes Pi gagal tipis (sama persis tanpa perubahan ini: batas
uji ketat) dan STEP 7 V menetap di 6.964 V dalam 400 ms (baru, kecil).
Duty 15 % di board dengan "0.2 A" hanya cocok dengan L 47 uH bila beban ~45 mA: offset ACS ~0.15 A.
**Cek di board:** `build=`, `ton=1000`, `bref=1000`, `isravg`/`miss` (ISR tambah satu sqrtf), lalu cabut
beban: Vo harus tetap ~5 V dan `hod=` tidak bertambah. Bila Vo masih jatuh: coba `BREF 1000 3 1500`
(slider Ton) live; bila tidak membantu, hipotesis pulsa sempit salah -> osiloskop VB-VS.

## SERAH TERIMA 2026-12-04, sesi 2

**Perbaikan OCP_PEAK saat beban dicabut (belum diflash, belum diuji di board).** Diagnosis dari
`fault_20261204_015052.csv`: setelah beban dicabut, Vo turun dengan laju tetap ~40 V/s (hanya arus
bleeder ~9 mA) walau duty naik ke 90 %, lalu di Vo ~3.2 V iL 2.8 A dalam satu tick -> OCP_PEAK.
Ambang 3.2 V cocok dengan VBS = Vin - Vf(D2) - Vo menyentuh UVLO VBS IR2113: begitu HO mati,
MOSFET tidak menyala, VS diam di Vo, bootstrap tidak bisa terisi sampai Vo turun. **Apa yang
menjatuhkan VBS di bawah UVLO masih belum diketahui** (perlu osiloskop VB-VS); yang diperbaiki
adalah akibatnya:
1. Batas atas integrator arus `Ii <= II_MAX_V + II_MAX_R * iL` (1.0 V + 0.2 ohm). Di kerja normal
   Ii < ~0.7 V; tanpa batas Ii naik sampai duty 90 % selama HO mati.
2. Deteksi "sisi atas tidak merespons" (Ii di batas, iL < 0.4 A, Vo < setpoint - 0.5 V selama 2 ms):
   ramp setpoint ditahan di Vo dan Ii = 0, jadi saat HO hidup lagi konverter mulai lunak dari Vo
   (8 V/s) seperti start biasa. Tanpa ini harness memberi overshoot 7-8 V. Dihitung di PAR `hod=`.
3. Stall kini juga dihitung saat Ii di batas (bukan hanya u di DMAX).
Harness: model bootstrap IR2113 (UVLO 8.2/8.6 V dari ingatan, belum datasheet) ditambahkan ke
`test_control.cpp`, skenario **7d** mereproduksi rekaman board (firmware lama: OCP_PEAK, iL 2.86 A)
dan lolos dengan firmware baru (iL maks 0.5 A, Vmaks 5.02 V, 40 dan 100 kHz). Skenario lain tidak
berubah (dibandingkan dengan II_MAX_V = 100). `hod=` 0 di semua skenario normal termasuk lonjakan Pi.
Simulator GUI ikut memakai batas integrator. GUI menyimpan `hod`, `bref`, `brefd` di `latest_fault.txt`.

**Yang diharapkan di board setelah flash:** cabut beban saat ON -> tidak fault; Vo masih bisa turun
ke ~3 V (HO masih mati, akar belum diperbaiki), lalu naik pelan kembali ke VSET; `hod=` bertambah 1.
Bila `hod=` naik tapi Vo tidak turun, deteksi palsu: laporkan. Cek `build=` dulu.
Rekaman UVLO_IN 01:54 (Vin < 10 V selama 10 ms saat RUN, beban ~0.3 A) belum dijelaskan; file itu
ditulis GUI lama (tanpa telemetri Vin), jadi Vin sebenarnya tidak terekam.

## SERAH TERIMA 2026-12-04 (sesi 1)

**Masalah terbuka utama: cabut beban saat ON -> OCP_PEAK.** Pemilik mencabut ESP32-C3 (beban
~0.2 A di 5 V) saat output RUN, selalu fault. Data: `gui/captures/latest_fault.txt` dan
`fault_*.csv` (6 rekaman identik). Urutan di kotak hitam: Vo bump ke 5.26 V, duty 0 selama ~5 ms,
lalu Vo TURUN 5.2 -> 3.2 V dalam ~50 ms sementara duty naik ke 90 % dan arus rata-rata ~0.1 A
(noise ACS), lalu di Vo ~3.23 V arus melonjak (puncak 3-7 A) -> OCP_PEAK. Di duty >= 0.3 konverter
normal menyalurkan ~0.5 W, jadi **sisi atas tidak menyalurkan energi selama ~50 ms**.
- **Sudah dikesampingkan:** Vin jatuh (pemilik: Vin stabil selalu), kapasitor bootstrap habis
  karena duty 0 (C7 1 uF + C8 100 nF = 1.1 uF; drop ~1 V per 5 ms), gain PI (default dipakai),
  zero ACS (di-ukur ulang tiap ON), CPU kurang (`miss=0`, `isravg` ~5 us).
- **Belum dikesampingkan:** masalah jalur gerbang/driver IR2113 (HO tidak menyala), pembacaan
  Vo/arus yang salah, dinamika DCM yang belum dipahami. Ide uji: `BREF 0 0` (matikan denyut
  penyegar) vs `BREF 100 5` lalu bandingkan; ukur VB-VS dan gerbang Q2 dengan osiloskop saat
  Vo turun; tambahkan Vin dan flag HO ke kotak hitam. Jangan menyimpulkan dari rekaman saja:
  perekam 10 kHz (BB_DIV 2) tidak menangkap denyut penyegar tiap N tick bila N genap.

**Status firmware (build di `buck_ctrl.ino`, 20 kHz, gain default 1.0 / 0.8 800 / 1.0):**
zero ACS tiap ON; filter spike AWD (aktif hanya bila ILIM+1.5 < 4 A); `miss=`/`isravg=`/`awd=`;
`iref` boleh negatif sampai -3 A (beban nol tidak lari ke Vin); denyut penyegar bootstrap
(`BREF`, default 300 us 3 %); `build=` di `ID`. Prioritas tick TIM4 harus tetap 2 (1 membuat
Vo berosilasi). Gain tinggi (VLOOP 2.0, ILOOP 0.7 1000) berosilasi di board walau lolos harness.
Pemilik mengaku sudah flash build terbaru tetapi **belum diverifikasi lewat `build=`**.

**GUI:** slider Gain live + Refresh (tab Monitor), tampilan arus pakai INA219, rekaman fault
otomatis ke `gui/captures/`, peringatan ISR memakai `miss`/`isravg`. Tutup GUI lama sebelum
membuka yang baru (Python memuat konstanta sekali).

**Hal lain yang belum terbukti di hardware:** L1 mungkin jenuh di ~3 A (pod USB 2-3 A memicu
OCP_PEAK, ILIM disarankan 2.5 A); kenaikan Vo saat 0.5 A dicabut di harness 7.15 V (preset Pi
OVP 6.5 V bisa trip); ESP bridge belum diflash ulang untuk perintah `BREF`; Vo terbaca ~0.5 V saat
OFF belum dibandingkan multimeter.

**Jebakan proses:** (1) tes harness tidak punya noise sensor/jitter, gain hasil sweep harness
sudah pernah membuat osilasi di board; (2) menulis `
` di string C++ lewat heredoc Python
di sesi ini berubah jadi baris baru sungguhan: pakai alat Edit untuk string yang memuat `
`;
(3) `python tests/run_tests.py` butuh `export PATH=/c/msys64/ucrt64/bin:$PATH` di bash.

## Tujuan tugas (dari dosen, disampaikan pemilik)

Meniru modul buck XL4015: **L dan C sengaja disamakan** dengan XL4015 (L1 47 uH,
C1 220 uF), tetapi IC kontrolnya diganti **mikrokontroler** (STM32F411) yang
menjalankan kontrol closed-loop sendiri, lengkap dengan GUI monitor dan kontrol.

Target tambahan dari pemilik (2026-12-03): **bisa 5 A dan bisa menyalakan Raspberry Pi**.

Konsekuensi untuk agent berikutnya:
- **Jangan menyarankan mengganti L/C.** Itu bagian dari spesifikasi tugas. Optimasi
  boleh lewat frekuensi switching (`FREQ`), gain PI, dan proteksi, bukan nilai L/C.
- Tolok ukur yang wajar adalah perilaku modul XL4015 (kisaran Vin/Vout, current limit
  CC, kestabilan, ripple), bukan efisiensi maksimum.
- Perbandingan XL4015 asli lawan board ini mungkin diminta untuk laporan. Spesifikasi
  XL4015 di bawah ini dari ingatan dan **belum diverifikasi ke datasheet**:
  switching tetap sekitar 180 kHz, Vin sekitar 8 sampai 36 V, arus keluaran maksimum
  sekitar 5 A. Verifikasi sebelum dipakai di laporan.

## Struktur

```
PBL-Hardware\Code\v.1 aman\   (dipindah 2026-12-07 dari Electronics Design\REVISI_1\Program\)
  README.md                    ringkasan proyek untuk portofolio (arsitektur, hasil, cara pakai)
  PROGRESS.md                  (file ini)
  Buck Monitor.lnk             shortcut ke gui\buck_monitor.py (juga di Desktop), sudah diarahkan ke folder baru
  firmware\buck_ctrl\          STM32 (STM32duino): kontrol, proteksi, perekam, protokol
  firmware\esp_bridge\         ESP32-C3: jembatan UART <-> HTTP/SSE + dashboard web
  firmware\archive\            buck_ctrl_v1.3.ino (pembanding untuk docs/make_figures.py)
  gui\buck_monitor.py          titik masuk GUI 2.0 (--sim / --usb / --wifi)
  gui\buckgui\                 paket GUI: app, tabs, widgets, transport, sim, analysis, report
  gui\assets\, gui\tools\      logo buck.ico/png, make_icon.py, install_shortcut.py
  gui\legacy\                  GUI 1.x (buck_monitor_v1.py) dan buck_monitor.html lama, arsip
  tests\                       uji host C++ (firmware-in-the-loop, link, perekam) + Python
  docs\                        KONTROL.md, HARDWARE_5A.md, PROTOCOL.md, img\, make_figures.py
```

Skematik/PCB KiCad disalin (2026-12-07) dari `Electronics Design\REVISI_1\` ke `hardware\kicad\`
dan diganti nama `buck_converter.kicad_*` (referensi sheetfile dan `(project ...)` di dalam file ikut
diganti). Desain lama: `hardware\archive\` (early_single_board, stacked_top_board, stacked_bottom_board).
Folder `Electronics Design\` asli tidak diubah. Belum dibuka di KiCad setelah rename.
Folder lama `REVISI_1\Program\` (dan `REVISI_1\buck_ctrl\`) sudah kosong tapi mungkin masih ada (terkunci
oleh shell saat dipindah). Hapus manual.

## Hardware (dikonfirmasi pemilik)

- MCU: STM32F411CEU6 (Black Pill), core STM32duino, port USB CDC (VID 0x0483).
- MOSFET Q2: **STP65NF06**. Sensor arus: **ACS712-20A**. INA219: shunt diganti **R010 (0.01 ohm)**.
- Lainnya sesuai skematik: L1 47 uH, C1 220 uF (output), C9 470 uF, D1 MBR2045CT,
  IR2113S (U4), F1 fuse 6 A, L7805 (U6), ESP32-C3 SuperMini di UART.
- Topologi: buck asinkron (satu NMOS high-side + dioda catch D1).

## Temuan dari netlist PCB (diparse dengan regex, kasar, verifikasi di KiCad)

- ACS712: R8 10k (ACS_OUT ke tap), R9 10k + R15 10k seri ke GND, jadi pembagi
  = 20k/30k = **0.667**. Cocok dengan `ACS_DIV_A` di firmware.
- ACS712 pin IP ada antara L1 dan VOUT (mengukur arus induktor/output).
- IR2113: VCC (pin 3) langsung ke **F_VIN** (tegangan input, tanpa regulator),
  VDD logika (pin 11) ke 3V3, bootstrap D2 (FR107) dari F_VIN ke VB. LO tidak dipakai.
  Gate: HO ke R1 22 ohm ke GATE, R2 10k GATE ke NodeSW.
- Shunt INA219 ada di jalur output (VIN+ ke VOUT, VIN- ke VOUT_M, lalu J4).
- L7805 disuplai dari F_VIN.
- Belum ketemu: nilai kapasitor bootstrap (VB ke VS), RC filter di PA0/PA1/PA4.

## Sesi 2026-12-04 (bring-up pertama: OCP_PEAK saat ON, sudah diatasi)

**Terbukti di hardware (pemilik):** setelah dua perbaikan di bawah, ON tanpa beban berjalan
tanpa fault. Perbaikan pertama saja belum cukup (fault pindah ke gejala kedua), jadi
yang terbukti hanya kombinasinya. Nilai `isr=` setelah 20 kHz belum dilaporkan.

### Kesalahan yang terjadi, dan aturan agar tidak terulang

1. **Zero ACS712 hanya diukur sekali saat boot.** Boot (hanya USB): 1783.6 count; setelah
   Vin 12 V masuk: 1975.8 (selisih 192 count, sekitar 2.7 A). ACS712 ratiometrik, Vcc-nya
   bergeser (sekitar 4.3 V lalu 4.77 V), jadi zero ikut bergeser.
   - Gejala: `FAULT OCP_PEAK` di tick pertama RUN dengan `duty=0.0` dan `iavg` ~1.1 A
     tanpa beban. **Duty 0 tapi arus terbaca besar berarti sensor, bukan beban.**
   - Perbaikan: `outputOn()` memanggil `zeroAcs()` di tiap `ON` (driver masih mati), dan
     menolak dengan `ERR SENSOR` bila Vcc sensor di luar 4.2..5.8 V.
   - Aturan: kalibrasi `ZERO` manual juga harus dilakukan dengan Vin hidup, tanpa ON.
2. **ISR kontrol 28 us pada loop 40 kHz (periode 25 us), 112 %.** Firmware 1.4 dirilis
   dengan 40 kHz padahal durasi ISR belum pernah diukur di chip. Harness PC tidak bisa
   mengukur beban CPU.
   - Gejala: OCP_PEAK dengan `duty=45.7 %`, Vo 3.28 V, puncak jauh di atas rata-rata;
     diagnosis GUI menampilkan "ISR kontrol 28.0 us dari periode 25 us (112 %)".
   - Perbaikan: `CTRL_HZ` 40000 -> **20000**, `NS` 3 -> 6, `BB_DIV` 4 -> 2 (kotak hitam
     tetap 10 kHz). `outputOn()` kini butuh stub `zeroAcs()` di `test_control.cpp`.
   - `gui/buckgui/protocol.py` punya `CTRL_HZ` sendiri (dipakai peringatan `isr=`, skala
     waktu Scope, dan simulator). **Ubah bersamaan dengan `CTRL_HZ` firmware**, kalau tidak
     GUI tetap membandingkan `isr=` dengan periode lama (kejadian: GUI melaporkan "113 %"
     dari 25 us padahal firmware sudah 20 kHz; sebenarnya 28.3 us dari 50 us = 57 %).
   - Aturan: **setelah flash apa pun yang mengubah ISR, baca `isr=` dari GET sebelum ON.**
     Batas aman 60 % periode (GUI memperingatkan). Penyebab 28 us (ribuan siklus untuk
     satu ISR) belum diprofil; kemungkinan FPU/flag compiler atau preempsi ISR lain.
3. **"Semua lolos tes" bukan "siap hardware".** Harness FIL tidak memodelkan drift Vcc
   sensor, waktu CPU, atau urutan power-up USB lalu 12 V. Setiap rilis firmware baru wajib
   urutan bring-up di bawah, dan jangan menyebut fitur "bekerja" sebelum dicoba di board.
4. Cara membaca log trip: `EVT,TRIP` memuat `zero`, `peak`, `avg`, `vo`, `duty`. Bandingkan
   `zero` dengan nilai `ZERO` terbaru, dan cek apakah arus ada saat `duty=0`.

### Masih terbuka dari sesi ini

- Tes Python (`test_raspberry_pi_load_steps`, simulator GUI) juga gagal di 0.4->5.0 A
  (Vmin 4.16 V, batas 4.2 V) karena alasan yang sama; 24 tes Python lain lolos.
- **Gain default tetap 1.0 / 0.8 800 (terbukti di hardware).** Sempat diganti ke `VLOOP 2.0`,
  `ILOOP 0.7 1000` hasil sweep harness PC (lolos semua tes, nominal lebih baik), tetapi di
  board nyata Vo berosilasi (sigma 58 mV dalam 3 s) dan diagnosis GUI memperingatkan. Gain
  hasil harness **dikembalikan**. Pelajaran: harness tidak punya noise sensor/jitter, jadi
  gain yang lebih tinggi dari yang sudah terbukti hanya boleh jadi saran untuk dicoba live
  lewat `VLOOP`/`ILOOP` (tanpa flash), jangan jadi default sebelum dicoba di board.
  Konsekuensi: Vmin lonjakan 0.4->2.5 A di harness 4.57 V (< 4.63 V ambang Pi), 0.4->5 A
  3.96 V, 5->0.4 A Vmax 6.69 V tanpa fault dengan OVP 6.5 V; batas tes 4.55 / 3.9 / 6.7 V.
- **`isr=` bukan ukuran beban CPU yang jujur.** Nilainya waktu terburuk dan memuat USB yang
  menyela (naik 28 -> 31 -> 42 us saat GUI makin banyak mengirim). Firmware sekarang juga
  melapor `isravg=` (rata-rata ISR, us) dan `miss=` (jumlah tick terlewat sejak boot, selang
  antar-tick > 1.5 periode). **`miss=` itulah indikator bahaya**: 0 berarti loop kontrol
  mengejar. GUI memperingatkan hanya bila `miss` > 0 atau `isravg` > 60 % periode.
- **Tampilan arus keluar memakai INA219** (shunt 10 mohm, resolusi 1 mA), bukan ACS712-20A
  (noise dan offset ~0.1 A, bergetar terus saat OFF). Tile Monitor dan diagram rangkaian
  memakai INA bila `ina=1` di PAR; ACS tetap tampil kecil dan tetap dipakai loop kontrol serta
  proteksi (cepat). Peringatan "ACS di IDLE" baru muncul di atas 0.5 A (dulu 0.2 A).
  Catatan dari pemilik: Vo terbaca ~0.5 V saat OFF; belum dibandingkan dengan multimeter
  (kalau multimeter ~0 V, kalibrasi `CAL VOZ`).
- **Filter spike AWD (belum diflash, belum diuji di board).** OCP_PEAK muncul lagi dengan
  puncak 2.72 A, rata-rata jendela 0.59 A, duty 3.5 %, Vo 2.98 V (mid-ramp, gain default):
  satu sampel ACS kena spike, bukan arus nyata. Setelah cabut-colok STM tidak terulang
  (reset juga mengukur ulang zero dan menghapus fault). Firmware sekarang: AWD pertama
  diabaikan dan dihitung (`awd=` di PAR), driver dinyalakan lagi; AWD kedua dalam 2 ms
  = overcurrent nyata -> fault seperti dulu. Filter hanya aktif bila ILIM + 1.5 A < 4 A
  (di ILIM tinggi spike derau ~2 A tidak mencapai ambang). Harga: respons terhadap
  hubung singkat nyata tertunda sekitar 1 sampel ADC (~8 us), arus puncak naik ~2 A lebih
  tinggi dari tanpa filter; tes hubung singkat tetap lolos (iL < 3.2 A di ILIM 1 A).
  Jika `awd=` di board naik cepat saat idle, derau di PA1 perlu ditangani di hardware
  (kapasitor RC di PA1 atau jalur ACS_OUT).
- **Rekaman fault tersimpan otomatis** di `gui/captures/`: `fault_<waktu>.csv` dan
  `latest_fault.txt` (PAR, TRIP, ringkasan kotak hitam). Agent berikutnya: baca
  `gui/captures/latest_fault.txt` dulu sebelum meminta pemilik menyalin log.
  Temuan beban nyata (2026-12-04, pod USB): OCP_PEAK dengan ILIM 5.5 A, rata-rata 3 A, puncak
  7.3 A; dugaan L1 jenuh (toroid kecil, Isat belum diverifikasi), ILIM disarankan 2.5 A
  sampai L1 terverifikasi. ESP32-C3 dicabut saat ON -> fault (jenis belum dikirim).
- **Beban dicabut -> bootstrap habis -> OCP_PEAK (diagnosis dari `gui/captures/`, belum diflash).**
  Dua rekaman fault identik (ESP32-C3 dicabut saat ON, ILIM 2 A): Vo bump 5.36 V, duty 0 selama
  puluhan ms, lalu Vo TURUN 5 -> 3.2 V sementara duty naik ke 90 % dan arus ~0 (HO mati), lalu
  di Vo 3.23 V arus muncul mendadak (duty 90 % + integrator jenuh) dan OCP_PEAK. Hipotesis
  (belum terbukti, UVLO IR2113 dari ingatan ~8.2-8.6 V): bootstrap hanya terisi saat D1 konduksi;
  saat duty 0 lama kapasitor habis, VBS maks = Vin - 0.7 - Vo < UVLO sisi atas, HO tidak bisa hidup
  dan tidak ada denyut yang mengisi ulang, sampai Vo turun ke ~3.2 V (VBS ~ 8.4 V). Perbaikan di
  firmware: denyut penyegar 3 % tiap 1 ms bila duty 0 (`BOOT_REFRESH_*`). Konfirmasi: cari
  `acszero`, Vin, dan ulangi cabut beban; bila Vo tidak lagi jatuh, hipotesis benar.
- **Beban nol tidak teregulasi (ditemukan harness).** `iref` dijepit minimum 0: di beban nol
  ia = 0, galat arus 0, integrator berhenti dan Vo lari ke Vin (12.3 V). Di board lolos hanya
  karena offset ACS positif ~0.1 A. Sekarang `iref` boleh negatif sampai -3 A (`IREF_NEG_MAX`)
  supaya Ii turun dan duty ke 0. Harness: beban 0.5 A dicabut -> Vo maks 7.15 V (bukan
  12.3 V); preset Pi (OVP 6.5 V) tetap bisa trip OVP_OUT bila beban >0.5 A dicabut total
  tanpa beban sisa. Semua tes lain tidak berubah.
- **Pastikan build di board = build terbaru.** Dua percobaan cabut-beban setelah "perbaikan
  bootstrap" ternyata masih firmware lama: rekaman menunjukkan duty tepat 0.0000 selama 6 ms
  tanpa denyut penyegar 3 %. Sekarang `ID`/`INF` memuat `build=<tanggal waktu kompilasi>` dan
  status bar GUI menampilkannya. Sebelum menyimpulkan apa pun dari hasil uji di board,
  cocokkan build itu dengan waktu kompilasi terakhir. Hipotesis bootstrap belum teruji sama
  sekali: yang dicoba dua kali itu build lama.
- **Rekaman kotak hitam TIDAK bisa membuktikan ada/tidaknya denyut penyegar**: perekam mencatat
  tiap 2 tick (BB_DIV 2) sedangkan denyut tiap N tick; bila N genap, denyut selalu jatuh di
  tick yang tidak terekam. Jangan menyimpulkan "firmware lama" dari ketiadaannya (kekeliruan
  sesi 2026-12-04). Cek `build=` di status bar GUI / balasan `ID`.
- **Denyut penyegar bisa disetel live**: `BREF <us> <persen>` (default 300 us, 3 %, 0 % = mati,
  `bref=`/`brefd=` di PAR), slider "Refresh us" dan "Refresh %" di panel Gain live. Bila
  kapasitor bootstrap habis lebih cepat dari interval, denyut terlambat (HO sudah mati dan
  tidak bisa menyalakan MOSFET untuk mengisi ulang). Coba 100-200 us dan 3-5 % saat cabut beban.
  Bootstrap hanya terisi saat D1 konduksi (VS ~ 0), jadi rangkaian ini butuh switching terus.
- **Data hardware bootstrap (dari pemilik, 2026-12-04):** C7 1 uF (VB-VS) paralel C8 100 nF = 1.1 uF;
  D2 FR107 dari F_VIN ke VB; C4 10 uF + C5 100 nF decoupling VCC driver; C14 decoupling 3V3.
  Dengan 1.1 uF, drop VBS akibat arus diam IR2113 (maks ~230 uA, dari ingatan) hanya ~1 V per
  5 ms: **hipotesis "bootstrap habis dalam 5 ms" lemah**. Yang tetap kokoh dari data: pada duty >=
  0.3 konverter seharusnya menyalurkan ~0.5 W tetapi Vo tetap turun, jadi sisi atas tidak
  menyalurkan energi (sebab belum diketahui). Kandidat yang belum dikesampingkan: Vin ikut
  jatuh (kotak hitam tidak merekam Vin; `latest_fault.txt` sekarang memuat 15 baris telemetri
  terakhir termasuk Vin), atau masalah jalur gerbang/driver.
- **Slider "Gain live"** (tab Monitor, panel kanan, `GainLab` di `gui/buckgui/tabs.py`): Kp
  tegangan, Kp arus, Ki arus, CFF. Digeser langsung mengirim `VLOOP`/`ILOOP`/`CFF` (tunda
  120 ms, semua slider yang berubah ikut terkirim), nilai mengikuti board lewat GET, tombol
  Default. Warna amber di atas Kp tegangan 2.0, Kp arus 0.9, Ki 1500 (batas harness; gain
  yang berosilasi di board: 2.0 / 0.7 / 1000, jadi batas aslinya kemungkinan lebih rendah).
  Untuk menyetel gain di board nyata tanpa identifikasi sistem: geser satu slider, lihat Vo
  dan "Pemeriksaan otomatis". Gain tidak disimpan di flash (hilang saat reset).
- **Prioritas tick kontrol: JANGAN diturunkan ke 1.** Dugaan awal: `isr=` 28 us hanya waktu
  USB/UART (prioritas 1) yang menyela ctrlISR (tick di prioritas 2). Tick dipindah ke 1 supaya
  tidak disela, hasilnya di board **Vo berosilasi** (sigma 58 mV) walau gain dikembalikan ke
  default: USB lalu menunda awal tick secara acak, fase jendela ADC terhadap riak PWM 100 kHz
  bergeser, riak masuk ke pembacaan. Dikembalikan ke 2 (terbukti tenang). Jadi `isr=` di
  firmware ini batas atas yang memuat waktu USB; 20 kHz tetap dipakai. Mengukur beban CPU
  murni butuh cara lain (mis. hitung siklus ISR hanya saat USB diam, atau pin GPIO + osiloskop).
- README, `docs/KONTROL.md` (tabel lama), dan bagian "sesi 2026-12-03 lanjutan" masih
  memuat angka harness 40 kHz. Yang berlaku untuk firmware sekarang ada di catatan
  "Tuning 20 kHz" di KONTROL.md.
- `vo=10.198 V` pada log trip pertama (duty 0) tidak pernah dijelaskan. Jika terulang,
  bandingkan Vo GUI dengan multimeter sebelum ON dan cek `CAL_VOZ`.
- Bash di sesi ini tidak punya g++ di PATH: `export PATH=/c/msys64/ucrt64/bin:$PATH`
  sebelum `python tests/run_tests.py --host`.

## Sesi 2026-12-03 lanjutan (firmware 1.4: target Raspberry Pi 5 A, GUI)

Semua lolos `python tests/run_tests.py` saat ditulis (40 kHz; lihat sesi 2026-12-04 untuk
perubahan ke 20 kHz).

Kenapa: profil beban Raspberry Pi (lonjakan 0.4 -> 2.5 A) di harness menjatuhkan Vo
firmware 1.3 ke 3.2 V (Pi undervoltage ~4.63 V). Akar masalah: waktu reaksi loop 4 kHz
yang hampir murni integral. Dengan C1 220 uF terkunci, dV ~ dI x t_reaksi / C.

Firmware 1.4 (65.7 KB flash), detail di `docs/KONTROL.md`:
- **Kaskade average-current-mode 40 kHz** (TIM4), jendela ADC 3 scan (NS 3):
  `iref = (iL - Kcf C dVo/dt) + Kpv ev` dijepit 0..ILIM, `u = Vo + Kpi (iref - iL) + Ii`.
  CC otomatis dari jepit iref; hubung singkat sekarang **ditahan di ILIM** (dulu trip).
  CC_BAND, SELM, USLEW, bumpless, dan integrator tegangan dihapus.
- Perintah: `VLOOP <kp>` (A/V, default 2.0 sejak 20 kHz), `ILOOP <kp> <ki>` (default 0.7 1000), baru
  `CFF <k>` (bobot C dVo/dt, default 1). SELM/USLEW dihapus (juga dari whitelist ESP).
- PAR baru: `cff=`, `isr=` (durasi ISR terlama, us, diukur DWT; periode 25 us).
- Default FREQ **100 kHz** (CCM di atas 0.35 A). Kotak hitam div 4 = 10 kHz (~100 ms).
- Flag mode CV/CC punya histeresis 0.5 ms (hanya tampilan).
- Hasil harness, profil Pi 100 kHz: 0.4->2.5 A Vmin 4.76 V, 2.5->0.4 A Vmax 5.68 V,
  0.4<->5 A Vmin 4.30 / Vmax 6.31 V, pulih <= 3.4 ms. Sudut toleransi C/ESR/L +-20 %:
  terburuk 4.00 / 7.04 V tanpa fault.
- Harness FIL: fase sampel ADC sekarang deterministik (ADC dan TIM1 satu kristal),
  Vo membawa riak ESR, injeksi spike untuk uji jalur AWD, mode `pi` (sweep gain) dan
  `trace` (gambar). v1.3 diarsipkan dan dibandingkan di `docs/img/kontrol_v13_vs_v14_pi.png`.

Hardware untuk 5 A (`docs/HARDWARE_5A.md`, dari parse PCB + hitungan):
- **C9 470 uF radial 8 mm berisiko**: riak RMS input 2.5 A di 5 A. C9 bukan L1/C1,
  boleh ditambah kapasitor input paralel.
- L1 toroid footprint 16 mm: ukur saturasi. D1 butuh heatsink (~1.3 W), Q2 ~0.6 W.
- Net VOUT punya trace 0.6 mm dan pour 28 mm2: cek di KiCad apakah dilewati arus beban.

GUI:
- Header: pilihan mode jadi dropdown; status koneksi pakai ikon steker (bukan dot);
  label koneksi bahasa Inggris (Connect/Disconnect/Connected/...); subjudul brand dihapus.
- Mode USB hanya menampilkan port STM32 (VID 0x0483) dan baru "Connected" setelah
  board menjawab `INF,BuckCtl` (atau DAT valid) dalam 3 s; sebelum itu perintah ditahan.
- Tab Kontrol: gain kaskade + CFF, **Preset Raspberry Pi** (VSET 5.2, ILIM 5.5,
  OVP 6.5, FREQ 100 kHz). Monitor: tombol rentang 30 s/60 s/5 mnt pindah ke atas
  grafik, beban sim berbasis arus 0.5/2.5/5 A. Scope: jendela 26 ms/102 ms/512 ms/2 s.
  Diagnosis memperingatkan bila `isr=` > 60 % periode.
- Launcher: logo (`gui/assets/buck.ico`), ikon jendela dan taskbar, shortcut Desktop +
  Start Menu + folder Program via `gui/tools/install_shortcut.py`.

## Sesi 2026-12-03 (kontrol 1.3, jembatan ESP, GUI 2.0, uji, dokumen)

**Belum ada yang diflash.** Semua di bawah diverifikasi lewat compile, simulasi, dan uji
otomatis (`python tests/run_tests.py`, semua lolos).

Firmware STM 1.3 (65.9 KB flash, 17.7 KB RAM):
- Framing `<payload>*HH` di port ESP (USART2), USB tetap teks polos. Baris tanpa
  checksum dibuang (`uerr=`), termasuk log boot ROM ESP32-C3.
- Perekam 4 kHz 1024 sampel: `CAP ARM/TRIG/DUMP/OFF`, `STEP <V>`, kotak hitam fault
  aktif sejak boot. Event `EVT,CAP,DONE`.
- Hukum kontrol diubah setelah uji firmware-in-the-loop menemukan bug 1.2 (detail dan
  gambar: `docs/KONTROL.md`): gerbang masuk CC (`CC_BAND` 0.1 A), jendela anti-windup
  u +- `SELM` (perintah baru, default 0.10 V), pembatas laju naik u `USLEW` (perintah
  baru, default 0.4 V/ms), transfer bumpless saat STEP dari CC, Kpi default 0.05 -> 0.10.
- Event fault sekarang dipicu tepi (tidak berulang tiap tick).

ESP32-C3 (`firmware/esp_bridge`, 1.04 MB, 79 %):
- "ID" dari pemilik ditafsirkan sebagai **kredensial WiFi**. `config.h` sengaja kosong,
  jadi ESP membuat **AP terbuka** `BUCK-xxxx`. Isi `WIFI_AP_PASS` sebelum demo di luar
  meja kerja.
- Whitelist perintah, antrean 8, satu perintah dalam perjalanan, timeout 800 ms,
  SSE `/events`, `/cmd?c=`, dashboard web, konsol USB `!stat !mon !wifi`.
- Catatan PCB: header J3 berbagi net UART dengan ESP. Jangan colok adaptor USB-serial
  ke J3 bersamaan dengan ESP terpasang.

GUI 2.0 (`gui/buckgui`): ditulis ulang sebagai paket. Mode USB/WiFi/Simulasi, tab
Monitor/Kontrol/Scope/Kalibrasi/Log, banner fault, heartbeat WDT, profil JSON, rekam
CSV, ekspor PNG. Simulator plant (CCM + DCM) memakai logika kontrol yang sama dengan
firmware. Layout dicek lewat screenshot di dua tema (`docs/img/gui_*.png`).

Uji (`tests/`): firmware-in-the-loop (fungsi ISR asli diekstrak dari .ino, 9 skenario
di 40 dan 100 kHz), link STM<->ESP dengan kabel virtual, perekam, dan uji Python
termasuk konsistensi lintas firmware (batas clamp, whitelist ESP, nama fault, default gain).

## Sesi 2026-12-02 (firmware 1.3 + GUI)

Belum ada yang diuji di hardware. Firmware 1.3 menggantikan 1.2 (1.2 tidak pernah diflash).

Firmware 1.3 (`buck_ctrl.ino`), compile bersih (62 KB, 11%):
- **`EVT,TRIP`** dikirim setelah `EVT,FAULT,2,OCP_PEAK`. Isinya
  `peak=,avg=,lim=,zero=` (count ADC), `ipk=,iavg=,itrip=` (ampere), `vo=,duty=,st=`.
  `peak`/`avg` = maksimum/rata-rata 16 sampel kanal ACS di buffer DMA saat trip
  (jendela sekitar 130 us). `ADC1->DR` sengaja tidak dibaca di ISR (risiko overrun DMA).
  Cara baca: `ipk` tinggi tapi `iavg` dekat nol = satu spike (noise). `iavg` juga
  tinggi = arus nyata. Juga merekam trip yang terjadi saat IDLE (`st=IDLE`), karena
  AWD aktif terus.
- **`CAL VOZ [V]`**: offset PA0 dalam count, `vo = (raw - voOff) * kVo`. Tanpa argumen
  memakai INA219. Ditolak bila acuan > 2 V (`ERR NEED_V<2`) atau ADC mentok 0
  (`ERR ADC_CLIP`, kalau begitu lakukan di VSET kecil, misalnya 0.5 V, saat RUN).
  Urutan: `CAL VOZ` dulu, baru `CAL VO` (gain) di atas 1 V. `PAR` sekarang memuat `vooff=`.
  Catatan: data lama cocok dengan offset konstan, bukan error gain. ADC terbaca
  sekitar 35 mV lebih rendah di 0 V (0.005 vs multimeter 0.041) maupun di 5 V
  (5.003 vs INA219 5.036). Masing-masing cuma satu titik data, dan beda titik ukur
  GND bisa ikut menyumbang.

GUI:
- Tab Kontrol: field **FREQ (kHz)** 10 sampai 100, dikirim dalam Hz, lalu otomatis `GET`.
- Tab Kalibrasi: field `CAL VOZ` dan nilai aktif "Offset Vo (ADC)".
- `EVT,TRIP` diparse dan diringkas di Pemeriksaan otomatis (tab Monitor) selama fault OCP_PEAK.
- Teks Gain PI diperbaiki ke 4 kHz. Latar label status Koneksi kini ikut warna kartu
  (sebelumnya berubah jadi `bg` setelah tema diganti).
- Layout dicek lewat screenshot dengan data tiruan, tema gelap dan terang.
- Diketahui (sudah ada sebelumnya): di tinggi jendela minimum, kartu "Balasan terakhir"
  di tab Kontrol terpotong di bawah. Kotak Pemeriksaan otomatis hanya 2 baris.

## Sesi 2026-12-01

### GUI (`gui\buck_monitor.py`)
- Header: wordmark **POWER ELECTRONICS**, kartu Koneksi (ikon USB, status, port,
  Muat ulang, Sambungkan), kartu Mode demo terpisah, tombol tema ikon matahari/bulan
  (digambar di Canvas, bisa difokus keyboard).
- Strip "Converter" di bawah header dengan satu chip "Buck converter". Dibuat supaya
  tampilan bisa dipakai converter lain (belum ada mekanisme pilih converter).
- Deteksi port otomatis: port STM (VID 0x0483 / "STMicro") ditaruh paling atas dan
  terpilih otomatis, scan ulang tiap 2 s di thread terpisah.
- Buka port di thread (tidak membekukan UI), `write_timeout=0.5`.
- Tab Kontrol: kartu **Gain PI** (Kp/Ki tegangan -> `VLOOP`, arus -> `ILOOP`), validasi
  rentang lokal, terisi otomatis dari balasan `PAR`.
- Redraw grafik/gauge digabung per 150 ms, `_poll` dibatasi 200 baris/tick
  (akar "Not Responding" sebelumnya).
- Rentang ILIM 0.1 sampai 6 A, skala gauge arus 0 sampai 6 A.
- Rapikan: import/variabel mati dibuang, `pyflakes` bersih.
- Bug lama diperbaiki: `insert` ke Entry state=disabled diabaikan Tk, jadi nilai PAR
  tidak pernah muncul sebelum connect. Sekarang state ditoggle sementara.

### Firmware (`firmware\buck_ctrl\buck_ctrl.ino`, versi 1.2)
- Bug sampling: blok ADC 64 sampel x 3 kanal x 96 siklus @25 MHz = 737 us, lebih lama
  dari periode ISR 500 us (buffer DMA ditimpa saat dibaca). Patch: `NS` 64 -> 16,
  `SMPR2` kode 3 (56 siklus), `CTRL_HZ` 2000 -> 4000.
- Semua timeout proteksi berbasis tick kini diturunkan dari ms (UVLO 10 ms, Vin OVP 2 ms,
  OVP 1 ms, OCP rata-rata 20 ms, stall 500 ms, precharge 30 ms, bootstrap 10 s) supaya
  tidak ikut berubah saat `CTRL_HZ` berubah.
- INA219 untuk shunt R010: `INA_RSHUNT=0.010`, `INA_CUR_LSB=0.001` (cal = 4096, maks ~32 A).
- `ILIM_MAX` 3 -> **6 A**, `ITRIP_ABS` 5 -> **7.5 A** (= ILIM_MAX + AWD_MARGIN 1.5).
- Compile bersih untuk `STMicroelectronics:stm32:GenF4:pnum=BLACKPILL_F411CE,usb=CDCgen,xserial=generic`
  (61 KB flash, 11%).

## Status verifikasi

Terbukti di hardware (board melapor firmware **1.1**):
- GUI terhubung ke COM STM, telemetri DAT/PAR terbaca.
- Dengan Vin 12.3 V dan beban 2x1k paralel (500 ohm): status RUN, mode CV, output
  5.003 V (INA219 5.036 V), duty 5.3%, tanpa fault.

**Belum** diuji di hardware:
- Firmware **1.4** (semua isi 1.2/1.3: INA219 R010, ILIM_MAX 6 A, ITRIP 7.5 A, `EVT,TRIP`,
  `CAL VOZ`, framing ESP, perekam/STEP, ditambah kontrol kaskade 40 kHz) belum diflash.
- Beban CPU ISR 40 kHz di STM32F411: belum diukur. Lihat `isr=` di PAR setelah flash.
- Jembatan ESP32-C3 belum pernah diflash. Link UART STM<->ESP baru teruji di simulasi.
- Arus tinggi (di atas 1 A) apa pun. Kalibrasi `CAL IA` dengan beban nyata.
- Gain kaskade. Default 1.4: Kpv 1.0 A/V, Kpi 0.8 V/A, Kii 800, CFF 1.0. Semua angka
  hasil model (CCM + DCM, harness FIL), bukan hasil ukur.
- Arus 5 A kontinu (lihat `docs/HARDWARE_5A.md`) dan Raspberry Pi nyata.

## Masalah terbuka

1. **OCP_PEAK saat tanpa beban.** Output naik ke 5 V lalu fault OCP_PEAK tepat di puncak.
   Dengan beban 500 ohm tidak terjadi. Penyebab belum terbukti. Dugaan: mode arus
   terputus tanpa beban (duty yang dibutuhkan sekitar 1.2% di bawah `DMIN` 2%), atau
   spike noise di PA1 (trip hanya dengan satu sampel ADC, tanpa filter, buck_ctrl.ino
   `ADC_IRQHandler`). Firmware 1.3 sudah mengirim `EVT,TRIP` (lihat sesi 2026-12-02).
   Flash, ulangi kondisi tanpa beban, lalu baca `ipk` lawan `iavg`.
   Hitungan kasar (belum diukur): pulsa DMIN 2% di 40 kHz (0.5 us) dengan Vin 12 V,
   Vo 5 V, dan L 47 uH hanya menaikkan arus sekitar 0.07 A per pulsa. Jauh di bawah
   batas trip sekitar 2.5 A (ILIM 1 A + 1.5), jadi dugaan noise lebih masuk akal.

   Opsi yang tersisa karena L/C terkunci (hitungan Vin 12 V, Vout 5 V, L 47 uH,
   perkiraan nominal, belum diukur):

   | Frekuensi PWM | Ripple arus L (p-p) | Beban minimum agar arus kontinu |
   |---|---|---|
   | 40 kHz (default sekarang, `pwmFreq`) | 1.55 A | 0.78 A |
   | 100 kHz (batas atas `FREQ`) | 0.62 A | 0.31 A |
   | 180 kHz (kira-kira XL4015, belum diverifikasi) | 0.35 A | 0.17 A |

   Firmware punya `FREQ <Hz>` (hanya saat OFF, rentang 10 sampai 100 kHz). Field GUI
   sudah ada sejak 2026-12-02. Menaikkan frekuensi menurunkan ripple dan memperkecil
   zona arus terputus, dengan harga rugi switching STP65NF06 dan D1 naik (cek suhu).
   Belum diuji di hardware. Rentang 100 kHz dibatasi firmware, 180 kHz butuh
   mengubah `constrain(..., 10000, 100000)` di handler `FREQ` dan cek timer TIM1.
   Gain PI hasil model hanya bergantung L dan C, jadi tidak berubah karena `FREQ`.
2. **Offset ADC dekat 0 V.** Terukur multimeter 0.041 V, GUI 0.005 V. Firmware hanya
   punya gain (`gVo`), tidak ada offset. `CAL VO` menolak di bawah 1 V.
   Koreksi dari catatan sebelumnya: **STM32F4 tidak punya kalibrasi ADC hardware**
   (`ADC_CR2_CAL` hanya ada di seri F1). Saran awal untuk memakainya salah. Perbaikannya
   harus software. Sudah ada di 1.3 sebagai `CAL VOZ` (belum diuji).
3. **Offset ACS712 di arus kecil.** Terbaca 0.115 A saat beban cuma 10 mA (1 count ADC
   sekitar 12 mA). Jalankan `ZERO` (tab Kalibrasi) saat OFF dengan Vin terpasang.
   `acszero` ikut berubah kalau Vin/5 V berubah, jadi ZERO ulang setelah Vin stabil.
4. **Batas 6 A belum divalidasi komponen.** Perlu: Isat L1 (toroid 47 uH), Rds(on)/Id/Qg
   STP65NF06 (dari ingatan 60 V, 60 A, Rds(on) sekitar belasan mohm; verifikasi
   datasheet), lebar trace jalur daya dan tebal tembaga, rating J1/J4, F1 6 A sama dengan
   batas kerja.
5. **Gate drive = Vin.** VCC IR2113 langsung dari F_VIN dan batas Vin OVP firmware 21 V.
   Vgs maksimum STP65NF06 sekitar +-20 V (verifikasi), jadi di Vin 19-21 V gate drive
   mendekati batas absolut. Pertimbangkan batas Vin di bawah itu atau zener gate.
6. Gain PI tidak disimpan (tidak ada EEPROM). Hilang tiap reset, kirim ulang dari GUI.
7. (selesai 2026-12-03) GUI lama dan `buck_monitor.html` dipindah ke `gui/legacy/`.
   Dashboard web yang dipakai sekarang ada di ESP (`web_page.h`).
8. (1.4) Masalah CC 1.3 di beban 6–10 ohm dan dip DCM -> CCM sudah tidak relevan
   dengan kontrol kaskade. Yang tersisa di 40 kHz: beban ringan (< 0.87 A) DCM,
   lonjakan beban Pi memburuk (Vmin 3.7 V) dan keluar dari CC overshoot ~0.7 V.
   Karena itu default FREQ 100 kHz.
9. Lonjakan penuh 5 A -> 0.4 A memberi Vo sesaat 6.3 V (nominal) sampai 7 V (sudut
   toleransi) karena iL hanya bisa turun secepat Vo / L. Preset Pi memasang OVP 6.5 V.
10. Kapasitor input C9 (470 uF radial 8 mm) kemungkinan kelebihan arus riak di 5 A
    (2.5 A RMS). Lihat `docs/HARDWARE_5A.md`.

## Aturan operasional yang penting

- Vin harus >= sekitar 11.5 V agar ON diterima (UVLO default 10 V, dan saat PRECHARGE
  Vin - Vout >= 11 V). PSU 5 V tidak bisa menjalankan konverter. DMAX 0.9.
- Setelah fault: tekan CLR fault dulu, baru ON. `ERR BUSY` artinya output sudah RUN.
- Hanya satu program boleh memegang COM (GUI atau Serial Monitor Arduino IDE).
- Urutan aman: PSU input 12 V (current limit 1 A), CLR, VSET/ILIM/SLEW, baru ON.

## Perintah berguna

```
# compile firmware
arduino-cli compile --fqbn "STMicroelectronics:stm32:GenF4:pnum=BLACKPILL_F411CE,usb=CDCgen,xserial=generic" <folder sketch>

# compile ESP32-C3
arduino-cli compile --fqbn "esp32:esp32:esp32c3:CDCOnBoot=cdc" firmware\esp_bridge

# GUI
python gui\buck_monitor.py          # atau shortcut Buck Monitor.lnk; --sim tanpa board
python -m pyflakes gui\buckgui

# uji dan gambar
python tests\run_tests.py           # --host (butuh g++, msys64 ucrt64) / --py
python docs\make_figures.py         # gambar v1.2 vs v1.3
```

Upload: STM32CubeProgrammer (DFU), tahan BOOT0 lalu reset. Protokol serial ada di
komentar header `buck_ctrl.ino`, dirangkum di `docs/PROTOCOL.md`.

## Langkah berikutnya (urutan bring-up)

1. Flash STM 1.4 tanpa ESP terpasang. Lewat USB: `ID` harus 1.4, `GET` harus memuat
   `cff=` dan `isr=`, INA219 `ina=1`. **`isr=` harus di bawah 60 % periode kontrol**
   (sekarang 50 us, jadi di bawah 30 us; 40 kHz gagal dengan 28 us dari 25 us).
2. Nyalakan Vin 12 V dulu, tanpa ON: `ZERO`. Cek arus ACS dekat 0 A di tab Monitor
   dan `acszero` mendekati 2000 count (bukan ~1780 seperti saat hanya USB).
3. PSU 12 V dengan current limit 1 A, beban 10 ohm, VSET 5, ILIM 1, ON (FREQ default
   100 kHz). Bandingkan Vo dengan multimeter, lalu wizard Kalibrasi (VOZ, VO, VI, IA).
4. Ulangi kasus tanpa beban (masalah terbuka 1). Bila trip, baca `EVT,TRIP` di Log dan
   kotak hitam di tab Scope (otomatis di-dump).
5. Tab Scope: uji step 5 -> 6 -> 5 V dengan beban 10 ohm (jendela 26 ms). Simpan CSV.
   Bila Vo bergetar: turunkan `CFF` (0.5) atau Kpi (ILOOP 0.5 500). Data untuk laporan.
6. Uji CC: beban 3 ohm dengan ILIM 1 A, lalu hubung singkat singkat (harus ditahan di
   1 A, bukan trip).
7. Menuju 5 A: ikuti `docs/HARDWARE_5A.md` (heatsink D1/Q2, tambah kapasitor input,
   naik bertahap 1 -> 5 A, catat suhu L1, Q2, D1, C9).
8. Raspberry Pi: tombol **Preset Raspberry Pi** di tab Kontrol (5.2 V, ILIM 5.5 A,
   OVP 6.5 V, 100 kHz). Sambungkan Pi saat OFF, lalu ON. Rekam lonjakan saat boot
   di Scope (Picu manual) dan bandingkan dengan `docs/img/kontrol_v13_vs_v14_pi.png`.
9. Flash ESP, pasang, cek `!stat` di konsol USB ESP (rx naik, bad tetap 0). Sambungkan
   ke AP `BUCK-xxxx`, buka `http://192.168.4.1`, lalu coba GUI mode WiFi.
10. Untuk laporan: data pembanding terhadap XL4015 (datasheet asli) dan hasil ukur board
    ini (ripple, regulasi beban, lonjakan beban Pi, batas arus CC). Grafik harness di
    `docs/img/` dapat dipakai sebagai prediksi pembanding hasil ukur.
