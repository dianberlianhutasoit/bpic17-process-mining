# Angka Acuan UAS - BPI Challenge 2012

Angka di dokumen ini dihitung oleh `scripts/uas_reference_bpic2012.py`, terpisah dari
modul aplikasi (`src/`). Gunanya sebagai pembanding: hasil aplikasi untuk setiap soal
harus sama dengan angka di sini. Bila berbeda, cari dulu penyebabnya sebelum diubah.

Data: `data/BPI_Challenge_2012.xes.gz` (4TU.ResearchData), PM4Py 2.7.23.13.

Menjalankan ulang (sekitar 1 menit):

```
.venv/Scripts/python.exe scripts/uas_reference_bpic2012.py data/BPI_Challenge_2012.xes.gz hasil_acuan 120
```

## Aturan hitung

- Urutan event dalam case: timestamp (UTC), bila sama mengikuti urutan di file XES.
- Variant: urutan nama aktivitas (`concept:name`) seluruh event case pada log yang dihitung.
- Filter tingkat event (A1, A2) membuang event; case tanpa event tersisa ikut hilang.
- Filter tingkat case (A3, A4, A6, A7) mempertahankan trace utuh.
- "Bulan" pada A6 memakai tanggal dalam zona waktu asli timestamp (`+01:00` / `+02:00`),
  bukan UTC.
- Persentase dihitung terhadap jumlah case hasil filter, kecuali disebut lain.

## Log asli

| Case | Event | Aktivitas unik | Variant |
|---:|---:|---:|---:|
| 13.087 | 262.200 | 24 | 4.366 |

Lifecycle pada log: COMPLETE 164.506, START 71.376, SCHEDULE 26.318.

## Bagian A

| Soal | Filter | Case | Event | Aktivitas | Variant |
|---|---|---:|---:|---:|---:|
| A1 | hanya event aktivitas berawalan `A_` | 13.087 | 60.849 | 10 | 17 |
| A2 | hanya event lifecycle `complete` | 13.087 | 164.506 | 23 | 4.336 |
| A3 | `case:AMOUNT_REQ` 10000..20000 (inklusif) | 4.370 | 97.740 | 24 | 1.908 |
| A4 | contains `A_APPROVED` | 2.246 | 99.925 | 21 | 2.067 |
| A5 | sublog A: starts with `A_SUBMITTED`, ends with `A_DECLINED` | 7.635 | 26.454 | 6 | 4 |
| A6 | case dimulai November 2011 (zona waktu asli) | 2.940 | 54.772 | 24 | 1.037 |
| A7 | top 5 variant | 5.941 | 26.897 | 6 | 5 |

Jawaban pertanyaan tiap soal:

- **A1.** `A_CANCELLED` muncul pada **2.807 case** (2.807 event; tiap case paling banyak sekali).
  Sublog disimpan sebagai `BPIC2012_A.xes`. Aktivitas yang tersisa: A_ACCEPTED, A_ACTIVATED,
  A_APPROVED, A_CANCELLED, A_DECLINED, A_FINALIZED, A_PARTLYSUBMITTED, A_PREACCEPTED,
  A_REGISTERED, A_SUBMITTED.
- **A2.** Aktivitas yang hilang hanya **`W_Wijzigen contractgegevens`**, karena di log asli
  aktivitas ini hanya punya event `SCHEDULE` (tidak pernah `COMPLETE`).
  Jumlah case tetap 13.087 karena setiap case punya minimal satu event COMPLETE.
- **A3.** `A_APPROVED` ada pada **925 dari 4.370 case = 21,17%** dalam kelompok tersebut
  (7,07% bila dibagi seluruh 13.087 case). Semua nilai AMOUNT_REQ terbaca sebagai angka.
- **A4.** **3 case** berisi `A_APPROVED` tetapi tidak berisi `O_ACCEPTED`:
  **177083, 180310, 198310**.
- **A5.** **1.916 case** berisi `A_PREACCEPTED`.
- **A6.** **666 case** punya event setelah November 2011 (tanggal lokal > 2011-11-30).
  Catatan zona waktu: bila bulan dihitung dengan UTC hasilnya 2.944 case. Selisih 4 case
  (190311, 190314, 190317, 190320) dimulai 1 Desember dini hari waktu lokal, yang di UTC
  masih 30 November. Jawaban yang benar memakai zona waktu asli: **2.940 case**.
- **A7.** Lima variant terbanyak berjumlah 3.429, 1.872, 271, 209, 160 case (variant ke-6:
  134, jadi tidak ada seri di peringkat 5). **Semua 5.941 case (100%) berisi `A_DECLINED`.**
  1. A_SUBMITTED > A_PARTLYSUBMITTED > A_DECLINED
  2. A_SUBMITTED > A_PARTLYSUBMITTED > W_Afhandelen leads (2x) > A_DECLINED > W_Afhandelen leads
  3. A_SUBMITTED > A_PARTLYSUBMITTED > W_Afhandelen leads (4x) > A_DECLINED > W_Afhandelen leads
  4. A_SUBMITTED > A_PARTLYSUBMITTED > W_Afhandelen leads (2x) > A_PREACCEPTED > W_Completeren aanvraag > W_Afhandelen leads > W_Completeren aanvraag > A_DECLINED > W_Completeren aanvraag
  5. A_SUBMITTED > A_PARTLYSUBMITTED > A_PREACCEPTED > W_Completeren aanvraag (2x) > A_DECLINED > W_Completeren aanvraag

## Bagian B (sublog BPIC2012_A, parameter default PM4Py)

| Model | Place | Transisi visible | Transisi silent | Arc | Initial marking | Final marking |
|---|---:|---:|---:|---:|---|---|
| Alpha Miner | 12 | 10 | 0 | 41 | start (1 token) | end (1 token) |
| Heuristics Miner | 12 | 10 | 8 | 39 | source0 (1 token) | sink0 (1 token) |
| Inductive Miner | 13 | 10 | 6 | 36 | source (1 token) | sink (1 token) |

Hubungan `A_APPROVED`, `A_REGISTERED`, `A_ACTIVATED`:

- **Di log:** ketiganya selalu muncul setelah `A_FINALIZED`, dalam enam urutan berbeda
  (paling sering APPROVED > REGISTERED > ACTIVATED, 590 case; REGISTERED > APPROVED >
  ACTIVATED, 532; APPROVED > ACTIVATED > REGISTERED, 465; dst.). Jadi perilaku aslinya paralel.
- **Alpha Miner:** `A_FINALIZED` menaruh token ke tiga place terpisah (AND-split); tiap
  place adalah pilihan antara satu dari ketiga aktivitas, `A_CANCELLED`, atau `A_DECLINED`.
  Ketiganya langsung mengarah ke place `end` tanpa AND-join, sehingga `end` bisa menerima
  lebih dari satu token. Paralel, tetapi strukturnya tidak sound.
- **Heuristics Miner:** satu transisi silent setelah `A_FINALIZED` membagi token ke
  `pre_A_APPROVED`, `pre_A_REGISTERED`, `pre_A_ACTIVATED` (AND-split). Ketiganya juga
  langsung ke `sink0` tanpa AND-join. Paralel, tidak sound.
- **Inductive Miner:** process tree-nya memuat `+(A_APPROVED, A_REGISTERED, A_ACTIVATED)`,
  yaitu blok paralel dengan split dan join silent, sebagai salah satu pilihan akhir bersama
  `A_CANCELLED`, `A_DECLINED`, atau berhenti (tau). Paralel dan sound.

## Bagian C (sublog BPIC2012_A)

Fitness dan precision memakai token-based replay; generalization TBR; simplicity
berbasis arc. Soundness memakai `pm4py.check_soundness` (WOFLAN), batas 120 detik.

| Model | Sound | Fitness | Precision | Generalization | Simplicity |
|---|---|---:|---:|---:|---:|
| Alpha Miner | Tidak | 0,7033 | 1,0000 | 0,9849 | 0,3667 |
| Heuristics Miner | Tidak | 0,8896 | 1,0000 | 0,8880 | 0,6250 |
| Inductive Miner | Ya | 1,0000 | 0,6346 | 0,9763 | 0,6744 |

Tidak ada metrik yang N/A; soundness selesai di bawah 15 detik per model.

Catatan membaca: precision 1,0 pada Alpha dan Heuristics bukan berarti model terbaik.
Precision TBR hanya dihitung dari bagian log yang bisa direplay, dan kedua model ini tidak
fit penuh. Inductive Miner fit sempurna dan sound, dengan precision lebih rendah karena
blok paralel dan pilihan tau mengizinkan perilaku yang tidak ada di log.
