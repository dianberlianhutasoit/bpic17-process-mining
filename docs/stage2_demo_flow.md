# Alur Demo Tahap 2

Disusun dari GUI aktual `src/main_window.py`; langkah ini adalah naskah, bukan klaim bahwa GUI telah dijalankan manual dalam audit ini.

## Persiapan

- Siapkan file XES yang ingin didemonstrasikan. Untuk regresi BPIC17 gunakan `BPI_Challenge_2017.xes`.
- Pastikan Graphviz terpasang dan `where.exe dot` berhasil agar visual Petri net serta PNG/SVG dapat didemonstrasikan.
- Tutup aplikasi berat; impor BPIC17 dan evaluasi soundness dapat memakan waktu.

## Urutan perekaman

1. **Pembukaan dan Import** — tampilkan judul `Process Mining Analyzer - Tahap 2`, pilih **Import**, buka file, tunggu worker selesai dan progress/status kembali siap.
2. **Statistics** — tunjukkan jumlah case/event, aktivitas dinamis, statistik resource bila tersedia, mean/median cycle time, dan aktivitas per case. Jelaskan bahwa atribut resource dapat tidak tersedia pada dataset tertentu.
3. **Filter generik** — buka dock filter, pilih aktivitas dari pilihan dinamis log. Tunjukkan salah satu kondisi `contains` atau `ends with`, lalu terapkan. Tampilkan jumlah lolos dan denominator original.
4. **Rantai dan reset** — tambahkan filter kedua untuk memperlihatkan AND dan trace utuh; pilih **Reset filter** dan pastikan statistik kembali ke original log.
5. **Cases** — buka tab **Cases**, cari Case ID dan buka trace dari log aktif. Tunjukkan bahwa daftar mengikuti filter dan kembali penuh setelah reset.
6. **Discovery** — pilih Alpha Miner, jalankan discovery pada log aktif; tunjukkan marking awal/akhir, label aktivitas, zoom dan fit. Ulangi dengan Inductive Miner jika waktu memadai untuk menunjukkan pergantian model.
7. **Evaluation** — buka tab **Evaluation** dan tunjukkan metrik. Jika soundness N/A, baca penyebab timeout yang ditampilkan; jangan menggantinya dengan nol.
8. **Export** — gunakan menu **Export** untuk menyimpan CSV statistik log aktif dan hasil filter terakhir. Buka salah satu file untuk menunjukkan isi hasil.
9. **Penutup** — ringkas bahwa dataset/model/filter bekerja lewat alur general-purpose dan seluruh trace tetap dipertahankan.

## Demonstrasi regresi BPIC17 opsional

Pada log penuh, gunakan `contains O_Accepted` (17.228 case), lalu `ends with O_Cancelled` untuk memperlihatkan chain; reset. Filter lain yang dapat ditunjukkan: `contains O_Refused` (3.720), `ends with O_Cancelled` (4.436), repeated fraud complete (13), same resource fraud complete (3), dan eventually `O_Cancelled` -> `O_Accepted` (902 / 2,8627%). Angka ini adalah regression target; konfirmasi di layar dengan run aktual sebelum menyebutnya sebagai hasil demo.

## Batasan yang harus diperhatikan

- Jika `dot` belum tersedia, jangan menjanjikan visual Petri net atau ekspor gambar; viewer memerlukan Graphviz.
- Jangan menyebut Sepsis telah direproduksi dalam sesi demo kecuali dataset dan run aktual tersedia.
- GUI automated tests berjalan offscreen. Lakukan pengecekan responsivitas, interaksi file dialog, zoom/fit dan ekspor pada desktop sebelum rekam.
