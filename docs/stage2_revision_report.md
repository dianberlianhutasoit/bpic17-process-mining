# Laporan Revisi Tahap 2

Audit awal pada commit `2406b00` memverifikasi bahwa PR #9–#15 sudah terintegrasi di `stage2/dev`. Audit lanjutan pada `fix/stage2-finalization` menggunakan kedua log penuh dan Graphviz pada Windows.

| Kriteria dari brief | Revisi dan bukti |
| --- | --- |
| Aplikasi general-purpose dengan Statistics, Cases, Discovery, dan Evaluation | `main.py` membuka empat tab tersebut. Statistik dan Cases mengikuti log aktif. Pada jendela Windows, otomatisasi Sepsis menjalankan impor, filter AND, reset, discovery dan evaluasi kedua algoritma, ekspor CSV, dan clear. |
| Reproduksi hasil Tahap 1 di Tahap 2 | Regresi memakai BPIC 2017 lokal. Setiap kondisi independen membaca log asli. Hasil dan prosedur ada di [laporan pengujian](stage2_test_report.md). |
| Ulangi eksperimen full Sepsis | Pencarian fixture menerima XES dan XES.GZ. Struktur model dan metrik kualitas cocok dengan acuan. Inductive mencapai timeout WOFLAN 60 detik dan alasan N/A muncul pada Evaluation. |
| Selidiki abort dengan Graphviz aktif | Reproduksi menunjukkan abort ketika garbage collection di thread lain membebaskan viewer yang sudah ditutup. `_ZoomView` kini mereferensikan viewer secara lemah, dengan kepemilikan view tetap di Qt. Reproduksi yang sama selesai 100 siklus, dan test baru memeriksa pelepasan viewer ketika referensi terakhir dihapus. |
| Siapkan perekaman | [Alur demo](stage2_demo_flow.md) membagi urutan layar dan hasil yang ditunjukkan untuk lima anggota. |

Sumber kriteria adalah brief audit yang diberikan. Kutipan feedback dosen belum tersedia di workspace. Uji melalui jendela Windows menggunakan otomasi Qt dan pemilihan path yang disimulasikan. Latihan dengan dialog asli dan pengaturan rekaman masih menjadi pengecekan operator.

Pengujian ulang setelah perbaikan selesai dengan 381 passed, tanpa skip atau kegagalan. Alur Sepsis melalui jendela Windows juga selesai setelah perbaikan viewer.
