# Laporan Pengujian Tahap 2

Audit 6 Desember 2026 memakai Windows, Python 3.13.2 (.venv), pytest 9.2.0, PM4Py 2.7.23.13, pandas 3.1.1 dan PySide6 6.12.0. Kedua dataset XES lokal dipakai tanpa perubahan. Graphviz 16.1.2 (20261121.0218) tersedia di `C:\Program Files\Graphviz\bin` dan ditemukan oleh `shutil.which("dot")` dari Python. Render dan tes yang memanggil subprocess Graphviz menggunakan PATH tersebut.

Suite lengkap setelah perbaikan, dengan `RUN_BPIC17_FULL=1` dan `RUN_STAGE2_FULL=1`, selesai dengan **381 passed, 0 failed, 0 skipped, 0 xfailed** dalam 368,63 detik. Ke-14 warning mencakup deprecation dependensi, parsing timestamp pada test input invalid, dan fallback importer PM4Py.

## BPIC 2017

| Pemeriksaan | Expected | Aktual |
| --- | ---: | ---: |
| Case / event | 31.509 / 1.202.267 | 31.509 / 1.202.267 |
| Mean cycle time (hari) | 21,8996 | 21,8996 |
| Contains O_Accepted (case, hari) | 17.228 / 18,1343 | 17.228 / 18,1343 |
| Contains O_Refused (case, hari) | 3.720 / 16,8775 | 3.720 / 16,8775 |
| Ends with O_Cancelled (case, hari) | 4.436 / 23,5104 | 4.436 / 23,5104 |
| Repeated fraud complete | 13 | 13 |
| Same resource fraud complete | 3 | 3 |
| O_Cancelled eventually O_Accepted | 902 / 2,8627% | 902 / 2,8627% |

Keenam filter independen memakai log asli. Test ekspor memeriksa ringkasan Accepted dengan denominator 31.509 dan persentase 54,6764%.

Run khusus regresi dan statistik dengan kedua dataset penuh selesai dengan **53 passed** dalam 222,44 detik. Fixture regresi BPIC memakai satu impor untuk overview, filter, dan ekspor.

## Sepsis

Full log yang sama dan preprocessing yang sama dipakai untuk kedua model. Metadata aktual sama dengan expected, yaitu 1.050 case, 15.214 event, 16 aktivitas, mean cycle time 28,4691 hari. Atribut `org:resource` tidak tersedia.

| Pengukuran | Alpha expected | Alpha aktual | Inductive expected | Inductive aktual |
| --- | --- | --- | --- | --- |
| Place / transisi / arc | 6 / 16 / 34 | 6 / 16 / 34 | 39 / 50 / 116 | 39 / 50 / 116 |
| Transisi silent | 0 | 0 | 34 | 34 |
| Fitness | 0,2659 | 0,2659 | 1,0000 | 1,0000 |
| Precision | 0,4426 | 0,4426 | 0,2576 | 0,2576 |
| Generalization | 0,9132 | 0,9132 | 0,9025 | 0,9025 |
| Simplicity | 0,4783 | 0,4783 | 0,6224 | 0,6224 |
| Soundness | Not Sound | Not Sound | N/A | N/A (timeout 60 detik) |

Alpha menggunakan parameter default, discovery 0,052 detik, evaluasi 12,26 detik, initial marking `start` dan final marking `end`, masing-masing satu token. Inductive menggunakan `noise_threshold=0.0`, discovery 0,606 detik, evaluasi 93,67 detik, initial marking `source` dan final marking `sink`, masing-masing satu token. WOFLAN dihentikan setelah 60 detik tanpa hasil. Keempat metrik kualitas tetap tersedia.

Graphviz dan Qt merender kedua model. File PNG Alpha 1317 × 927 dan Inductive 3394 × 1335 berhasil dibuka dengan QImage. File SVG Alpha 20.084 byte dan Inductive 60.202 byte lolos parsing XML. Otomasi viewer menjalankan zoom masuk/keluar, fit, penggantian model dan clear. Modul viewer sendiri lulus 29 test, termasuk marking, silent transition, penanganan kegagalan render dan ekspor.

## Investigasi abort Qt

Dengan Graphviz aktif, suite awal mengalami `Fatal Python error: Aborted`. Titik abort berpindah antara test viewer dan GUI, sementara modul viewer sendiri lulus 29 test. Traceback pada run gabungan berhenti di `QApplication.processEvents()`, terkadang ketika `TaskWorker` atau `ImportWorker` sedang berjalan. Mempertahankan satu QApplication untuk seluruh suite percobaan juga masih mereproduksi abort.

Reproduksi terisolasi membuka viewer dengan SVG yang valid, menutupnya, membuang referensi terakhir, lalu memanggil `gc.collect()` di thread lain. Kode awal abort pada siklus pertama. `PetriNetViewer` dan `_ZoomView` saling memegang referensi kuat sehingga penghancuran widget bisa tertunda hingga cyclic GC di luar thread GUI. Setelah view memakai referensi balik yang lemah dan parent Qt yang eksplisit, 100 siklus reproduksi lolos dengan viewer terlepas sebelum GC berjalan. Test regresi baru memeriksa pelepasan tersebut setelah viewer berisi model ditutup. Urutan integrasi yang sebelumnya abort selesai dengan **134 passed, 1 skipped** dalam 53,50 detik. Skip itu adalah loader BPIC penuh karena flag belum diaktifkan pada run tersebut.

## Integrasi GUI

Smoke test dengan backend Windows membuka jendela utama dan memeriksa empat tab. Otomasi melalui jendela Windows juga menjalankan import Sepsis dengan worker asli, filter AND hingga 43 case, Cases, reset ke 1.050 case, discovery dan evaluation kedua algoritma pada log penuh, ekspor empat CSV statistik, dan clear saat filter berubah. Tes pytest melengkapi pemeriksaan impor gagal, atribut opsional, hasil kosong, pergantian dataset, serta pembuangan hasil worker dengan revisi lama. Otomasi menyimulasikan pemilihan file. Dialog asli, interaksi operator dan responsivitas dengan perekam layar belum diperiksa secara manual.

## Reproduksi

```powershell
$env:Path = "C:\Program Files\Graphviz\bin;" + $env:Path
dot -V
$env:RUN_BPIC17_FULL = "1"
$env:RUN_STAGE2_FULL = "1"
.\.venv\Scripts\python.exe -X faulthandler -m pytest -ra
.\.venv\Scripts\python.exe -m src.run_discovery_eval "data/Sepsis Cases - Event Log.xes"
```
