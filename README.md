# Process Mining Analyzer (BPIC17 dan Sepsis)

Aplikasi desktop (Python, PM4Py, PySide6) untuk menganalisis event log XES apa pun. Semua hasil dihitung dari file yang dipilih pengguna lewat GUI, tanpa nama aktivitas, nama dataset, atau angka hasil yang ditanam di kode.

- **Tahap 1:** menjawab latihan Bab 11 *Fundamentals of Business Process Management* pada BPI Challenge 2017 (Exercise 11.7 A-E, 11.15, 11.18, 11.22).
- **Tahap 2:** aplikasi general-purpose bergaya Disco: statistik log, filter yang bisa ditumpuk, Case Explorer, process discovery (Alpha Miner dan Inductive Miner), visualisasi Petri net, pemeriksaan soundness, dan empat metrik kualitas model (Exercise 11.10, Sepsis Cases).

![Jendela utama Tahap 2 pada log Sepsis](docs/screenshots/stage2_gui_statistics.png)

## Kebutuhan

| Komponen | Versi yang diuji |
| --- | --- |
| OS | Windows 11 |
| Python | 3.13.2 untuk audit final; 3.14.7 dan 3.14.8 tercatat pada pengujian tim sebelumnya |
| PM4Py | 2.7.23.13 |
| pandas / numpy | 3.1.1 / 2.5.5 |
| PySide6 | 6.12.0 |
| Graphviz (program `dot`) | 16.1.2, wajib untuk menggambar Petri net |
| RAM mesin uji PR #16 | 7,7 GB |
| Ruang disk | sekitar 1,2 GB untuk virtual environment |

Versi lengkap paket ada di `requirements.txt`. Versi yang sedang terpasang, termasuk jalur `dot`, tampil di tombol **Info dataset & versi**. Untuk mereproduksi hasil audit final, gunakan Python 3.13.2 dan jalankan `python --version` sebelum membuat `.venv`.

## Instalasi (PowerShell)

```powershell
git clone https://github.com/dianberlianhutasoit/bpic17-process-mining.git
cd bpic17-process-mining
git switch --track origin/fix/stage2-finalization
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Perintah di atas memanggil Python di `.venv` secara langsung, jadi environment tidak perlu diaktifkan.

## Sinkronisasi clone yang sudah ada

Dari root repository, pastikan `git status --short` kosong. Simpan perubahan lokal sebelum berpindah branch.

```powershell
git fetch origin
git switch fix/stage2-finalization
git pull --ff-only origin fix/stage2-finalization
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Jika branch lokal belum ada, gunakan `git switch --track origin/fix/stage2-finalization` setelah fetch. Buat `.venv` dengan langkah instalasi di atas jika belum tersedia. Jika `--ff-only` menolak pembaruan, periksa commit lokal sebelum melanjutkan. Setelah PR finalisasi digabungkan, versi yang sama dapat diambil dari `stage2/dev` dengan `git switch stage2/dev` dan `git pull --ff-only origin stage2/dev`.

## Graphviz

Paket Python `graphviz` tidak menyertakan program `dot`. Tanpa `dot`, aplikasi tetap berjalan tetapi Petri net tidak bisa digambar dan muncul pesan yang menjelaskannya.

1. Pasang Graphviz dari https://graphviz.org/download/.
2. Pastikan folder `bin`-nya masuk `PATH` (pada pemasangan standar: `C:\Program Files\Graphviz\bin`).
3. Buka PowerShell baru, lalu cek:

```powershell
dot -V
where.exe dot
.\.venv\Scripts\python.exe -c "import shutil; print(shutil.which('dot'))"
```

Jika PATH permanen belum aktif, jalankan `$env:Path = "C:\Program Files\Graphviz\bin;" + $env:Path` pada terminal yang akan membuka aplikasi atau pytest. Sesuaikan jalurnya dengan lokasi instalasi.

## Dataset

Dataset tidak disertakan karena ukurannya besar. Simpan di folder `data/` (tidak masuk Git). Format `.xes` dan `.xes.gz` bisa langsung dipakai, `.xes.gz` tidak perlu diekstrak.

| Dataset | Sumber | Dipakai untuk |
| --- | --- | --- |
| BPI Challenge 2017 | [4TU.ResearchData](https://data.4tu.nl/articles/dataset/BPI_Challenge_2017/12696884) | Tahap 1 dan regresi Tahap 2. Audit final: `BPI_Challenge_2017.xes`, 31.509 case, 1.202.267 event |
| Sepsis Cases - Event Log | [4TU.ResearchData](https://data.4tu.nl/articles/dataset/Sepsis_Cases_-_Event_Log/12707639) | Eksperimen discovery dan evaluasi Tahap 2. Audit final: `Sepsis Cases - Event Log.xes`, 1.050 case, 15.214 event |

## Menjalankan aplikasi (Tahap 2)

```powershell
.\.venv\Scripts\python.exe main.py
```

Toolbar: **Import** (Ctrl+O), **Filter** (tampil atau sembunyikan panel filter di kiri), **Reset filter**, **Export**, dan **Info dataset & versi**. Tab: **Statistics**, **Cases**, **Discovery**, **Evaluation**.

| Langkah | Cara |
| --- | --- |
| 1. Impor XES | Klik **Import**, pilih file. Progress bar tampil selama impor. File rusak atau atribut wajib hilang menghasilkan pesan error, dan log yang aktif sebelumnya tidak berubah |
| 2. Lihat statistik | Tab **Statistics**: ringkasan log, statistik per aktivitas, per resource (bila ada `org:resource`), dan durasi per case dengan pencarian |
| 3. Filter | Panel kiri. Pilih tipe, aktivitas, dan parameter, lalu **Terapkan filter**. Atau klik satu aktivitas di **Daftar cepat** (tab *Mengandung* atau *Berakhir pada*) untuk langsung memfilter |
| 4. Periksa case | Tab **Cases**: daftar case pada log aktif, pencarian Case ID, dan trace lengkap. Klik dua kali baris di Statistics untuk membukanya di sini |
| 5. Reset | **Reset filter** mengembalikan log asli. Model dan evaluasi yang bergantung pada log lama ikut dihapus |
| 6. Discovery | Tab **Discovery**: pilih Alpha Miner atau Inductive Miner (`noise_threshold`, baseline 0,0), lalu **Jalankan discovery**. Waktu dan parameter tampil, lalu Petri net digambar |
| 7. Petri net | **Perbesar (+)**, **Perkecil (-)** atau Ctrl+scroll, **Pas ke layar**, **100%**, dan **Ekspor gambar (PNG/SVG)...** |
| 8. Evaluasi | Tab **Evaluation**: klik **Jalankan evaluasi model aktif** untuk menghitung soundness, fitness, precision, generalization, dan simplicity |
| 9. Ekspor CSV | Menu **Export**, lalu pilih **Ekspor statistik log aktif (CSV)...** atau **Ekspor hasil filter terakhir (CSV)...** |

Cuplikan tambahan panel Statistics tersedia untuk [BPIC17](docs/screenshots/stage2_statistics_bpic17.png) dan [Sepsis](docs/screenshots/stage2_statistics_sepsis.png).

Filter `contains 'IV Antibiotics'` pada Sepsis dan trace case yang dipilih di tab Cases:

![Filter dan Cases](docs/screenshots/stage2_gui_filter_cases.png)

Discovery dengan Alpha Miner pada log Sepsis penuh:

![Discovery Alpha Miner](docs/screenshots/stage2_gui_discovery_alpha.png)

Evaluasi model Alpha Miner pada log Sepsis penuh:

![Evaluation](docs/screenshots/stage2_gui_evaluation.png)

### Filter

| Tipe | Aturan |
| --- | --- |
| Mengandung aktivitas | Case memuat minimal satu event aktivitas itu |
| Berakhir pada aktivitas | Event terakhir pada trace adalah aktivitas itu |
| Aktivitas berulang | Minimal N event aktivitas itu (lifecycle bisa dipilih) |
| Berulang oleh resource yang sama | Minimal N event oleh resource yang sama; resource kosong tidak dihitung |
| Eventually follows | Aktivitas pertama diikuti aktivitas kedua pada posisi lebih akhir, tidak harus bersebelahan |

- Filter bersifat per case: seluruh event dari case yang lolos dipertahankan, dan cycle time dihitung dari trace utuh.
- Filter bisa ditumpuk (AND). Persentase di status bar dihitung terhadap **log asal**.
- Pilihan aktivitas dan lifecycle diambil dari log yang dimuat. Tipe yang membutuhkan atribut yang tidak ada (misalnya `org:resource`) otomatis dinonaktifkan.
- Jika tidak ada case yang lolos, aplikasi menampilkan dialog **Tidak ada case**. Log aktif dan rantai filter sebelumnya tetap berlaku.

### Discovery dan evaluasi

- Discovery dan evaluasi memakai log aktif yang sama dan preprocessing yang sama. Fungsi PM4Py yang dipanggil: `discover_petri_net_alpha`, `discover_petri_net_inductive`, `check_soundness`, `fitness_token_based_replay`, `precision_token_based_replay`, `generalization_tbr`, dan `simplicity_petri_net`, dengan Alpha memakai parameter bawaan dan Inductive memakai `noise_threshold` yang dipilih. Rentangnya 0,0–1,0 dengan nilai awal 0,0.
- Metrik yang gagal dihitung tampil sebagai **N/A** beserta penyebabnya, tidak pernah diganti 0.
- Pemeriksaan soundness dibatasi 60 detik. Bila terlampaui, hasilnya N/A.
- Filter yang berhasil, reset, dan impor file baru menghapus model dan evaluasi lama. Worker berjalan di latar belakang dan `revision_id` mencegah hasil usang tampil.

## Hasil Sepsis (Exercise 11.10)

Audit final memakai log Sepsis penuh dan preprocessing yang sama untuk kedua model. Log berisi 1.050 case, 15.214 event, 16 aktivitas, dan mean cycle time 28,4691 hari. Lingkungan uji memakai Python 3.13.2, PM4Py 2.7.23.13, pandas 3.1.1, NumPy 2.5.5, PySide6 6.12.0, dan Graphviz 16.1.2.

| | Alpha Miner | Inductive Miner (noise 0,0) |
| --- | --- | --- |
| Parameter | Default | `noise_threshold=0.0` |
| Waktu discovery | 0,052 detik | 0,606 detik |
| Place / transisi / arc | 6 / 16 / 34 | 39 / 50 / 116 |
| Transisi silent | 0 | 34 |
| Marking awal → akhir | `start` → `end`, satu token | `source` → `sink`, satu token |
| Soundness | Not Sound | N/A (timeout 60 detik) |
| Fitness | 0,2659 | 1,0000 |
| Precision | 0,4426 | 0,2576 |
| Generalization | 0,9132 | 0,9025 |
| Simplicity | 0,4783 | 0,6224 |

Pada Inductive Miner, WOFLAN dihentikan setelah 60 detik. Evaluation menampilkan N/A beserta alasan timeout, sementara empat metrik kualitas masih tersedia. Hasil dan prosedur eksperimen tercatat di [laporan pengujian final](docs/stage2_test_report.md) dan [laporan discovery dan evaluasi](docs/stage2_discovery_eval.md).

## Ekspor CSV

| Menu | File yang dibuat |
| --- | --- |
| Ekspor statistik log aktif | Empat CSV: `<nama>.csv` (metrik ringkas), `<nama>_aktivitas.csv`, `<nama>_resource.csv`, `<nama>_per_case.csv` |
| Ekspor hasil filter terakhir | Empat CSV: `<nama>.csv` (ringkasan, denominator, persentase), `<nama>_case.csv`, `<nama>_evidence.csv`, `<nama>_event.csv` |

- File `_event.csv` memuat seluruh event dari case yang lolos. Bila lebih dari 200.000 event, aplikasi menanyakan dulu karena file bisa ratusan MB.
- Setiap file membawa kolom `dataset` dan `filter`. Durasi dalam hari, desimal 4 angka di belakang titik.
- CSV memakai pemisah koma, desimal titik, dan UTF-8. Di Excel berbahasa Indonesia, jangan buka dengan klik dua kali. Gunakan **Data > From Text/CSV**, pilih *File Origin* UTF-8 dan *Delimiter* koma. Jika angka desimal terbaca salah, klik **Transform Data**, lalu pada kolom itu pilih **Change Type > Using Locale > Decimal Number, English (United States)**.

## Regresi Tahap 1 pada BPIC17

Angka berikut dihasilkan ulang lewat filter Tahap 2 pada BPIC17 penuh (klik **Reset filter** sebelum tiap skenario):

| Filter di GUI | Hasil | Soal Tahap 1 |
| --- | --- | --- |
| Statistics tanpa filter | 31.509 case; 1.202.267 event | 11.7 A |
| Mengandung `O_Accepted` | 17.228 case; 18,1343 hari | 11.7 C |
| Mengandung `O_Refused` | 3.720 case; 16,8775 hari | 11.7 D |
| Berakhir pada `O_Cancelled` | 4.436 case; 23,5104 hari | 11.7 E |
| Aktivitas berulang, `W_Assess potential fraud`, minimal 2, lifecycle `complete` | 13 case | 11.15 |
| Berulang oleh resource yang sama, pengaturan sama | 3 case | 11.18 |
| Eventually follows `O_Cancelled` lalu `O_Accepted` | 902 case; 2,8627% dari log asal | 11.22 |

Mean cycle time seluruh case (11.7 B) adalah 21,8996 hari. Penjelasan selisih mean 11.7 D dan E terhadap buku ada di [docs/test_report.md](docs/test_report.md).

## Tahap 1: aplikasi per latihan

Antarmuka Tahap 1 (tab per exercise: Dataset, Overview, Exercise 11.7, 11.15 & 11.18, 11.22, Case Explorer, Export, About) dipertahankan di `src/stage1_window.py` sebagai baseline regresi. Tes lama memakainya, dan modul analisisnya (`analysis_117.py`, `advanced_analysis.py`) tetap dipakai.

Menjalankan GUI Tahap 1:

```powershell
.\.venv\Scripts\python.exe -c "import sys; from PySide6.QtWidgets import QApplication; from src.stage1_window import MainWindow; app = QApplication(sys.argv); w = MainWindow(); w.show(); sys.exit(app.exec())"
```

Hasil Tahap 1 pada BPIC17:

| Soal | Hasil aplikasi | Buku |
| --- | --- | --- |
| 11.7 A | 31.509 case | 31.509 |
| 11.7 B | 21,8996 hari | 21,9 |
| 11.7 C | 17.228 case; 18,1343 hari | 17.228; 18,1 |
| 11.7 D | 3.720 case; 16,8775 hari | 3.720; 16,8 |
| 11.7 E | 4.436 case; 23,5104 hari | 4.436; 23 |
| 11.15 | 13 case | 13 (Celonis) |
| 11.18 | 3 case | 3 (Celonis) |
| 11.22 | 902 dari 31.509 case = 2,8627% | tidak ada jawaban |

![Panel Exercise 11.7 (Tahap 1)](docs/screenshots/03_exercise_11_7.png)

Definisi yang dipakai Tahap 1:

| Istilah | Aturan |
| --- | --- |
| Cycle time | Event terakhir - event pertama pada trace asli, dalam hari. Filter memilih case, tidak membuang event |
| 11.7 C / D | Case memuat minimal satu `O_Accepted` / `O_Refused`; boleh beririsan |
| 11.7 E | Event terakhir pada trace adalah `O_Cancelled` |
| 11.15 | Minimal dua event `W_Assess potential fraud` dengan `lifecycle:transition = complete` |
| 11.18 | Seperti 11.15, dan minimal dua di antaranya oleh resource yang sama; resource kosong tidak dihitung |
| 11.22 | `O_Cancelled` diikuti `O_Accepted` pada posisi lebih akhir, tidak harus bersebelahan; denominator seluruh case |
| Urutan event | Menurut waktu (UTC); bila sama, mengikuti urutan di file XES |

## Keterbatasan

- Impor BPIC17 memakai memori hingga sekitar 4,3 GB dan butuh sekitar 1,5-4 menit. Jendela bisa tersendat 2-16 detik. Tutup aplikasi lain dan hindari impor ulang bila tidak perlu.
- Atribut wajib: `case:concept:name`, `concept:name`, `time:timestamp`. `lifecycle:transition` dan `org:resource` opsional, tetapi filter yang bergantung padanya dinonaktifkan bila atributnya tidak ada.
- Log Sepsis tidak punya `org:resource` (hanya `org:group`), jadi statistik resource kosong dan filter resource tidak tersedia.
- Pada pengujian tim sebelumnya dengan BPIC17 penuh, discovery Inductive Miner memerlukan sekitar 80 detik dan precision Alpha Miner mengalami `MemoryError`, yang tampil sebagai N/A. Waktu dan penggunaan memori bergantung pada mesin.
- Soundness dibatasi 60 detik dan bisa berakhir N/A pada model yang besar atau banyak cabang paralel.
- Petri net membutuhkan Graphviz `dot`. Tanpa itu, tampil pesan kesalahan dan model tetap tersedia untuk evaluasi.
- 11.22 pada Tahap 1 dihitung pada level case, bukan level offer.

## Pengujian

Letakkan `BPI_Challenge_2017.xes` dan `Sepsis Cases - Event Log.xes` di `data/` agar tes dataset penuh dijalankan. Untuk file terkompresi, gunakan `BPI_Challenge_2017.xes.gz` atau `BPI Challenge 2017.xes.gz` untuk BPIC17 dan `Sepsis Cases - Event Log.xes.gz` untuk Sepsis. Jalankan dari root repository dan pastikan `dot -V` berhasil di terminal yang sama.

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
$env:RUN_BPIC17_FULL = "1"
$env:RUN_STAGE2_FULL = "1"
.\.venv\Scripts\python.exe -X faulthandler -m pytest -ra
```

Audit final dengan Graphviz dan kedua dataset penuh menghasilkan **381 passed, 0 failed, 0 skipped, 0 xfailed** pada Python 3.13.2. Perbaikan siklus referensi viewer Qt lolos reproduksi teardown **100 siklus** dan regresi dalam suite penuh.

- [Laporan QA Tahap 2](docs/stage2_test_report.md)
- [Laporan revisi Tahap 2](docs/stage2_revision_report.md)
- [Laporan eksperimen discovery dan evaluasi](docs/stage2_discovery_eval.md)
- [Alur demo lima anggota](docs/stage2_demo_flow.md)
- [Laporan pengujian Tahap 1](docs/test_report.md)

## Struktur folder

```text
main.py                       titik masuk aplikasi (GUI Tahap 2)
requirements.txt
data/                         dataset lokal, tidak masuk Git
src/
  data_loader.py              impor dan validasi XES
  overview.py                 statistik log (build_statistics) dan overview Tahap 1
  statistics_panel.py         panel Statistics
  filter_engine.py            filter generik per case (apply_filter)
  filter_panel.py             panel filter di sisi kiri
  discovery.py                Alpha Miner dan Inductive Miner
  evaluation.py               soundness, fitness, precision, generalization, simplicity
  evaluation_panel.py         panel Evaluation
  petri_net_viewer.py         tampilan, zoom, dan ekspor Petri net
  case_explorer.py            daftar case dan trace
  exporter.py                 ekspor CSV
  app_state.py                state aplikasi dan aturan revision_id
  workers.py                  proses latar belakang
  main_window.py              jendela utama Tahap 2
  stage1_window.py            jendela utama Tahap 1 (baseline regresi)
  analysis_117.py             Exercise 11.7 A-E
  advanced_analysis.py        Exercise 11.15, 11.18, 11.22
  analysis_panel.py           panel hasil latihan Tahap 1
  table_model.py              tabel GUI
  contracts.py, constants.py  kontrak data dan nama kolom
  run_*.py                    menjalankan modul tanpa GUI
tests/                        tes unit, GUI, integrasi, dan regresi
docs/
  stage2_contract.md          kontrak integrasi Tahap 2
  stage2_*.md                 laporan filter, statistik, discovery/evaluasi, dan pengujian Tahap 2
  laporan.md, test_report.md, demo_flow.md, ...   dokumen Tahap 1
  screenshots/
```
