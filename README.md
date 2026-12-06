# Process Mining Analyzer — Tahap 2

Aplikasi desktop general-purpose untuk mengimpor event log XES, menghitung statistik, menyaring seluruh trace secara berantai, menelusuri case, menemukan Petri net dengan Alpha Miner atau Inductive Miner, mengevaluasi model, dan mengekspor hasil. Aplikasi utama tidak memakai tab per exercise; jawaban Tahap 1 tetap dapat direproduksi melalui filter dinamis.

## Tampilan

Screenshot yang tersedia di repository:

- Statistik BPIC 2017: ![Statistics BPIC 2017](docs/screenshots/stage2_statistics_bpic17.png)
- Statistik Sepsis: ![Statistics Sepsis](docs/screenshots/stage2_statistics_sepsis.png)

## Fitur

- Impor `.xes` dan `.xes.gz`; validasi atribut wajib dan peringatan atribut opsional.
- Statistik log dan frekuensi aktivitas/resource yang mengikuti dataset aktif.
- Filter `contains`, `ends_with`, `repeated`, `same_resource`, dan `eventually`; filter dapat dirantai sebagai AND dan mempertahankan seluruh event pada case yang lolos.
- Case Explorer mengikuti log aktif dan menampilkan trace.
- Discovery Petri net Alpha Miner (default) dan Inductive Miner (`noise_threshold=0.0`), evaluasi soundness, fitness, precision, generalization, serta simplicity.
- Background workers dan `revision_id` untuk membuang hasil usang.
- Ekspor CSV statistik/filter dan visualisasi Petri net PNG/SVG.

## Persyaratan dan instalasi

Python 3.13+ disarankan. Environment proyek yang diaudit memakai Python 3.13.2 dan dependency yang dipatok di `requirements.txt`.

```powershell
git clone https://github.com/dianberlianhutasoit/bpic17-process-mining.git
cd bpic17-process-mining
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Graphviz

Petri net membutuhkan executable Graphviz `dot`, selain package Python. Unduh Graphviz untuk Windows dari [graphviz.org/download](https://graphviz.org/download/), instal, lalu tambahkan folder `bin` Graphviz (umumnya `C:\Program Files\Graphviz\bin`) ke `PATH`. Tutup dan buka kembali terminal, kemudian pastikan `where.exe dot` menemukan executable. Tanpa `dot`, fungsi lain tetap dapat dipakai, tetapi render/export Petri net tidak tersedia.

## Dataset

Dataset tidak disimpan di Git. Unduh dari sumber resmi 4TU.ResearchData dan letakkan di `data/`:

- [BPI Challenge 2017](https://data.4tu.nl/articles/dataset/BPI_Challenge_2017/12696884) — format XES atau XES.GZ.
- [Sepsis Cases — Event Log](https://data.4tu.nl/articles/dataset/Sepsis_Cases_-_Event_Log/12707639) — format XES atau XES.GZ.

Aplikasi dapat membuka file dari lokasi mana pun. Folder `data/` hanya menjadi lokasi yang dikenali oleh regression tests. File lokal yang ditemukan saat audit: `data/BPI_Challenge_2017.xes` (578.941.403 byte); Sepsis tidak ditemukan.

## Menjalankan

```powershell
.\.venv\Scripts\python.exe main.py
```

## Alur penggunaan

1. Pilih **Import** dan buka event log.
2. Tinjau ringkasan, aktivitas, resource, dan durasi pada tab **Statistics**.
3. Gunakan filter dock untuk memilih aktivitas dan kondisi; **Apply** menambah kondisi ke rantai AND. **Reset filter** mengembalikan log asli.
4. Buka tab **Cases** untuk mencari case dan melihat trace dari log aktif.
5. Di tab **Discovery**, pilih Alpha Miner atau Inductive Miner dan jalankan discovery. Gunakan zoom/fit pada viewer dan ekspor PNG/SVG bila Graphviz tersedia.
6. Buka **Evaluation** untuk metrik model. Nilai `N/A` disertai pesan penyebab jika suatu pemeriksaan gagal atau timeout.
7. Gunakan menu **Export** untuk mengekspor statistik log aktif atau hasil filter terakhir.

Untuk mereproduksi jawaban latihan Tahap 1 dari filter generik: `contains O_Accepted` (11.7 C), `contains O_Refused` (11.7 D), `ends_with O_Cancelled` (11.7 E), `repeated W_Assess potential fraud >= 2 complete` (11.15), `same_resource W_Assess potential fraud >= 2 complete` (11.18), dan `eventually O_Cancelled -> O_Accepted` (11.22). Statistik log asli memuat 11.7 A/B.

## Hasil eksperimen yang tercatat

Hasil BPIC 2017 yang menjadi expected regression: 31.509 case, 1.202.267 event, mean cycle time 21,8996 hari; 11.7 C 17.228 case (18,1343 hari), D 3.720 (16,8775 hari), E 4.436 (23,5104 hari), 11.15 13 case, 11.18 3 case, dan 11.22 902 case (2,8627%). Loader otomatis dan delapan regression BPIC17 Tahap 2 lulus pada file lokal: overview, enam kondisi filter independen, dan ekspor CSV. Detail run ada di [laporan pengujian](docs/stage2_test_report.md).

Hasil Sepsis yang tercatat di [laporan discovery/evaluation](docs/stage2_discovery_eval.md): 1.050 case, 15.214 event, 16 aktivitas. Alpha: fitness 0,2659; precision 0,4426; generalization 0,9132; simplicity 0,4783; soundness Not Sound. Inductive (`noise_threshold=0.0`): fitness 1,0000; precision 0,2576; generalization 0,9025; simplicity 0,6224; soundness N/A karena timeout WOFLAN. Dataset Sepsis tidak tersedia lokal saat audit ini, jadi hasil tersebut belum direproduksi ulang pada run audit ini.

## Pengujian

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -v
```

Untuk dataset besar, gunakan env flag yang didukung test: `$env:RUN_BPIC17_FULL="1"` dan/atau `$env:RUN_STAGE2_FULL="1"`. Detail hasil aktual, skip, dan batasan tercatat di [docs/stage2_test_report.md](docs/stage2_test_report.md).

## Struktur project

```text
main.py
src/
  app_state.py             state dan revisi dataset/model
  data_loader.py           impor/validasi XES
  overview.py              statistik umum
  filter_engine.py         filter general-purpose
  filter_panel.py          UI filter
  case_explorer.py         daftar case dan trace
  discovery.py             Alpha/Inductive Miner
  evaluation.py            soundness dan metrik kualitas
  evaluation_panel.py      UI evaluasi
  petri_net_viewer.py      render Petri net dan ekspor PNG/SVG
  exporter.py              ekspor CSV
  workers.py               proses background
  main_window.py           GUI utama Tahap 2
  stage1_window.py         GUI lama untuk regresi Tahap 1
  contracts.py, constants.py, table_model.py
requirements.txt
data/                       dataset lokal, tidak masuk Git
tests/                      test unit, integrasi, dan regression
docs/                       kontrak, laporan, alur demo, screenshot
```

## Keterbatasan audit

- Graphviz `dot` tidak terpasang di lingkungan audit, sehingga render Petri net, zoom/fit berbasis hasil render, serta ekspor PNG/SVG belum dapat diverifikasi pada run ini.
- Dataset Sepsis tidak tersedia lokal; uji full Sepsis tidak dijalankan.
- BPIC17 full loader lulus, tetapi regression filter khususnya belum berjalan ulang karena nama file test yang diharapkan tidak sama dengan nama file lokal.
- Impor dan evaluasi log besar dapat memakan waktu/memori. Evaluasi soundness bisa timeout; UI menunjukkan `N/A` dengan alasan.
- Pengujian GUI otomatis menggunakan Qt offscreen; uji penggunaan manual di desktop tetap diperlukan.
