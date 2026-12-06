# Laporan Pengujian Tahap 2

Tanggal audit: 6 Desember 2026 (Asia/Jakarta). Branch audit: `fix/stage2-finalization`, basis `940c036` (PR #9–#15 telah terintegrasi). Lingkungan: Windows, Python 3.13.2, pytest 9.2.0, environment `.venv`, dependency proyek dari `requirements.txt` (PM4Py 2.7.23.13, pandas 3.1.1, PySide6 6.12.0). Executable Graphviz `dot` tidak ditemukan. Dataset lokal: `data/BPI_Challenge_2017.xes` (578.941.403 byte); dataset Sepsis tidak tersedia.

## Ringkasan hasil

| Pengujian | Hasil terbaru |
| --- | --- |
| Full suite `.venv\Scripts\python.exe -m pytest -v --basetemp=.pytest-tmp` | **332 passed, 48 skipped, 0 failed, 0 errors** setelah perbaikan path test (89,14 detik; 14 warning) |
| Regresi BPIC17 (`RUN_BPIC17_FULL=1`, `pytest tests/test_stage2_regression.py -k bpic`) | **8 passed, 31 deselected** (144,39 detik; 1 warning). Termasuk overview, enam filter, dan export pada full dataset lokal. |
| Validasi BPIC17 Tahap 2 langsung pada file lokal | 6 filter independen dan statistik cocok dengan expected; chain, denominator, dan ekspor CSV diperiksa. Detail di bawah. |
| Uji GUI manual di desktop | Belum dilakukan. Automated Qt tests menggunakan offscreen. |
| Full Sepsis pada run audit | Tidak dijalankan karena file dataset tidak tersedia lokal. Nilai historis dari eksperimen anggota dirujuk di `stage2_discovery_eval.md`, bukan diklaim sebagai hasil run audit ini. |

Full suite pertama di sandbox terbatas menghasilkan 133 error setup akibat akses direktori temp Windows dan 6 kegagalan proses soundness akibat `PermissionError` saat spawn proses. Setelah dijalankan dengan izin OS yang diperlukan dan temp path di workspace, seluruh 380 item dikumpulkan dan hasilnya 332 passed / 48 skipped / 0 failed. Ini menunjukkan error awal adalah batasan eksekusi, bukan bukti bug aplikasi.

## Cakupan otomasi dan hasil

Full suite meliputi test legacy Tahap 1 dan test Tahap 2: loader XES, statistik, seluruh filter dan chaining, Case Explorer, discovery, evaluasi, CSV export, GUI smoke/integration, state/revision worker, stale-result prevention, dan regresi data sintetis. Test import invalid, dataset tanpa atribut opsional, empty filter, reset, ganti dataset/model, dan ekspor termasuk di dalam suite.

48 skip mencakup tes opsional yang memang dikondisikan pada aset/lingkungan: Graphviz `dot` untuk rendering/viewer (termasuk `test_set_rendered_uses_worker_output`), Sepsis yang tidak tersedia, serta tes full dataset yang hanya diaktifkan melalui flag. Tidak ada test yang dihapus atau assertion yang dilemahkan.

## Investigasi `test_set_rendered_uses_worker_output`

Test tersebut **di-skip**, bukan abort, karena marker `needs_dot` pada `tests/test_petri_net_viewer.py` mendeteksi Graphviz `dot` tidak tersedia. Kode test memanggil `render_petri_net(model)` untuk membuat SVG sebelum `viewer.set_rendered(...)`; karena itu ia tidak mengisolasi lifecycle Qt/QSvgRenderer/worker secara terpisah tanpa Graphviz. Full suite sekarang tidak menunjukkan abort. Akar masalah abort historis belum dapat dipastikan tanpa reproduksi pada environment yang menyediakan Graphviz dan log crash aslinya. Ini bukan bukti bahwa masalah lifecycle telah diperbaiki.

## BPIC 2017 full dataset

File lokal bernama `BPI_Challenge_2017.xes`. Audit menemukan daftar path pada `tests/test_stage2_regression.py` hanya mengenali nama dengan spasi dan/atau akhiran `.xes.gz`. Path lokal ditambahkan tanpa mengubah assertion; delapan test BPIC lalu dijalankan dan lulus pada full dataset.

Validasi loader otomatis: 31.509 case, 1.202.267 event, 26 aktivitas, 149 resource, mean cycle time 21,8996 hari. Validasi filter dilakukan melalui skrip audit yang memuat file lokal, memanggil `build_statistics` dan `apply_filter` pada `original_df` untuk setiap kondisi, serta memeriksa expected berikut:

| Kondisi | Case | Mean cycle time |
| --- | ---: | ---: |
| `contains O_Accepted` | 17.228 | 18,1343 hari |
| `contains O_Refused` | 3.720 | 16,8775 hari |
| `ends_with O_Cancelled` | 4.436 | 23,5104 hari |
| repeated fraud complete >= 2 | 13 | 28,1619 hari (informasi tambahan) |
| same resource fraud complete >= 2 | 3 | 36,9402 hari (informasi tambahan) |
| eventually `O_Cancelled` -> `O_Accepted` | 902 (2,8627%) | 21,4004 hari (informasi tambahan) |

Setiap filter independen menerima dataframe asli. Chain tambahan dijalankan dari hasil filter `O_Accepted`; proporsi lolos tetap memakai denominator original 31.509. CSV ringkasan filter `O_Accepted` diekspor, dibaca kembali, dan diverifikasi: 17.228/31.509, 779.168 event, 54,6764%, mean 18,1343 hari. Validasi data dan ekspor lulus; skrip pemeriksa pasca-ekspor awal sempat berakhir dengan `AttributeError` hanya karena fungsi exporter mengembalikan path sebagai string, bukan `Path`. CSV telah diverifikasi ulang secara terpisah.

## Sepsis

Tidak ada `Sepsis Cases - Event Log.xes`/`.xes.gz` di `data/`. Maka metadata 1.050/15.214/16 dan metrik Alpha/Inductive pada laporan discovery sebelumnya tidak dihitung ulang oleh run ini. Test Sepsis yang memerlukan file di-skip karena alasan tersebut. Visualisasi juga memerlukan Graphviz.

## Peringatan

Terdapat 14 warning, antara lain deprecation `pm4py.check_soundness`, warning parsing timestamp pada test invalid-input, warning SciPy/NumPy dari dependensi PM4Py, dan fallback importer PM4Py karena `r4pm` opsional tidak terpasang. Tidak ada warning yang menyebabkan test gagal.

## Perintah reproduksi

```powershell
.\.venv\Scripts\python.exe -m pytest -v --basetemp=.pytest-tmp
$env:RUN_BPIC17_FULL="1"
.\.venv\Scripts\python.exe -m pytest -v tests/test_loader.py::test_real_bpic17_dataset_full_validation --basetemp=.pytest-tmp
```

Regresi BPIC17 dapat dijalankan dengan `RUN_BPIC17_FULL=1` dan `-k bpic`. Sepsis memerlukan dataset lokal dan `RUN_STAGE2_FULL=1`.
