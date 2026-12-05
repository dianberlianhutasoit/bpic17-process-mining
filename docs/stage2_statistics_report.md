# Stage 2 — General-Purpose Loader, Dynamic Statistics & `StatisticsPanel`

Dokumen ini merangkum hasil audit loader XES general-purpose (`src/data_loader.py`), spesifikasi dan hasil aktual fungsi statistik dinamis (`build_statistics` pada `src/overview.py`), cara pemasangan widget `StatisticsPanel` (`src/statistics_panel.py`) ke `MainWindow`, serta hasil pengujian pada **Sepsis Cases Event Log** dan regresi **BPIC 2017**.

---

## 1. Cara Pemasangan `StatisticsPanel` untuk GUI (`MainWindow` — Kak Nata)

`StatisticsPanel` dirancang mandiri (tidak melakukan komputasi berat di main thread) dan langsung menerima hasil `build_statistics(active_df)`:

```python
from src.data_loader import load_xes
from src.overview import build_statistics
from src.statistics_panel import StatisticsPanel
from src import exporter

# 1. Pasang panel pada tab utama "Statistics"
self.statistics_panel = StatisticsPanel(self)
self.statistics_panel.open_case_requested.connect(self.open_case_in_explorer)
self.tabs.addTab(self.statistics_panel, "Statistics")

# 2. Saat impor XES berhasil (di worker -> main thread):
#    state.original_df = loaded.dataframe
#    state.active_df = loaded.dataframe
stats = build_statistics(state.active_df)   # hitung di worker thread untuk log besar
self.statistics_panel.set_statistics(
    stats,
    dataset_name=loaded.file_name,
    filter_description=exporter.describe_filters(state.filter_specs),
)

# 3. Saat filter diterapkan atau Reset Filter ditekan:
stats = build_statistics(state.active_df)
self.statistics_panel.set_statistics(
    stats,
    dataset_name=loaded.file_name,
    filter_description=exporter.describe_filters(state.filter_specs),
)

# 4. Saat belum ada dataset / sebelum membersihkan state:
self.statistics_panel.clear()
```

> **Kontrak minimal**: Pemanggilan cukup `panel.set_statistics(result)` dan `panel.clear()`. Argumen keyword `dataset_name` dan `filter_description` bersifat opsional untuk memperkaya banner status di bagian atas panel.

---

## 2. Ringkasan Audit Loader (`src/data_loader.py`) & `build_statistics(df)`

1. **General-Purpose XES Loader (`F08`)**:
   - Mendukung `.xes` dan `.xes.gz` melalui `pm4py.read_xes()`.
   - Hanya `case:concept:name`, `concept:name`, dan `time:timestamp` yang bersifat **wajib**.
   - `lifecycle:transition` dan `org:resource` bersifat **opsional**; ketiadaannya dilaporkan secara informatif melalui `loaded.warnings` dan `loaded.attributes` tanpa menyebut nomor soal BPIC17.
   - Validasi eksplisit untuk nilai kosong/spasi pada Case ID & Activity, serta timestamp tidak valid.
   - Event di dalam setiap case diurutkan secara kronologis berdasarkan `time:timestamp` (UTC) dengan posisi baris asli XES sebagai *tie-breaker* deterministik (`mergesort`).
   - `validate_event_log()` dan `build_statistics()` **tidak pernah memutasi DataFrame input** secara *in-place*.
2. **Kontrak `build_statistics(df)` (`StatisticsResult` di `src/contracts.py`)**:
   - `summary`: `total_cases`, `total_events`, `unique_activities`, `unique_resources` (`None` bila kolom `org:resource` tidak tersedia), `start_timestamp`, `end_timestamp`, `log_span_days`, `mean_cycle_time_days`, `median_cycle_time_days`, `min_cycle_time_days`, `max_cycle_time_days`, `std_cycle_time_days`, `mean_events_per_case`, serta flag ketersediaan atribut.
   - `activities` (`pd.DataFrame`): seluruh aktivitas dibentuk dinamis melalui `groupby` vektorisasi tanpa loop per case (`concept:name`, `event_count`, `event_percentage`, `case_count`, `case_percentage`, `mean_cycle_time_days` dari trace utuh case terkait).
   - `resources` (`pd.DataFrame`): statistik per `org:resource` valid (mengecualikan nilai kosong/placeholder `UNKNOWN`/`null`/`nan`), atau DataFrame kosong ber-schema valid jika `org:resource` tidak tersedia.
   - `per_case` (`pd.DataFrame`): `case:concept:name`, `event_count`, `first_event`, `last_event`, `cycle_time_days`, `first_activity`, `last_activity`.
   - Jika hasil filter menghasilkan `0` case (DataFrame kosong ber-schema valid), fungsi mengembalikan hasil kosong yang valid (`mean_cycle_time_days = None` → tampil `N/A` di UI, bukan `0` dan bukan exception).
   - Kompatibilitas mundur penuh: `compute_overview()` Tahap 1 tetap dipertahankan untuk seluruh tes regresi lama dan terintegrasi langsung dengan `exporter.export_statistics_csv()`.

---

## 3. Hasil Aktual Impor & Statistik **Sepsis Cases Event Log**

- **Berkas**: `Sepsis Cases - Event Log.xes.gz` (`202.508` byte / `0,19 MB`, MD5 `b5671166ac71eb20680d3c74616c43d2`)
- **Sumber**: 4TU.ResearchData — Dataset `12707639`
- **Lingkungan Uji**: Python `3.14.7`, `pm4py==2.7.23.13`, `pandas==3.1.1`, `PySide6==6.12.0`
- **Status Impor**: `loaded_with_warnings`
  - Peringatan non-fatal: `"Atribut opsional 'org:resource' tidak ditemukan. Statistik resource dan filter berbasis resource tidak tersedia."` *(Sepsis mencatat departemen pelaksana di kolom `org:group` dengan 26 grup unik, bukan `org:resource`).*

### A. Ringkasan Statistik Sepsis (`summary`)

| Metrik | Nilai Aktual | Satuan |
| :--- | :--- | :--- |
| **Total Cases** | **1.050** | case |
| **Total Events** | **15.214** | event |
| **Unique Activities** | **16** | aktivitas |
| **Unique Resources (`org:resource`)** | **N/A (`None`)** — kolom tidak tersedia (`org:group` = 26 nilai unik) | resource |
| **Lifecycle Transitions (`lifecycle:transition`)** | **1** (`complete` = 15.214 event / 100,00%) | lifecycle |
| **Start Timestamp (UTC)** | `2013-11-07 07:18:29+00:00` | timestamp |
| **End Timestamp (UTC)** | `2015-06-05 10:25:11+00:00` | timestamp |
| **Log Time Span** | **575,1297** | hari |
| **Mean Cycle Time** | **28,4691** | hari |
| **Median Cycle Time** | **5,3434** | hari |
| **Min / Max Cycle Time** | **0,0014** / **422,3239** | hari |
| **Std Dev Cycle Time** | **60,5371** | hari |
| **Events per Case (Mean / Min / Max)** | **14,4895** / **3** / **185** | event/case |

### B. Statistik Dinamis Seluruh 16 Aktivitas Sepsis (`activities`)

| No | `concept:name` | Event Count | Event (%) | Distinct Case Count | Case (%) | Mean Cycle Time Case Terkait (Hari) |
| ---: | :--- | ---: | ---: | ---: | ---: | ---: |
| 1 | `Leucocytes` | 3.383 | 22,2361% | 1.012 | 96,3810% | 29,5214 |
| 2 | `CRP` | 3.262 | 21,4408% | 1.007 | 95,9048% | 29,5433 |
| 3 | `LacticAcid` | 1.466 | 9,6359% | 860 | 81,9048% | 32,1659 |
| 4 | `Admission NC` | 1.182 | 7,7692% | 800 | 76,1905% | 37,2766 |
| 5 | `ER Triage` | 1.053 | 6,9213% | 1.050 | 100,0000% | 28,4691 |
| 6 | `ER Registration` | 1.050 | 6,9015% | 1.050 | 100,0000% | 28,4691 |
| 7 | `ER Sepsis Triage` | 1.049 | 6,8950% | 1.049 | 99,9048% | 28,4761 |
| 8 | `IV Antibiotics` | 823 | 5,4095% | 823 | 78,3810% | 32,2515 |
| 9 | `IV Liquid` | 753 | 4,9494% | 753 | 71,7143% | 32,7155 |
| 10 | `Release A` | 671 | 4,4104% | 671 | 63,9048% | 40,9090 |
| 11 | `Return ER` | 294 | 1,9324% | 294 | 28,0000% | 88,9545 |
| 12 | `Admission IC` | 117 | 0,7690% | 110 | 10,4762% | 51,7910 |
| 13 | `Release B` | 56 | 0,3681% | 56 | 5,3333% | 7,0545 |
| 14 | `Release C` | 25 | 0,1643% | 25 | 2,3810% | 34,1474 |
| 15 | `Release D` | 24 | 0,1577% | 24 | 2,2857% | 38,8787 |
| 16 | `Release E` | 6 | 0,0394% | 6 | 0,5714% | 37,3155 |

*(Terlihat jelas pola klinisnya: 294 pasien yang mengalami `Return ER` memiliki rata-rata cycle time `88,9545` hari karena menghitung rentang kunjungan awal hingga kembali ke IGD beberapa bulan kemudian.)*

### C. Struktur 32 Atribut pada Berkas XES Sepsis

- **Atribut Case (1 kolom)**: `case:concept:name` (`1.050` unik, `0%` missing).
- **Atribut Event Inti (4 kolom, `0%` missing pada seluruh `15.214` event)**:
  `concept:name` (`16` unik), `time:timestamp` (`9.469` unik), `lifecycle:transition` (`1` unik: `complete`), `org:group` (`26` unik).
- **Atribut Klinis & Laboratorium Event (27 kolom)**:
  - Hasil lab numerik: `Leucocytes` (`3.361` non-null / `77,91%` missing), `CRP` (`3.123` non-null / `79,47%` missing), `LacticAcid` (`1.454` non-null / `90,44%` missing).
  - Atribut triase/diagnostik saat `ER Registration` (`1.050` non-null / `93,10%` missing, 1× per pasien): `Age`, `InfectionSuspected`, `DiagnosticBlood`, `DisfuncOrg`, `SIRSCritTachypnea`, `Hypotensie`, `SIRSCritHeartRate`, `Infusion`, `DiagnosticArtAstrup`, `DiagnosticIC`, `DiagnosticSputum`, `DiagnosticLiquor`, `DiagnosticOther`, `SIRSCriteria2OrMore`, `DiagnosticXthorax`, `SIRSCritTemperature`, `DiagnosticUrinaryCulture`, `SIRSCritLeucos`, `Oligurie`, `DiagnosticLacticAcid`, `Hypoxie`, `DiagnosticUrinarySediment`, `DiagnosticECG`, serta `Diagnose` (`797` non-null / `94,76%` missing).

---

## 4. Verifikasi Regresi **BPIC 2017** dengan `build_statistics`

| Metrik / Pemeriksaan | Hasil `build_statistics(bpic17_df)` | Baseline Tahap 1 | Status |
| :--- | :--- | :--- | :--- |
| Total Cases / Events | `31.509` / `1.202.267` | `31.509` / `1.202.267` | Cocok persis |
| Unique Activities / Resources | `26` / `149` | `26` / `149` | Cocok persis |
| Mean Cycle Time (semua case) | `21,8996` hari | `21,8996` hari | Cocok persis |
| Baris `O_Accepted` di `activities` | `case_count = 17.228`, `mean = 18,1343` hari | 11.7 C: `17.228`, `18,1343` hari | Cocok persis |
| Baris `O_Refused` di `activities` | `case_count = 3.720`, `mean = 16,8775` hari | 11.7 D: `3.720`, `16,8775` hari | Cocok persis |

---

## 5. Screenshot Panel (`StatisticsPanel`)

Tangkapan tampilan langsung widget `StatisticsPanel` tersimpan di:
- **Sepsis Cases Event Log**: [`docs/screenshots/stage2_statistics_sepsis.png`](screenshots/stage2_statistics_sepsis.png)
- **BPIC 2017 (Regresi)**: [`docs/screenshots/stage2_statistics_bpic17.png`](screenshots/stage2_statistics_bpic17.png)
