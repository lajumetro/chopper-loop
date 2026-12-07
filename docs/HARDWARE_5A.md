# Kesiapan hardware untuk 5 A (Raspberry Pi)

Firmware 1.4 sanggup meregulasi 5 A di model (lihat [KONTROL.md](KONTROL.md)).
Dokumen ini memeriksa apakah **board** sanggup membawa 5 A terus-menerus. Sumber
datanya: file PCB KiCad (`hardware/kicad/buck_converter.kicad_pcb`, diparse
otomatis), daftar komponen, dan hitungan. Spesifikasi komponen yang ditulis dari
ingatan ditandai *belum diverifikasi ke datasheet*.

Titik kerja: Vin 12 V, Vo 5.2 V, Io 5 A, PWM 100 kHz, duty ~0.48.

## Ringkasan

| Bagian | Status | Alasan |
|---|---|---|
| F1 6 A (jalur input) | aman | arus input ~2.5 A pada 26 W keluaran |
| J1, J4 (terminal 9.5 mm) | aman | jenis barrier terminal arus tinggi |
| ACS712-20A, shunt INA219 10 mohm | aman | 0.03 W dan 0.25 W |
| Q2 STP65NF06 | perlu heatsink kecil | ~0.6 W (konduksi + switching 100 kHz) |
| D1 MBR2045CT | **wajib heatsink** | ~1.3 W, TO-220 tanpa heatsink naik ~80 °C |
| C9 470 uF radial 8 mm (input) | **risiko** | arus riak RMS 2.5 A, jauh di atas rating kapasitor 8 mm |
| L1 47 uH toroid (footprint 16 mm) | **ukur** | arus puncak 5.35 A; saturasi dan DCR belum diketahui |
| Trace net VOUT | **cek di KiCad** | ada segmen 0.6 mm dan pour hanya 28 mm2 |

## Kapasitor input C9

Buck menarik arus input berbentuk pulsa. Arus riak RMS di kapasitor input:

```
Irms = Io x sqrt(D (1 - D)) = 5 x sqrt(0.48 x 0.52) = 2.5 A
```

Elko radial diameter 8 mm umumnya diberi rating sekitar 0.5–1 A RMS. Pada 2.5 A
kapasitor memanas, umurnya turun drastis, dan bisa menggembung. Ini bukan C1
(yang dikunci), jadi boleh diperbaiki: tambahkan kapasitor input paralel
(elko low-ESR rating >= 25 V dan/atau keramik 10 uF X7R dekat Q2/D1), atau
pakai catu 12 V dengan kabel pendek. Cek suhu C9 saat uji 3, 4, lalu 5 A.

## Induktor L1

- Arus puncak: 5 A + riak/2 = 5.35 A di 100 kHz (5.87 A di 40 kHz).
- Footprint toroid 16 x 8 mm termasuk kecil untuk 5 A. Bila mendekati saturasi,
  induktansi turun dan riak naik. Firmware sudah diuji tetap stabil dengan L -20 %,
  tetapi saturasi berat menaikkan puncak arus ke ambang AWD (ILIM + 1.5 A = 7 A).
- Cara cek tanpa osiloskop: tab Scope, lihat kolom *Puncak per tick* terhadap
  *Rata-rata*. Selisih yang membesar tidak proporsional saat arus naik = saturasi.
- Rugi DCR belum diketahui. Pada 40 mohm, 5 A memberi 1 W di L1.

## Semikonduktor dan pendinginan

| Komponen | Rugi (estimasi) | Dasar hitungan |
|---|---|---|
| D1 MBR2045CT | ~1.3 W | Vf ~0.5 V x 5 A x (1 - D); Vf belum diverifikasi |
| Q2 konduksi | ~0.3 W | Rds(on) panas ~26 mohm x 5^2 x D; belum diverifikasi |
| Q2 switching | ~0.3 W | 0.5 x 12 V x 5 A x ~100 ns x 100 kHz (gate 22 ohm) |
| L1 DCR | ~1 W | asumsi 40 mohm |
| C9 ESR | 0.6–1.2 W | 2.5^2 x 0.1–0.2 ohm |
| Shunt + ACS712 | ~0.3 W | |
| **Total** | **~4 W** | efisiensi ~86 % pada 26 W keluaran |

TO-220 tanpa heatsink sekitar 60 °C/W: D1 naik ~80 °C di atas suhu ruang. Heatsink
jepit kecil (~20 °C/W) menurunkannya ke ~25 °C. Q2 sebaiknya diberi heatsink juga.

## Trace PCB

Diparse dari file KiCad. Semua net daya punya pour tembaga di B.Cu, tetapi juga
segmen trace sempit:

| Net | Trace | Pour |
|---|---|---|
| VOUT | 0.6–3.0 mm | 28 mm2 |
| VOUT_M (shunt -> J4) | 3.0 mm | - |
| NodeSW | 0.6–1.0 mm | 67 mm2 |
| F_VIN | 0.8–2.0 mm | 76 mm2 |
| GND | 0.8 mm | 10 932 mm2 |

Kenaikan suhu trace luar tembaga 1 oz pada 5 A (IPC-2221):

| Lebar | 0.6 mm | 0.8 mm | 1.0 mm | 2.0 mm | 3.0 mm |
|---|---|---|---|---|---|
| Naik suhu | ~124 °C | ~77 °C | ~53 °C | ~17 °C | ~9 °C |

Segmen sempit yang hanya membawa sinyal (VO_MEAS, VS ke IR2113) tidak masalah.
Yang perlu dicek di KiCad: apakah ada segmen < 2 mm **di jalur arus beban**
L1 -> ACS712 -> shunt -> J4, atau di jalur switch node Q2 -> L1 / D1. Bila ada,
perkuat dengan timah tebal atau kawat tembaga di atas trace.

## Raspberry Pi

- **VSET 5.2 V** menutup rugi kabel. Kabel USB 1 m pada 3 A bisa jatuh ~0.3 V;
  pakai kabel pendek dan tebal. Board tidak punya remote sensing.
- **Pi 5 lewat USB-C**: board ini tidak bernegosiasi USB-PD. Pi 5 tetap menyala,
  tetapi membatasi arus port USB-nya (~600 mA) kecuali diatur
  `usb_max_current_enable=1` di `config.txt` (cek dokumentasi resmi Raspberry Pi).
  Pi 4 tidak butuh PD.
- **OVP 6.5 V** di preset: saat beban 5 A dilepas seketika, Vo sesaat bisa 6.3 V
  (nominal) sampai 7 V (sudut toleransi). OVP memutus output bila tegangan tinggi
  bertahan > 1 ms.
- Sambungkan Pi saat output **OFF**, lalu ON: soft start (SLEW 8 V/s) menaikkan
  tegangan dalam ~0.65 s tanpa lonjakan arus ke kapasitor input Pi. Matikan Pi
  dengan benar (shutdown) sebelum OFF.

## Urutan uji menuju 5 A

1. 1 A ke beban resistif 5 ohm, 100 kHz. Catat suhu D1, Q2, L1, C9 setelah 5 menit.
2. Naikkan ke 2, 3, 4, lalu 5 A (beban 1.04 ohm pada 5.2 V, minimal 30 W). Hentikan
   bila ada komponen > 80 °C, atau selisih *Puncak per tick* dan *Rata-rata* melonjak.
3. Rekam lonjakan beban di tab Scope (jendela 26 ms) dan bandingkan dengan
   `docs/img/kontrol_v13_vs_v14_pi.png`.
4. Baru setelah itu sambungkan Raspberry Pi.
