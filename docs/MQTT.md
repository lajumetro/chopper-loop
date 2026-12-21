# MQTT untuk esp_bridge

ESP32-C3 adalah MQTT client. STM32 tetap memegang kontrol, validasi, clamp, dan
proteksi. MQTT berjalan paralel dengan dashboard HTTP/SSE lokal. Broker, WiFi STA,
atau NTP yang gagal tidak menghentikan dashboard lokal maupun kontrol STM32.

Broker yang disiapkan adalah EMQX Cloud Serverless dengan spend limit 0. Dengan
spend limit tersebut hanya kuota gratis yang dipakai. Deployment berhenti bila
kuota habis, bukan berubah menjadi tagihan.

## Persiapan EMQX Cloud

1. Buat akun EMQX Cloud.
2. Buat project, lalu **New Deployment**.
3. Pilih **Serverless**, bukan Dedicated Flex.
4. Pilih region terdekat yang tersedia, misalnya Singapore bila ditawarkan.
5. Pastikan **Spend Limit = 0**.
6. Deploy, lalu catat hostname pada halaman **Overview**.
7. Buka **Access Control -> Authentication** dan buat dua akun:
   - `esp32-buck01` untuk ESP32-C3.
   - `dashboard-buck01` untuk MQTTX atau dashboard.
8. Buka **Access Control -> Authorization** dan buat ACL berikut.

| Akun | Akses | Topik |
|---|---|---|
| `esp32-buck01` | Publish | `buck/buck01/telemetry` |
| `esp32-buck01` | Publish | `buck/buck01/status` |
| `esp32-buck01` | Publish | `buck/buck01/event` |
| `esp32-buck01` | Publish | `buck/buck01/params` |
| `esp32-buck01` | Publish | `buck/buck01/ack` |
| `esp32-buck01` | Publish | `buck/buck01/availability` |
| `esp32-buck01` | Subscribe | `buck/buck01/cmd` |
| `dashboard-buck01` | Subscribe | `buck/buck01/telemetry` |
| `dashboard-buck01` | Subscribe | `buck/buck01/status` |
| `dashboard-buck01` | Subscribe | `buck/buck01/event` |
| `dashboard-buck01` | Subscribe | `buck/buck01/params` |
| `dashboard-buck01` | Subscribe | `buck/buck01/ack` |
| `dashboard-buck01` | Subscribe | `buck/buck01/availability` |
| `dashboard-buck01` | Publish | `buck/buck01/cmd` |

Bila console EMQX menyediakan wildcard, ACL dapat dipadatkan menjadi publish
`buck/buck01/#` untuk ESP dan subscribe `buck/buck01/#` untuk dashboard, tetapi
izin command tetap harus dipisahkan seperti tabel di atas.

## Mengisi secrets.h

Salin `firmware/esp_bridge/secrets.example.h` menjadi `secrets.h` pada folder yang
sama, lalu isi WiFi STA dan MQTT:

```cpp
#define WIFI_STA_SSID "nama-wifi"
#define WIFI_STA_PASS "password-wifi"

#define MQTT_HOST     "hostname-dari-emqx.emqxsl.com"
#define MQTT_USERNAME "esp32-buck01"
#define MQTT_PASSWORD "password-akun-esp"
```

Jangan commit `secrets.h`. Password MQTT tidak dicetak ke serial dan tidak masuk
ke status MQTT.

ESP memakai TLS port 8883, SNI dari hostname, dan CA bundle bawaan ESP32. ESP
menunggu WiFi STA dan waktu NTP sebelum mulai connect agar pemeriksaan masa
berlaku sertifikat TLS benar.

Loop utama ESP tidak pernah menunggu socket TLS. Pesan keluar ditaruh di antrean
(`MQTT_PUB_QUEUE`, 8 pesan) lalu dikirim task publisher terpisah dengan
`esp_mqtt_client_publish`. Bila antrean penuh, pesan dibuang dan dihitung `dibuang`.
`esp_mqtt_client_enqueue` sengaja tidak dipakai: outbox QoS0 dikirim task MQTT satu
pesan per putaran (~1 s), sehingga telemetri tertunda makin lama. Keepalive 20 s,
sehingga Last Will `offline` terbit sekitar 30 s setelah ESP hilang. Timeout
jaringan 10 s dan jeda reconnect 5 s diatur di `config.h`.

Diagnostik tanpa kabel USB: buka `http://<ip-esp>/mqtt` dari jaringan yang sama.
Isinya jumlah connect/putus, lama sesi, publish ok/gagal/dibuang, publish terlama,
error terakhir (`tls`, `sock`, `connack`), jumlah WiFi putus dan kode alasannya,
heap, uptime, dan alasan reset terakhir. Isi yang sama muncul lewat `!mqtt`.

## Topik

| Topik | Arah | QoS | Retained | Isi |
|---|---|---:|---|---|
| `buck/buck01/telemetry` | ESP ke client | 0 | Tidak | Telemetri JSON ringkas, 2 Hz |
| `buck/buck01/status` | ESP ke client | 0 | Ya | Status STM32, WiFi, statistik link, jumlah connect `cn`, heap bebas |
| `buck/buck01/event` | ESP ke client | 0 | Tidak | Baris `EVT` STM32 dalam JSON `raw` |
| `buck/buck01/params` | ESP ke client | 0 | Ya | Baris `PAR` STM32 dalam JSON `raw` |
| `buck/buck01/cmd` | Client ke ESP | 1 | Tidak | Envelope command JSON |
| `buck/buck01/ack` | ESP ke client | 0 | Tidak | Hasil akhir command |
| `buck/buck01/availability` | ESP ke client | 1 | Ya | `online` atau Last Will `offline` |

Command retained ditolak dengan ack `RETAINED_CMD`. Ini mencegah perintah lama
dijalankan ulang setelah ESP reconnect.

## Telemetri

Contoh payload:

```json
{"t":456789,"st":2,"md":0,"flt":0,"vs":5.200,"il":5.000,"vi":12.350,"vo":5.200,"ia":1.020,"vn":5.190,"in":1.010,"po":5.250,"du":42.10}
```

| Kunci | Arti | Satuan |
|---|---|---|
| `t` | Waktu STM32 | ms |
| `st` | State: 0 IDLE, 1 PRECHARGE, 2 RUN, 3 FAULT | - |
| `md` | Mode: 0 CV, 1 CC | - |
| `flt` | Indeks fault pada `PROTOCOL.md` | - |
| `vs` | Setpoint tegangan | V |
| `il` | Batas arus | A |
| `vi` | Tegangan input | V |
| `vo` | Tegangan output | V |
| `ia` | Arus ACS712 | A |
| `vn` | Tegangan INA219 | V |
| `in` | Arus INA219 | A |
| `po` | Daya output | W |
| `du` | Duty cycle | % |

Kunci dibuat pendek karena traffic masuk dan keluar sama-sama mengurangi kuota
gratis EMQX. Telemetri dibatasi 2 Hz (`MQTT_TELEMETRY_MS`) walaupun `DAT` STM32 datang 10 Hz.

## Command dan ack

Publish ke `buck/buck01/cmd` dengan QoS 1 dan retained mati:

```json
{"id":"mqttx-0001","cmd":"PING"}
```

Contoh lain:

```json
{"id":"mqttx-0002","cmd":"VSET 5.2"}
{"id":"mqttx-0003","cmd":"ILIM 5"}
{"id":"mqttx-0004","cmd":"ON"}
{"id":"mqttx-0005","cmd":"OFF"}
```

ID harus 1 sampai 32 karakter dan hanya boleh berisi huruf, angka, titik, garis
bawah, dan tanda hubung. Gunakan ID baru untuk setiap command agar ack dapat
dicocokkan.

Ack diterbitkan ke `buck/buck01/ack`:

```json
{"id":"mqttx-0001","cmd":"PING","result":"ok","reply":"PONG"}
```

Nilai `result` adalah `ok`, `err`, `timeout`, `rejected`, atau `replaced`.
`replaced` berarti command setelan yang masih mengantre diganti nilai yang lebih
baru. `OFF` tetap mendahului antrean.

Whitelist MQTT tahap ini hanya:

```text
ON, OFF, CLR, VSET, ILIM, SLEW, GET, PING
```

Kalibrasi, gain, proteksi, `STEP`, recorder, dan `RESET` tidak dibuka melalui
MQTT. Perintah tersebut tetap memakai jalur lokal yang sudah ada.

## Uji pertama di hardware

1. Flash `esp_bridge` dengan board ESP32C3 Dev Module, USB CDC On Boot Enabled,
   dan flash 4 MB.
2. Buka serial monitor 115200. Pastikan muncul `MQTT siap`, lalu `MQTT ONLINE`.
3. Ketik `!mqtt` untuk melihat status dan statistik. Baris kedua berisi jumlah
   connect/putus, lama sesi terakhir, isi outbox, heap, dan error terakhir
   (`type`, `tls`, `sock`, `connack`). Setiap connect dan putus juga dicetak
   (`MQTT ONLINE (connect ke-N)`, `MQTT PUTUS setelah X ms online`).
4. Di MQTTX, connect memakai akun `dashboard-buck01`, TLS port 8883, dan
   subscribe `buck/buck01/#`. Alternatif tanpa MQTTX:

   ```bash
   pip install paho-mqtt
   python tools/mqtt_test.py --host hostname.emqxsl.com --username dashboard-buck01
   ```
5. Pastikan `availability` berisi `online`, lalu telemetry dan status masuk.
6. Publish `PING`, `GET`, `VSET`, dan `ILIM` dengan ID berbeda. Pastikan ack
   kembali dengan ID yang sama.
7. Uji `ON` dan `OFF` hanya pada beban aman. Pastikan `OFF` tetap bekerja saat
   command lain sedang mengantre.
8. Matikan WiFi atau broker. Dashboard lokal dan STM32 harus tetap berjalan.
9. Nyalakan lagi. ESP harus reconnect, availability kembali `online`, dan command
   lama tidak boleh dijalankan ulang.

## Troubleshooting

| Gejala | Pemeriksaan |
|---|---|
| `MQTT nonaktif` | `MQTT_HOST`, username, atau password masih kosong |
| `MENUNGGU WIFI/NTP` | WiFi STA belum connect atau NTP belum memberi waktu |
| `MQTT ERROR` berulang | Hostname, password, ACL, TLS, atau spend limit EMQX |
| Sesi putus tiap ~15 s, `publish_maks_ms` ~10000, WiFi tidak putus | Jalur internet ber-MTU kecil (hotspot laptop lewat Cloudflare WARP/VPN, MTU 1300). Pastikan `WIFI_STA_MTU 1280` aktif dan `/mqtt` menampilkan `mtu=1280`, atau matikan VPN di laptop |
| Connect lalu langsung putus | Client ID bentrok, ACL publish/subscribe ditolak (cek ACL `ack` dan `event`), akun salah, atau WiFi lemah. Lihat `connect`/`putus` dan `sesi terakhir` di `!mqtt` |
| Telemetry tidak masuk | STM32 offline, `DAT` belum aktif, atau ACL publish telemetry belum ada |
| Command tidak ada ack | ID tidak valid, payload lebih dari 192 byte, atau ACL ack belum ada |
| Ack `STM_OFFLINE` | Link UART STM32 ke ESP belum menerima baris valid |
| Ack `MQTT_CMD_NOT_ALLOWED` | Command memang tidak dibuka melalui MQTT |
