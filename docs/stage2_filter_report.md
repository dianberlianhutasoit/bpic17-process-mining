# Stage 2 Filter Engine & Integration Report

## 1. Ringkasan Revisi Tahap 1 → Tahap 2

Pada Tahap 1, analisis proses dilakukan secara spesifik terhadap Exercise 11.7 (A–E), 11.15, 11.18, dan 11.22 menggunakan nama aktivitas yang tertanam (*hard-coded*) untuk dataset BPIC 2017 (`O_Accepted`, `O_Refused`, `O_Cancelled`, `W_Assess potential fraud`).

Pada Tahap 2, aplikasi dikembangkan menjadi **general-purpose process mining tool** menyerupai Disco. Seluruh analisis Tahap 1 tetap dapat direproduksi secara penuh melalui **satu antarmuka filter generik** (`apply_filter(df, spec)`) pada `src/filter_engine.py` tanpa *hard-code* nama aktivitas, nama dataset, atau nilai benchmark.

---

## 2. Daftar File Baru dan File yang Diubah

### Branch `stage2/dev` (Fondasi Kontrak & Fixture Bersama)
- `docs/stage2_contract.md` — Kontrak integrasi resmi Tahap 2 untuk seluruh anggota kelompok.
- `src/contracts.py` — Definisi `TypedDict` dan `AppState` ringan untuk kontrak bersama.
- `tests/fixtures/__init__.py` — Ekspor helper fixture sintetis.
- `tests/fixtures/synthetic_logs.py` — Generator event log sintetis deterministik (`build_synthetic_event_log`, `build_empty_event_log`).
- `tests/fixtures/synthetic_sample.xes` — Sampel XES kecil untuk pengujian loader & GUI tanpa BPIC 2017.
- `tests/fixtures/README.md` — Dokumentasi penggunaan fixture bersama.
- `tests/conftest.py` — Pytest fixtures (`synthetic_df`, `empty_df`, `synthetic_xes_path`).

### Branch `feat/stage2-filters` (Implementasi Filter Engine & Dokumentasi)
- `src/filter_engine.py` — Implementasi `apply_filter(df, spec, *, original_case_count=None)`.
- `tests/test_filter_engine.py` — 34 unit test yang mencakup seluruh skenario kontrak & edge case.
- `docs/stage2_filter_report.md` — Laporan implementasi, hasil pengujian, dan panduan integrasi.

> Modul lama (`src/analysis_117.py`, `src/advanced_analysis.py`, `src/data_loader.py`, `src/overview.py`, `src/main_window.py`, `src/workers.py`, `src/case_explorer.py`, `src/exporter.py`) tidak dimodifikasi.

---

## 3. Penjelasan Interface `apply_filter`

```python
from src.filter_engine import apply_filter

result = apply_filter(
    df,
    spec,
    original_case_count=None,  # opsional: jumlah case pada original_df saat filter berantai
)
```

### Contoh Penggunaan Lima Filter

1. **Contains Activity**
```python
res = apply_filter(df, {"type": "contains", "activity": "Review"})
```

2. **Ends With Activity**
```python
res = apply_filter(df, {"type": "ends_with", "activity": "Archive"})
```

3. **Repeated Activity** (`lifecycle=None` untuk semua lifecycle)
```python
res = apply_filter(
    df,
    {"type": "repeated", "activity": "Audit", "min_count": 2, "lifecycle": "complete"},
)
```

4. **Repeated Activity by Same Resource**
```python
res = apply_filter(
    df,
    {"type": "same_resource", "activity": "Review", "min_count": 2, "lifecycle": "complete"},
)
```

5. **Eventually Follows**
```python
res = apply_filter(
    df,
    {"type": "eventually", "activity": "Submit", "second_activity": "Approve"},
)
```

### Struktur Hasil (`dict` 6-key)
- `metadata`: `filter_type`, `parameters`, `denominator_rule`, `denominator_cases`, `input_cases`, `original_case_count`, `order_rule`.
- `summary`: `input_cases`, `matching_cases`, `filtered_events`, `denominator_cases`, `percentage`, `percentage_of_input`, `percentage_of_original`, `mean_cycle_time_days`.
- `case_ids`: `list[str]` unik terurut.
- `evidence`: `pd.DataFrame` berisi event pembuktian beserta kolom `evidence_role`.
- `per_case`: `pd.DataFrame` berisi `case:concept:name`, `event_count`, `first_event`, `last_event`, `cycle_time_days` (dihitung dari **trace utuh** matching case).
- `filtered_df`: `pd.DataFrame` berisi seluruh event dari `case_ids` yang lolos filter (siap diteruskan ke filter berikutnya / statistics / discovery).

---

## 4. Hasil Unit Test Aktual

- **Filter Engine (`tests/test_filter_engine.py`):** **34 passed, 0 failed** (`0.55s`) mencakup 26+ kondisi wajib (contains, ends_with, repeated dengan/tanpa lifecycle, same_resource termasuk pengabaian placeholder resource, eventually follows termasuk urutan terbalik/non-adjacent/same-activity, identical timestamp tie-breaker, non-mutating input, empty DataFrame, missing required/optional columns, invalid params, chained AND, dan denominator).
- **Regression Suite Lengkap (`pytest -v`):** Seluruh unit test lama dan baru dijalankan untuk memastikan tidak ada regresi pada modul Tahap 1.

---

## 5. Hasil Full Dataset Regression Test (BPIC 2017)

Dataset `data/BPI_Challenge_2017.xes` (`31.509` case, `1.202.267` event) diimpor satu kali menggunakan `load_xes` (`91.57s`), lalu diuji dengan `compute_overview` dan `apply_filter`:

| Benchmark | Spesifikasi Filter | Expected | Actual | Waktu | Status |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **11.7 A** | Overview total cases | `31.509` case | `31.509` case | — | **MATCH** |
| **11.7 B** | Overview mean cycle time | `21.8996` hari | `21.8996` hari | — | **MATCH** |
| **11.7 C** | `contains` `O_Accepted` | `17.228` case, `18.1343` hari | `17.228` case, `18.1343` hari | `3.658s` | **MATCH** |
| **11.7 D** | `contains` `O_Refused` | `3.720` case, `16.8775` hari | `3.720` case, `16.8775` hari | `2.954s` | **MATCH** |
| **11.7 E** | `ends_with` `O_Cancelled` | `4.436` case, `23.5104` hari | `4.436` case, `23.5104` hari | `4.337s` | **MATCH** |
| **11.15** | `repeated` `W_Assess potential fraud`, `min_count=2`, `complete` | `13` case | `13` case | `4.476s` | **MATCH** |
| **11.18** | `same_resource` `W_Assess potential fraud`, `min_count=2`, `complete` | `3` case | `3` case | `3.985s` | **MATCH** |
| **11.22** | `eventually` `O_Cancelled` → `O_Accepted` | `902` case (`~2.8627%`) | `902` case (`2.8627%`) | `4.920s` | **MATCH** |

---

## 6. Temuan & Keterbatasan

1. **Kolom opsional `org:resource` & `lifecycle:transition`:** Filter `same_resource` dan `repeated` (dengan `lifecycle != None`) secara sengaja melempar `ValueError` informatif apabila kolom terkait tidak ada di dataset, agar tidak menghasilkan angka palsu secara diam-diam. GUI perlu menonaktifkan/memberi peringatan pada opsi filter tersebut jika atribut opsional tidak tersedia.
2. **Kecepatan impor XES:** Impor awal `BPI_Challenge_2017.xes` membutuhkan ~91 detik menggunakan fallback `rustxes` karena package opsional `r4pm` belum terpasang; setelah menjadi `DataFrame`, setiap operasi `apply_filter` hanya membutuhkan `~3–5` detik.

---

## 7. Panduan Integrasi untuk Anggota Kelompok

### Untuk Kak Nata (GUI, State & Workers)
```python
from src.filter_engine import apply_filter

# Saat filter diterapkan berantai (AND) dari original_df:
original_total = state.original_df["case:concept:name"].nunique()
current_df = state.original_df
last_result = None

for spec in state.filter_specs:
    last_result = apply_filter(
        current_df,
        spec,
        original_case_count=original_total,
    )
    current_df = last_result["filtered_df"]

state.active_df = current_df
state.revision_id += 1
# Gunakan last_result["summary"], last_result["case_ids"], last_result["evidence"] untuk UI
```
- Jika `state.filter_specs` kosong (Reset), kembalikan `state.active_df = state.original_df` dan increment `state.revision_id`.

### Untuk Husein (Loader & Statistics)
- `build_statistics(state.active_df)` cukup memproses `DataFrame` hasil `filtered_df` tanpa perlu tahu jenis filter yang diterapkan.
- Gunakan `tests/fixtures/synthetic_sample.xes` dan `tests/conftest.py` (`synthetic_df`, `empty_df`) untuk unit test Statistics.

### Untuk Kak Shakila (Case Explorer, Petri Net Viewer & Export)
- Daftar case dan trace detail di Case Explorer dapat membaca `state.active_df` (seluruh event dari matching cases sudah dipertahankan) dan menyoroti baris yang ada di `last_result["evidence"]`.
- Export hasil filter dapat menggunakan `last_result["filtered_df"]`, `last_result["per_case"]`, dan `last_result["evidence"]`.
