# Laporan Revisi Tahap 2

Tanggal: 6 Desember 2026. Branch kerja: `fix/stage2-finalization`, basis commit `940c036` (`origin/stage2/dev`).

## Feedback dan kriteria yang tersedia

Brief final audit meminta aplikasi general-purpose, integrasi semua modul sesuai kontrak, regresi pada BPIC 2017 dan Sepsis, stabilitas worker, export, kesiapan GUI, serta dokumentasi yang mencerminkan Tahap 2. Tidak ada kutipan atau dokumen feedback dosen terpisah di workspace; bagian ini mencatat kriteria pada brief sebagai feedback/kebutuhan yang tersedia dan tidak mengarang komentar dosen.

## Perubahan yang dilakukan

- Memverifikasi repository; fast-forward lokal `stage2/dev` ke `origin/stage2/dev` (`940c036`) karena branch lokal berada 20 commit di belakang dan tidak divergen.
- Membuat branch `fix/stage2-finalization` untuk audit. Tidak mengubah `main`, tidak melakukan force reset/push, dan tidak mengubah assertion. Memperbaiki daftar kandidat path BPIC17 pada `tests/test_stage2_regression.py` agar file XES lokal tanpa `.gz` ikut diuji.
- Memeriksa integrasi GUI Tahap 2 dan memperbarui README agar menjelaskan Statistics, Cases, Discovery, Evaluation, filter general-purpose, export, instalasi Graphviz, sumber dataset, alur, eksperimen dan keterbatasan.
- Memperbarui laporan test berdasarkan suite terbaru dan memisahkan hasil otomatis, validasi BPIC17 langsung, dan pekerjaan manual yang tersisa.
- Menambahkan alur demo berdasarkan tab/action yang nyata di `src/main_window.py`.

## Bukti pengujian ulang

- Full pytest setelah perbaikan path: 332 passed, 48 skipped, 0 failed, 0 errors. Skip yang terkait lingkungan/aset: Graphviz `dot` tidak tersedia; Sepsis tidak ada; tes full dataset memerlukan env flag. Lihat `stage2_test_report.md`.
- Regresi BPIC17 full setelah perbaikan path: 8 passed, mencakup overview, enam filter, dan export.
- BPIC17 loader penuh: test otomatis lulus dengan 31.509 case, 1.202.267 event, mean 21,8996 hari.
- Filter Tahap 2 pada file BPIC17 lokal otomatis lulus: 17.228 Accepted / 18,1343 hari; 3.720 Refused / 16,8775 hari; 4.436 Cancelled-last / 23,5104 hari; repeated fraud 13; same-resource fraud 3; eventually Cancelled->Accepted 902 / 2,8627%. Export Accepted juga diverifikasi dalam test dan validasi baca-balik.
- Sepsis tidak dapat diuji ulang karena dataset tidak tersedia lokal. Hasil historis dokumentasi bukan bukti run audit ini.
- `test_set_rendered_uses_worker_output` tidak gagal: ia ter-skip di marker Graphviz. Sebab abort lama belum terbukti.

## Keputusan dan item tersisa

Belum ada perbaikan fungsional baru. README dan test report menyatakan keterbatasan yang teramati. Sebelum menyatakan siap take video, pasang Graphviz, lakukan smoke test visual pada desktop, dan ulangi Sepsis jika dataset dapat disediakan. Review branch ini lalu minta persetujuan koordinator untuk merge; tidak ada merge ke `main` pada audit ini.
