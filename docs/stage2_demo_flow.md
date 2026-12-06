# Alur Demo Tahap 2 untuk Lima Anggota

Jalankan `.\.venv\Scripts\python.exe main.py` dari root repo. Siapkan BPIC17 dan Sepsis di `data/`, folder keluaran yang dapat ditulis, serta Graphviz pada PATH terminal yang dipakai untuk membuka aplikasi. Gunakan `dot -V` sebelum merekam.

| Anggota | Langkah di aplikasi | Hasil untuk ditunjukkan |
| --- | --- | --- |
| 1 | Kenalkan empat tab. Klik **Import**, buka BPIC17, lalu buka **Statistics**. | 31.509 case, 1.202.267 event, mean 21,8996 hari. Tunjukkan pilihan aktivitas yang dibaca dari file. |
| 2 | Di dock **Filter**, pilih **Mengandung aktivitas** dan `O_Accepted`, lalu klik **Terapkan filter**. Tambahkan **Eventually follows** dari `O_Cancelled` ke `O_Accepted`. Buka **Cases**, cari Case ID, dan pilih satu trace. Ekspor hasil filter terakhir sebelum **Reset filter**. | Filter pertama menghasilkan 17.228 case dan mean 18,1343 hari. Setelah filter kedua, 902 case (2,8627% dari log asli) mempertahankan trace utuh. Reset mengembalikan 31.509 case. |
| 3 | Klik **Import** dan buka Sepsis. Tinjau **Statistics** dan pilihan di dock **Filter**. Di **Discovery**, pilih **Alpha Miner**, klik **Jalankan discovery** dan tunggu viewer. | 1.050 case, 15.214 event, 16 aktivitas, mean 28,4691 hari. Kolom resource tidak tersedia. Alpha menghasilkan 6 place, 16 transisi dan 34 arc. Tunjukkan marking awal dan akhir. |
| 4 | Pada **Evaluation**, klik **Jalankan evaluasi model aktif** untuk Alpha. Kembali ke **Discovery**, pilih **Inductive Miner** dengan noise threshold 0,0 lalu jalankan discovery. Evaluasi lagi pada log Sepsis yang sama. | Alpha Not Sound. Inductive memiliki 39 place, 50 transisi (34 silent) dan 116 arc. Jelaskan N/A bila WOFLAN mencapai batas 60 detik. |
| 5 | Pada viewer Inductive, klik **Perbesar (+)**, **Perkecil (-)**, dan **Pas ke layar**. Gunakan **Ekspor gambar (PNG/SVG)...** untuk kedua format. Gunakan menu **Export** untuk statistik log aktif dan buka file hasilnya. | PNG dan SVG dapat dibuka. CSV memuat statistik untuk log aktif. Terapkan satu filter untuk menunjukkan model dan evaluasi dihapus saat log berubah. |

Jaga Sepsis dalam kondisi tanpa filter saat menjalankan kedua eksperimen agar metrik dapat dibandingkan. BPIC17 dapat memerlukan beberapa menit untuk impor. Sisipkan potongan setelah proses selesai bila perlu menjaga durasi video. Saat latihan, cek keterbacaan label, dialog simpan, dan respons aplikasi sambil merekam.
