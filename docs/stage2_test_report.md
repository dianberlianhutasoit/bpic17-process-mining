# Laporan Pengujian (QA) - Tahap 2

Tanggal uji: 5 Desember 2026. Kode: `stage2/dev` commit `2c42cbe` (PR #9 sampai #12 sudah masuk) ditambah `tests/test_stage2_regression.py`.

| Lingkungan | Nilai |
| --- | --- |
| OS | Windows 11 Home |
| Python | 3.14.8 |
| PM4Py / pandas / PySide6 | 2.7.23.13 / 3.1.1 / 6.12.0 |
| Graphviz | 16.1.2 (`dot` ada di PATH) |
| Sepsis | `Sepsis Cases - Event Log.xes.gz` dari 4TU.ResearchData, MD5 `b5671166ac71eb20680d3c74616c43d2` |
| BPIC17 | `BPI Challenge 2017.xes.gz` dari 4TU.ResearchData, MD5 `10b37a2f78e870d78406198403ff13d2` |

## 1. Ringkasan

| Pengujian | Hasil |
| --- | --- |
| Seluruh test otomatis (`python -m pytest`) | 326 passed, 11 skipped (10 test regression butuh flag di bawah, 1 test BPIC17 loader Tahap 1) |
| Regression penuh (`RUN_STAGE2_FULL=1`, `RUN_BPIC17_FULL=1`) | `tests/test_stage2_regression.py`: 32 passed (7 menit 9 detik); 7 test impor gagal dan pergantian model ditambahkan sesudahnya dan lulus di mode default |
| Skenario Sepsis: filter engine dibandingkan hitungan pandas manual | 7 dari 7 sama |
| Jawaban Tahap 1 (BPIC17) lewat filter generik | 8 dari 8 sama |
| Kerusakan kode buatan (mutation check) | 10 dari 10 tertangkap oleh `tests/test_stage2_regression.py` (2 mutasi lain ternyata tidak mengubah perilaku) |
| Uji alur GUI Tahap 2 (`MainWindow`) | Belum, menunggu GUI Tahap 2 di-merge (bagian 7) |

Dataset tidak ikut di repository. Test Sepsis jalan otomatis bila file ada di `data/`; bila tidak ada, test itu di-skip, bukan gagal.

## 2. Test per modul

| File | Jumlah test | Isi |
| --- | ---: | --- |
| `tests/test_filter_engine.py` | 34 | Lima filter, lifecycle, resource kosong, timestamp sama, denominator, filter berantai |
| `tests/test_discovery.py` | 19 | Alpha dan Inductive, preprocessing, log tidak valid |
| `tests/test_evaluation.py` | 15 | Soundness (termasuk timeout), empat metrik, N/A bukan 0 |
| `tests/test_petri_net_viewer.py` | 29 | Render SVG/PNG, marking, transisi silent, zoom/fit, ekspor gambar, Graphviz tidak ada |
| `tests/test_case_explorer.py` | 36 | Daftar case dari log aktif, pencarian, urutan trace, atribut opsional |
| `tests/test_exporter.py` | 41 | Ekspor Tahap 1, statistik log aktif, hasil filter, desimal, UTF-8 |
| `tests/test_stage2_regression.py` | 39 | Alur log aktif ke semua modul, impor gagal, pergantian model (bagian 3 sampai 5) |
| Test Tahap 1 lain | 124 | Loader, analisis 11.x, GUI Tahap 1, integrasi Tahap 1 |

## 3. Alur log aktif (log sintetis)

Pola rantai filter mengikuti `docs/stage2_filter_report.md` bagian 7, yaitu cara GUI mengisi `AppState.active_df`.

| Uji | Expected | Status |
| --- | --- | --- |
| `contains` untuk setiap aktivitas di log | Sama dengan hitungan manual; tidak ada nama aktivitas yang di-hard-code | Lulus |
| Rantai `contains Review` AND `repeated Review >= 2x` | C05, C06, C07; trace utuh (9 event); 21,4286% dari 14 case, 60% dari input | Lulus |
| Reset filter | `active_df` kembali ke log asli | Lulus |
| Log aktif yang sama di semua modul | Statistik, Case Explorer, discovery (Alpha dan Inductive), dan ekspor sama-sama 3 case / 9 event | Lulus |
| Petri net viewer | Semua aktivitas log aktif tampil; `clear()` menghapus gambar | Lulus |
| Filter tanpa hasil | Case Explorer "0 case", ekspor hanya header, discovery memberi pesan "log kosong" | Lulus |
| Timestamp sama | C10 (B lalu A) dan C11 (A lalu B) mengikuti urutan XES di filter dan di Case Explorer | Lulus |
| Log tanpa `org:resource` | `same_resource` ditolak dengan pesan yang menyebut kolomnya; filter lain, Case Explorer, discovery, dan ekspor jalan | Lulus |
| File XES sintetis | Hasil sama dengan DataFrame yang sama | Lulus |
| Impor gagal: XES rusak, tanpa `time:timestamp`, bukan `.xes`, file 0 byte | Satu kelas error (`EventLogLoadError`) dengan pesan yang menyebut nama file/atribut; log aktif di Case Explorer dan model di viewer tetap | Lulus |
| Log tanpa `lifecycle:transition` dan `org:resource` | Termuat dengan peringatan; filter yang butuh lifecycle ditolak dengan pesan; filter lain dan discovery jalan | Lulus |
| Ganti model Alpha ke Inductive di viewer | Ringkasan dan gambar ikut berganti; gambar lama tidak menumpuk; SVG ekspor Alpha 0 transisi silent, Inductive sesuai jumlah silent | Lulus |
| Filter berubah setelah discovery | Viewer dikosongkan (ekspor nonaktif), model baru memakai log aktif baru | Lulus |

## 4. Validasi Sepsis

1.050 case, 15.214 event, 16 aktivitas. Semua event ber-lifecycle `complete`. Log ini tidak punya `org:resource` (hanya `org:group`). Mean cycle time 28,4691 hari, median 5,3434 hari.

### Filter

Expected dihitung ulang dengan pandas biasa (urutkan per case berdasarkan timestamp lalu urutan XES, kemudian periksa kondisi). Setelah itu dibandingkan dengan `apply_filter`. Persentase memakai denominator 1.050 case.

| Filter | Case | Event | Persentase | Mean cycle time (hari) | Status |
| --- | ---: | ---: | ---: | ---: | --- |
| contains `Admission IC` | 110 | 3.544 | 10,4762% | 51,7910 | Sama |
| ends with `Release A` | 393 | 6.041 | 37,4286% | 6,6646 | Sama |
| ends with `Return ER` | 291 | 5.332 | 27,7143% | 89,7658 | Sama |
| repeated `Admission NC` >= 2x (complete) | 313 | 6.223 | 29,8095% | 37,2751 | Sama |
| eventually `ER Registration` -> `IV Antibiotics` | 821 | 13.291 | 78,1905% | 32,2561 | Sama |
| eventually `IV Antibiotics` -> `ER Registration` | 2 | 32 | 0,1905% | 30,3485 | Sama |
| contains `Admission IC` AND ends with `Release A` | 43 dari 110 | - | 4,0952% (39,0909% dari input) | 11,5210 | Sama |
| same resource (`CRP`) | Ditolak: "Missing required XES column(s): org:resource" | | | | Sesuai |

Pasangan `eventually` dibalik untuk memastikan urutan diperiksa (821 case dibanding 2 case).

### Case Explorer, viewer, dan ekspor

| Uji | Hasil |
| --- | --- |
| Case Explorer setelah rantai filter di atas | 43 case, sama dengan `case_ids`; `org:group` muncul setelah "Tampilkan atribut lain"; label menyebut `org:resource` tidak ada |
| Petri net Inductive | Ke-16 aktivitas tampil di SVG |
| Ekspor hasil filter dan statistik | Nama filter "contains 'Admission IC' AND ends with 'Release A'"; 43 case dari input 110; denominator 1.050; 4,0952%; mean 11,5210 hari; jumlah event sama dengan log aktif |

### Discovery dan evaluasi

Expected diambil dari `docs/stage2_discovery_eval.md` bagian 3.

| | Alpha Miner | Inductive Miner (`noise_threshold = 0.0`) | Status |
| --- | --- | --- | --- |
| Struktur | 6 place, 16 transisi (0 silent), 34 arc | 39 place, 50 transisi (34 silent), 116 arc | Sama |
| Soundness | Not sound | N/A (WOFLAN tidak selesai dalam batas waktu) | Sama |
| Fitness | 0,2659 | 1,0000 | Sama |
| Precision | 0,4426 | 0,2576 | Sama |
| Generalization | 0,9132 | 0,9025 | Sama |
| Simplicity | 0,4783 | 0,6224 | Sama |

## 5. Regression BPIC17 (jawaban Tahap 1 lewat filter generik)

| Soal | Filter | Expected (Tahap 1) | Status |
| --- | --- | --- | --- |
| 11.7 A dan B | Statistik log asli | 31.509 case, 1.202.267 event, mean 21,8996 hari | Sama |
| 11.7 C | contains `O_Accepted` | 17.228 case, 18,1343 hari | Sama |
| 11.7 D | contains `O_Refused` | 3.720 case, 16,8775 hari | Sama |
| 11.7 E | ends with `O_Cancelled` | 4.436 case, 23,5104 hari | Sama |
| 11.15 | repeated `W_Assess potential fraud` >= 2x (complete) | 13 case | Sama |
| 11.18 | same resource, aktivitas yang sama | 3 case | Sama |
| 11.22 | eventually `O_Cancelled` -> `O_Accepted` | 902 case, 2,8627% | Sama |
| Ekspor 11.7 C | `export_filter_result_csv` | 17.228 dari 31.509 case, 54,6764%, 18,1343 hari | Sama |

## 6. Performa

| Langkah | Waktu |
| --- | --- |
| Impor Sepsis | ~1 detik |
| Discovery Sepsis (Alpha / Inductive) | 0,04 / 0,2 detik |
| Evaluasi Sepsis (Alpha / Inductive, soundness timeout 30 detik) | 20 / 83 detik |
| Ekspor hasil filter Sepsis (4 file) | < 0,1 detik |
| Impor BPIC17 | 90 sampai 210 detik (tergantung beban laptop) |
| Ekspor contains `O_Accepted` BPIC17 dengan file event (779.168 event, 166 MB) | ~10 detik |
| Case Explorer BPIC17: mengetik di pencarian / membuka satu case | ~27 ms / ~38 ms |

## 7. Catatan untuk integrasi GUI

1. **Graphviz wajib untuk Petri net.** Bila `dot` tidak ada, viewer menampilkan pesan berisi cara pasang (graphviz.org dan PATH), bukan crash. README perlu panduan instalasinya.
2. **Render dan ekspor di worker.** Render Petri net besar dan ekspor file event BPIC17 (~10 detik) sebaiknya di background worker. Viewer menyediakan `render_petri_net(model)` untuk worker dan `set_rendered(model, svg)` untuk thread GUI. `export_filter_result_csv(..., include_events=False)` melewati file event.
3. **Sepsis tidak punya `org:resource`.** Filter "same resource" sebaiknya dinonaktifkan atau diberi peringatan untuk log seperti ini. Bila tetap dijalankan, engine menolak dengan pesan yang jelas.
4. **Soundness Inductive di Sepsis = N/A.** Ini kendala WOFLAN (lihat laporan discovery), bukan bug. GUI harus menampilkan N/A beserta alasannya, bukan 0 atau "sound".
5. **Desimal di Excel lokal Indonesia.** CSV memakai titik desimal (sama seperti Tahap 1). Excel berbahasa Indonesia bisa salah membaca 18.1343. Gunakan Data > From Text/CSV dan pilih locale English, atau buka di LibreOffice/Python.

### Checklist alur GUI (dijalankan setelah GUI Tahap 2 di-merge)

- [ ] Impor Sepsis lewat menu; statistik 1.050 case / 15.214 event.
- [ ] Pilihan aktivitas di filter berasal dari log (16 aktivitas Sepsis), bukan daftar tetap.
- [ ] Rantai filter contains `Admission IC` AND ends with `Release A`: 43 case, 4,0952%.
- [ ] Case Explorer mengikuti filter (43 case); reset filter mengembalikan 1.050 case.
- [ ] Discovery Alpha dan Inductive di log aktif; viewer menampilkan model; zoom, fit, ekspor PNG/SVG.
- [ ] Evaluasi tampil; soundness Inductive N/A dengan alasan; GUI tidak membeku.
- [ ] Filter diganti saat discovery masih jalan: hasil lama tidak ditampilkan (`revision_id`).
- [ ] Ekspor statistik dan hasil filter dari GUI; isi CSV sama dengan tabel di atas.
- [ ] Impor BPIC17; jawaban bagian 5 bisa diulang dari menu filter.

## 8. Cara menjalankan

```powershell
# semua test (Sepsis ikut bila file ada di data/)
python -m pytest

# regression lengkap: evaluasi Sepsis (~2 menit) + BPIC17 (impor ~90 detik)
$env:RUN_STAGE2_FULL = "1"; $env:RUN_BPIC17_FULL = "1"
python -m pytest tests/test_stage2_regression.py -rs
```
