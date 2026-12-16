# Kontrak Filter Engine UAS BPIC2012

Filter engine mendukung A1–A7 melalui `apply_filter(df, spec, *, original_case_count=None)` pada event log XES dengan skema Tahap 2. Aturan ini berlaku untuk dataset apa pun. Kontrak ini memperluas [kontrak Tahap 2](stage2_contract.md).

## Kepemilikan dan integrasi

| Penanggung jawab | Ruang lingkup |
| --- | --- |
| Dian | `src/filter_engine.py`, `src/contracts.py`, `docs/uas_contract.md`, `tests/test_filter_engine.py` |
| Husein | Loader dan statistik, termasuk offset per event dan ranking variant bersama. |
| Nata | Panel filter, AppState, GUI dan alur Case Explorer. GUI menentukan tindakan saat hasil kosong serta tampilan persentase terhadap log awal. |
| Shakila | Ekspor XES dan pengujian independen terhadap dataset BPIC2012. |
| Tio | Discovery dan evaluasi sesuai kontrak Tahap 2. |

Pembagian tanggung jawab dan perilaku filter pada spesifikasi UAS menjadi dasar implementasi. Loader, statistik, dan filter engine memakai kontrak offset dan ranking variant di bawah ini.

## Format spec dan validasi

`spec` berupa dictionary dengan `type` dan parameter berikut. Parameter aktivitas Tahap 2 dan `starts_with` memakai string nonkosong setelah trim dan pencocokan peka kapitalisasi.

| Level | Contoh spec | Aturan |
| --- | --- | --- |
| Case | `{"type": "contains", "activity": "Review"}` | Case memiliki minimal satu event aktivitas tersebut. |
| Case | `{"type": "starts_with", "activity": "Submit"}` | Aktivitas event pertama sama dengan target. |
| Case | `{"type": "ends_with", "activity": "Archive"}` | Aktivitas event terakhir sama dengan target. |
| Case | `{"type": "repeated", "activity": "Review", "min_count": 2, "lifecycle": "complete"}` | Minimal `min_count` event. Nilai ini bilangan bulat positif dan default 2, termasuk saat `None`. `lifecycle` opsional berupa `None` atau string nonkosong yang dicocokkan tanpa membedakan kapitalisasi. |
| Case | `{"type": "same_resource", "activity": "Review", "min_count": 2, "lifecycle": null}` | Aturan `repeated` berlaku untuk minimal satu resource yang sama. Kolom `org:resource` wajib dan placeholder resource kosong diabaikan. |
| Case | `{"type": "eventually", "activity": "Submit", "second_activity": "Archive"}` | Event kedua harus muncul pada posisi yang lebih akhir. Dua event berbeda diperlukan walaupun nama aktivitasnya sama. |
| Event | `{"type": "event_activity", "prefix": "A_"}` | Pencocokan awalan literal. Tepat satu dari `prefix` dan `activities` wajib diberikan. |
| Event | `{"type": "event_activity", "activities": ["Review", "Archive"]}` | Daftar atau tuple nonkosong berisi string nonkosong. Pencocokan nama secara utuh. Kedua mode peka kapitalisasi dan mempertahankan spasi pada nilai yang dibandingkan. |
| Event | `{"type": "event_lifecycle", "values": ["complete"]}` | Daftar atau tuple nonkosong berisi string nonkosong. Kolom `lifecycle:transition` wajib. Pencocokan menggunakan trim dan case folding. Nilai null atau kosong tidak cocok. Output menyimpan nilai asli. |
| Case | `{"type": "case_attribute", "attribute": "case:AMOUNT_REQ", "min": 10000, "max": 20000}` | Kolom `attribute` wajib tersedia. Kedua batas wajib berupa angka hingga atau string numerik hingga, dan `min <= max`. Batas inklusif. |
| Case | `{"type": "case_attribute", "attribute": "case:Region", "values": ["North", "South"]}` | Daftar atau tuple nonkosong berisi skalar yang bisa di-hash, non-null, dengan string nonkosong. Pencocokan nilai memakai kesetaraan skalar pandas. `values` tidak boleh digabung dengan `min` maupun `max`. |
| Case | `{"type": "time_range", "mode": "starts_in", "start": "2011-11-01", "end": "2011-11-30"}` | Mode `starts_in`, `ends_in`, `contained`, atau `intersecting`. Format tanggal `YYYY-MM-DD` dengan `start <= end`. |
| Case | `{"type": "variant_top", "k": 5}` | `k` bilangan bulat positif. Pilih maksimal `k` variant berdasarkan urutan dari fungsi statistik bersama. |

Untuk `case_attribute`, satu nilai non-null yang tersebar pada sebagian baris satu case dianggap nilai case tersebut. Case dengan semua nilai null gagal memenuhi kondisi positif. Mode numerik menyetarakan representasi numerik seperti `10000` dan `"10000.00"`. Nilai non-null yang tidak bisa dibaca sebagai angka hingga gagal memenuhi rentang. Jika satu case memiliki lebih dari satu nilai non-null yang berbeda setelah normalisasi untuk mode tersebut, mesin mengembalikan `ValueError` dengan Case ID. Nilai nonnumerik yang bertentangan dengan nilai numerik juga memicu error ini. Validasi dilakukan pada log aktif sebelum negasi.

## Trace, negasi, dan rantai filter

- Filter case mempertahankan seluruh event dari case yang lolos. Filter event mengambil baris yang cocok dan membuang case yang kehilangan semua event.
- Urutan trace menggunakan timestamp UTC, lalu posisi baris input jika timestamp seri. `filtered_df` mempertahankan urutan baris, index, dan atribut tambahan dari input. Index boleh tidak berurutan atau duplikat.
- Seluruh filter case menerima `negate` boolean. `True` mengambil komplemen terhadap himpunan Case ID pada input saat ini. `False` atau parameter yang absen memakai kondisi positif. Filter event menolak keberadaan `negate`, termasuk `False`.
- Teruskan `filtered_df` dari satu tahap sebagai input tahap berikutnya. Perubahan event dapat mengubah endpoint trace, durasi, dan ranking variant, sehingga urutan penerapan berpengaruh pada hasil.

## Tanggal lokal dan offset asli

Loader menyediakan `time:utc_offset_minutes` per event, yaitu offset asli terhadap UTC dalam menit bulat antara −1439 dan 1439. `0` menyatakan offset UTC yang diketahui. Nilai kosong menandakan offset yang tidak dapat dipastikan. Offset positif ditambahkan ke UTC, misalnya `20:00Z` dengan `+300` menjadi `01:00` pada tanggal berikutnya.

Untuk `.xes` dan `.xes.gz`, loader mencocokkan event XML ke baris PM4Py berdasarkan Case ID, timestamp UTC, aktivitas, lifecycle, dan resource. Urutan event dalam XML menjadi tie-breaker untuk timestamp UTC yang sama. Timestamp tanpa zona, identitas event yang tidak dapat dicocokkan, atau event identik dengan offset yang bertentangan dapat menghasilkan offset kosong dan peringatan pada hasil impor. `has_timezone_offset` menyatakan bahwa seluruh event pada log yang diperiksa memiliki offset. `time_range` menghasilkan `ValueError` jika kolom tidak tersedia atau ada offset kosong, pecahan, atau di luar rentang pada log aktif.

- `starts_in` dan `ends_in` menguji tanggal lokal dari event pertama dan terakhir dalam urutan trace UTC.
- `contained` menguji tanggal lokal setiap event. Kedua batas mencakup tanggalnya secara penuh.
- `intersecting` memakai interval dari tanggal lokal minimum hingga maksimum seluruh event suatu case. Hari di antara keduanya termasuk meski tidak memiliki event. Jika offset berubah, event pertama atau terakhir secara UTC belum tentu menghasilkan tanggal lokal minimum atau maksimum.
- Negasi `contained` lolos bila ada tanggal lokal sebelum `start` atau setelah `end`. Pada BPIC2012, A6 menemukan 2.940 case, 54.772 event, 24 aktivitas, dan 1.037 variant yang dimulai pada November lokal. Hasil negasi `contained` dan pembanding XML untuk event setelah November memilih himpunan 666 Case ID yang sama. Case `190311`, `190314`, `190317`, dan `190320` berada di luar November lokal.

## Ranking variant bersama

`src.overview.compute_variants(df)` menerima log aktif tanpa mutasi. Hasil produksi berisi `variants: list[RankedVariant]`, `tie_breaker: str`, `table: pd.DataFrame`, `total_cases: int`, dan `variant_count: int`. `table` memiliki kolom `rank`, `variant`, `case_count`, dan `case_percentage`.

Setiap entri berisi `variant: tuple[str, ...]`, `case_ids: list[str]`, `rank: int`, `case_count: int`, `case_percentage: float`, dan `variant_label: str`. Setiap Case ID input muncul sekali dalam ranking. Urutan aktivitas memakai timestamp UTC lalu posisi baris input dan mempertahankan pengulangan aktivitas. Input kosong menghasilkan daftar variant kosong.

Ranking diurutkan berdasarkan jumlah case menurun, kemudian tuple aktivitas secara leksikografis menaik saat seri. Engine mengambil paling banyak `k` entri pertama dan mencatat aturan pada `metadata["variant_tie_breaker"]`. Validasi produksi BPIC2012 menghasilkan 4.366 variant pada log asli. Lima variant teratas berfrekuensi 3.429, 1.872, 271, 209, dan 160, dengan total 5.941 case, 26.897 event, dan 6 aktivitas. Seluruh 5.941 case mengandung `A_DECLINED`.

## Return contract dan error handling

`apply_filter()` mempertahankan enam key Tahap 2.

| Key | Isi |
| --- | --- |
| `metadata` | `filter_type`, `parameters`, `denominator_rule`, `denominator_cases`, `input_cases`, `original_case_count`, `order_rule`. `variant_top` juga mengisi `variant_tie_breaker` dari penyedia statistik. |
| `summary` | `input_cases`, `matching_cases`, `filtered_events`, `denominator_cases`, `percentage`, `percentage_of_input`, `percentage_of_original`, `mean_cycle_time_days`, dan `removed_events`. Untuk filter event, `removed_events` adalah jumlah baris input dikurangi jumlah baris output. Untuk filter case, nilainya `0` karena trace yang dipertahankan tetap utuh, walaupun seluruh event dari case lain bisa hilang. |
| `case_ids` | Case ID dalam bentuk string, unik, terurut, dan berasal dari `filtered_df`. |
| `evidence` | Event pendukung dan `evidence_role` sesuai Tahap 2. Evidence dapat kosong untuk negasi atau filter tanpa bukti berbentuk event. |
| `per_case` | Satu baris per case output dengan `case:concept:name`, `event_count`, `first_event`, `last_event`, `cycle_time_days`, `first_activity`, dan `last_activity`, serta kolom bukti Tahap 2 bila relevan. Timestamp memakai UTC dan nama aktivitas mempertahankan nilai aslinya. Statistik dihitung dari trace yang tersedia setelah filtering. |
| `filtered_df` | Baris hasil filter dengan skema input. |

`percentage_of_input` adalah jumlah case output dibagi jumlah case input dikali 100, dibulatkan ke empat desimal, atau `0.0` jika input kosong. `percentage_of_original`, `denominator_cases`, dan `percentage` mengikuti `original_case_count` serta aturan Tahap 2. Nilai `original_case_count`, jika diberikan, adalah bilangan bulat nonnegatif.

Input `df` yang bukan DataFrame atau `spec` yang bukan mapping memicu `TypeError`. Parameter, data wajib, atau dependency filter yang tidak valid memicu `ValueError`. Ini mencakup baris tanpa Case ID. Input valid dengan nol hasil menghasilkan `case_ids == []`, DataFrame kosong dengan skema hasil yang sesuai, `matching_cases == 0`, dan `mean_cycle_time_days is None`. Engine tidak memutasi input.

Untuk GUI, Nata meneruskan log aktif dan `original_case_count` dari AppState. Gunakan `percentage_of_input` untuk persentase dalam kelompok tahap sebelumnya dan `percentage_of_original` untuk persentase terhadap log awal. `case_ids` dapat dipakai untuk navigasi Case Explorer. Untuk ekspor XES, Shakila menggunakan `filtered_df` sebagai sumber baris event, termasuk atribut tambahan dan nilai lifecycle asli. Case yang seluruh event-nya tersaring tidak muncul pada hasil ekspor.

## Contoh A1–A7

Setiap baris dimulai dari input yang disebutkan. Terapkan setiap spec dari kiri ke kanan.

| Soal | Input dan urutan spec |
| --- | --- |
| A1 | BPIC2012 → `{"type": "event_activity", "prefix": "A_"}` → ekspor XES oleh modul Shakila. |
| A2 | BPIC2012 → `{"type": "event_lifecycle", "values": ["complete"]}`. |
| A3 | BPIC2012 → `{"type": "case_attribute", "attribute": "case:AMOUNT_REQ", "min": 10000, "max": 20000}` → `{"type": "contains", "activity": "A_APPROVED"}`. Baca `percentage_of_input` hasil kedua. |
| A4 | BPIC2012 → `{"type": "contains", "activity": "A_APPROVED"}` → `{"type": "contains", "activity": "O_ACCEPTED", "negate": true}` → gunakan `case_ids` di Case Explorer. |
| A5 | BPIC2012_A.xes → `{"type": "starts_with", "activity": "A_SUBMITTED"}` → `{"type": "ends_with", "activity": "A_DECLINED"}` → `{"type": "contains", "activity": "A_PREACCEPTED"}`. |
| A6 | BPIC2012 → `{"type": "time_range", "mode": "starts_in", "start": "2011-11-01", "end": "2011-11-30"}` → `{"type": "time_range", "mode": "contained", "start": "2011-11-01", "end": "2011-11-30", "negate": true}`. |
| A7 | BPIC2012 → `{"type": "variant_top", "k": 5}` → `{"type": "contains", "activity": "A_DECLINED"}`. Baca `percentage_of_input` hasil kedua. |

Contoh dictionary di atas memakai notasi JSON. Pada pemanggilan Python, gunakan `True`, `False`, dan `None` untuk `true`, `false`, dan `null`.
