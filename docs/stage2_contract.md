# Stage 2 Integration Contract — General-Purpose Process Mining

Dokumen ini merupakan kontrak integrasi resmi untuk pengembangan **Tahap 2** pada repository `bpic17-process-mining` (aplikasi desktop Process Mining general-purpose). Seluruh modul analisis, discovery, evaluasi, visualisasi, dan GUI wajib mematuhi kontrak struktur data dan invarian di bawah ini agar dapat diintegrasikan secara paralel tanpa menebak nama field.

---

## 1. Standar Schema Event Log (`pandas.DataFrame`)

Seluruh fungsi domain menerima `pandas.DataFrame` dengan nama kolom XES standar berikut (tersedia juga sebagai konstanta di `src/constants.py`):

| Kolom | Sifat | Tipe / Format | Keterangan |
| :--- | :--- | :--- | :--- |
| `case:concept:name` | **Wajib** | `str` / dapat dikonversi ke `str` | Identitas unik case (trace) |
| `concept:name` | **Wajib** | `str` | Nama aktivitas event |
| `time:timestamp` | **Wajib** | `datetime64` / ISO-8601 `str` (UTC-aware/naive) | Waktu terjadinya event |
| `lifecycle:transition` | **Opsional** | `str` (mis. `start`, `complete`) | Status siklus hidup event |
| `org:resource` | **Opsional** | `str` / nullable | Pelaksana event (resource) |

---

## 2. Invarian & Aturan Kontrak Sistem (11 Aturan Wajib)

1. **Original log tidak boleh dimutasi:** Fungsi analisis, filter, statistik, discovery, maupun evaluasi tidak boleh mengubah isi/urutan `original_df` secara *in-place*.
2. **Filter bersifat case-level:** Keputusan lolos/tidaknya sebuah filter dievaluasi per `case:concept:name`.
3. **Seluruh event dari case yang lolos harus dipertahankan:** `filtered_df` memuat seluruh trace utuh (semua event dari awal hingga akhir) milik `case_ids` yang lolos filter, bukan hanya event evidence.
4. **Filter dapat diterapkan secara berurutan sebagai AND:** Output `result["filtered_df"]` dari satu pemanggilan `apply_filter` dapat langsung diteruskan sebagai input `df` ke pemanggilan `apply_filter` berikutnya untuk membentuk komposisi filter `AND`.
5. **Reset filter mengembalikan original log:** Mengosongkan `filter_specs` pada state aplikasi harus mengembalikan `active_df` ke `original_df` dan mereset hasil model/evaluasi yang bergantung pada snapshot tersebut.
6. **Stale result prevention:** Dataset dan model lama tidak boleh menghasilkan hasil usang setelah state berubah; background worker wajib memverifikasi `revision_id` sebelum menerapkan hasil ke UI.
7. **Snapshot konsisten untuk Discovery & Evaluation:** `discover_model` dan `evaluate_model` harus dijalankan pada snapshot `active_df` (dan `revision_id`) yang sama.
8. **Lifecycle & Resource bersifat opsional:** Modul wajib tetap berjalan pada dataset tanpa kolom `lifecycle:transition` atau `org:resource`, kecuali ketika fitur/filter spesifik memang mensyaratkannya (mis. filter `same_resource` membutuhkan `org:resource`; filter `repeated` dengan `lifecycle` non-`None` membutuhkan `lifecycle:transition`).
9. **Hasil kosong dibedakan dari error:** Ketika input valid tetapi 0 case memenuhi filter, fungsi mengembalikan hasil kosong yang valid (`matching_cases == 0`, `case_ids == []`, `filtered_df` kosong ber-schema valid, `mean_cycle_time_days == None`), **bukan** exception. Exception hanya dilempar untuk kolom wajib hilang, tipe salah, atau parameter filter tidak valid.
10. **Tie-breaker deterministik untuk timestamp identik:** Jika dua event dalam satu case memiliki `time:timestamp` yang persis sama, pengurutan kronologis menggunakan urutan baris asli event log (`_orig_pos`) dengan `mergesort`.
11. **Pemilihan aktivitas dinamis:** Seluruh daftar nama aktivitas pada filter, statistik, dan UI dipilih secara dinamis dari kolom `concept:name` pada event log yang sedang aktif — dilarang melakukan *hard-code* nama aktivitas atau nama dataset.

---

## 3. Aturan Denominator & Persentase Filter

Untuk menghindari ambiguitas denominator saat filter dijalankan berantai (AND):

- Secara default, `apply_filter(df, spec)` menghitung:
  - `input_cases`: jumlah case unik pada `df` yang diterima fungsi (`len(unique(df[case_id]))`).
  - `matching_cases`: jumlah case unik yang lolos filter.
  - `percentage_of_input`: `round((matching_cases / input_cases) * 100, 4)` (atau `0.0` jika `input_cases == 0`).
- Untuk menghitung persentase terhadap **original log** sesuai kebutuhan UI/KPI utama:
  - `apply_filter(df, spec, original_case_count=N)` menerima parameter opsional `original_case_count: int | None = None`.
  - Jika `original_case_count` diberikan (`> 0`), maka:
    - `denominator_cases = original_case_count`
    - `percentage_of_original = round((matching_cases / original_case_count) * 100, 4)`
    - `percentage = percentage_of_original`
  - Jika `original_case_count` adalah `None`, maka:
    - `denominator_cases = input_cases`
    - `percentage_of_original = None`
    - `percentage = percentage_of_input`
- Dengan pola ini, GUI yang meneruskan `active_df` tetap dapat menampilkan persentase akurat terhadap `original_df` hanya dengan menyertakan `original_case_count=original_df["case:concept:name"].nunique()` (atau menghitung `matching_cases / original_total_cases * 100`).

---

## 4. Kontrak Interface Tiap Anggota

### A. Dian — Filter Engine (`src/filter_engine.py`)

```python
apply_filter(
    df: pd.DataFrame,
    spec: dict[str, Any],
    *,
    original_case_count: int | None = None,
) -> dict[str, Any]
```

#### Spesifikasi `spec` yang didukung:
1. **Contains Activity:**
   `{"type": "contains", "activity": "<nama_aktivitas>"}`
2. **Ends With Activity:**
   `{"type": "ends_with", "activity": "<nama_aktivitas>"}`
3. **Repeated Activity:**
   `{"type": "repeated", "activity": "<nama_aktivitas>", "min_count": 2, "lifecycle": "complete" | None}`
4. **Repeated Activity by Same Resource:**
   `{"type": "same_resource", "activity": "<nama_aktivitas>", "min_count": 2, "lifecycle": "complete" | None}`
5. **Eventually Follows:**
   `{"type": "eventually", "activity": "<aktivitas_pertama>", "second_activity": "<aktivitas_kedua>"}`

#### Struktur Return `apply_filter` (6 key wajib):

| Key | Tipe | Struktur / Field Eksplisit |
| :--- | :--- | :--- |
| `metadata` | `dict[str, Any]` | `filter_type: str`, `parameters: dict[str, Any]`, `denominator_rule: str`, `denominator_cases: int`, `input_cases: int`, `original_case_count: int \| None`, `order_rule: str` |
| `summary` | `dict[str, Any]` | `input_cases: int`, `matching_cases: int`, `filtered_events: int`, `denominator_cases: int`, `percentage: float`, `percentage_of_input: float`, `percentage_of_original: float \| None`, `mean_cycle_time_days: float \| None` |
| `case_ids` | `list[str]` | Daftar terurut (`sorted`) Case ID unik yang lolos filter |
| `evidence` | `pd.DataFrame` | Baris event yang membuktikan terpenuhinya kondisi filter (mempertahankan kolom asli + `evidence_role: str` bila relevan, tanpa kolom internal `_orig_pos`/`_ts_parsed`) |
| `per_case` | `pd.DataFrame` | Kolom minimum wajib: `case:concept:name`, `event_count`, `first_event`, `last_event`, `cycle_time_days` (+ kolom konteks filter seperti `match_count` / `org:resource` bila relevan) |
| `filtered_df` | `pd.DataFrame` | Salinan `df` yang hanya berisi seluruh event dari `case_ids` yang lolos, mempertahankan schema & kolom asli |

> **Aturan Cycle Time:** `cycle_time_days = (last_event - first_event).total_seconds() / 86400.0` dihitung pada **seluruh trace utuh** dari masing-masing matching case, bukan hanya dari event `evidence`. Jika `matching_cases == 0`, `mean_cycle_time_days` bernilai `None`.

---

### B. Husein — Statistics (`build_statistics`)

```python
build_statistics(df: pd.DataFrame) -> dict[str, Any]
```

Return keys wajib:
- `summary`: `dict[str, Any]` (`total_cases`, `total_events`, `unique_activities`, `unique_resources`, `start_timestamp`, `end_timestamp`, `mean_cycle_time_days`, `median_cycle_time_days`, `min_cycle_time_days`, `max_cycle_time_days`)
- `activities`: `pd.DataFrame` (frekuensi event & case per `concept:name`)
- `resources`: `pd.DataFrame` (frekuensi event & case per `org:resource`, atau DataFrame kosong ber-schema valid jika kolom tidak ada)
- `per_case`: `pd.DataFrame` (ringkasan per `case:concept:name`: `event_count`, `first_event`, `last_event`, `cycle_time_days`, `first_activity`, `last_activity`)

---

### C. Tio — Process Discovery & Model Evaluation

```python
discover_model(
    df: pd.DataFrame,
    algorithm: str,
    noise_threshold: float = 0.0,
) -> dict[str, Any]
```

Return keys wajib:
- `net`: PM4Py `PetriNet`
- `im`: PM4Py `Marking` (initial marking)
- `fm`: PM4Py `Marking` (final marking)
- `metadata`: `dict[str, Any]` berisi `algorithm`, `parameter` (`dict`), `case_count` (`int`), `event_count` (`int`), `discovery_seconds` (`float`), `pm4py_version` (`str`)

```python
evaluate_model(df: pd.DataFrame, model: dict[str, Any]) -> dict[str, Any]
```

Return keys wajib:
- `soundness`: `bool | dict[str, Any]`
- `diagnostics`: `dict[str, Any]` / `list[str]`
- `fitness`: `float | dict[str, Any] | None`
- `precision`: `float | None`
- `generalization`: `float | None`
- `simplicity`: `float | None`
- `errors`: `list[str]`

---

### D. Kak Shakila — Petri Net Viewer

```python
class PetriNetViewer:
    def set_model(self, model: dict[str, Any]) -> None: ...
    def clear(self) -> None: ...
```

- `set_model(model)` menerima dictionary hasil `discover_model` (`net`, `im`, `fm`, `metadata`).
- `clear()` membersihkan tampilan graf saat dataset diganti atau filter di-reset.

---

### E. Kak Nata — Application State & Workers

State aplikasi wajib menyimpan field berikut (lihat juga `AppState` di `src/contracts.py`):
- `original_df: pd.DataFrame | None`
- `active_df: pd.DataFrame | None`
- `active_model: dict[str, Any] | None`
- `evaluation: dict[str, Any] | None`
- `filter_specs: list[dict[str, Any]]`
- `revision_id: int` (increment setiap dataset berubah, filter diterapkan, atau filter di-reset)
