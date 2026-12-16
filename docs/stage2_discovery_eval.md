# Stage 2 — Discovery dan Evaluation (F09, F11, F12)

Dokumen ini merangkum interface, konfigurasi eksperimen, hasil aktual Exercise 11.10 pada **Sepsis Cases Event Log**, interpretasi metrik, serta kendala teknis yang ditemui pada modul discovery & evaluation (`src/discovery.py`, `src/evaluation.py`, `src/evaluation_panel.py`).

---

## 1. Pemanggilan (Integrasi GUI)

```python
from src.discovery import discover_model
from src.evaluation import compare_models, evaluate_model
from src.evaluation_panel import EvaluationPanel

model = discover_model(active_df, "alpha")          # "heuristics" atau "inductive" juga didukung
result = evaluate_model(active_df, model)           # wajib snapshot active_df yang sama
panel.set_evaluation(result)                        # panggil panel.clear() saat log/filter/model berubah

# Matriks perbandingan tiga miner untuk evaluasi UAS
comparison = compare_models(active_df)               # alpha, heuristics, inductive
comparison["table"]                                 # metrik -> algoritma -> nilai
```

- Jalankan `discover_model` dan `evaluate_model` di background worker (`QThread`) dengan pemeriksaan `revision_id` agar GUI tidak membeku dan hasil usang (*stale*) tidak ditampilkan.
- `discover_model` melempar `DiscoveryError`; `evaluate_model` melempar `EvaluationError` atau `DiscoveryError` bila input/model tidak valid atau snapshot log berubah.
- Kontrak metadata memakai `case_count` dan `event_count` sesuai `docs/stage2_contract.md` dan `src/contracts.py`.
- Nilai `None` pada hasil evaluasi berarti **N/A** (bukan `0`), dan penyebab kegagalan dicatat di `result["errors"]`.
- Pemeriksaan `soundness` dijalankan pada proses terpisah dengan batas waktu default **120 detik** (`DEFAULT_SOUNDNESS_TIMEOUT`, dapat diubah via parameter `soundness_timeout`). Entry point aplikasi (`main.py`) harus menjaga blok `if __name__ == "__main__":`.

> Catatan: hasil pada bagian 3–4 adalah eksperimen Stage 2 terdahulu di Sepsis, bukan hasil BPIC2012. Untuk instruksi dan angka acuan UAS BPIC2012, gunakan `docs/uas_tio_discovery_evaluation.md` dan file acuan yang dibagikan.

---

## 2. Preprocessing & Fungsi Wajib PM4Py

- **Preprocessing identik untuk Alpha, Heuristics, Inductive, dan evaluasi (`prepare_event_log`)**:
  - Mempertahankan 3 kolom wajib XES: `case:concept:name`, `concept:name`, `time:timestamp`. Kolom `lifecycle:transition` dan `org:resource` bersifat opsional (Sepsis tidak memiliki `org:resource`, hanya `org:group`).
  - Timestamp dikonversi ke UTC dan diurutkan per case berdasarkan `(case:concept:name, time:timestamp, _orig_pos)` menggunakan `mergesort` (sesuai aturan kontrak 10). DataFrame asal tidak dimutasi.
- **Fungsi PM4Py yang dipanggil (parameter default sesuai instruksi)**:
  - Discovery: `pm4py.discover_petri_net_alpha(log)`, `pm4py.discover_petri_net_heuristics(log)` (parameter default), dan `pm4py.discover_petri_net_inductive(log, noise_threshold=0.0)`
  - Soundness: `pm4py.check_soundness(net, im, fm)` (mengambil komponen Boolean `result[0]`, bukan `bool(tuple)`)
  - Fitness: `pm4py.fitness_token_based_replay(log, net, im, fm)["log_fitness"]`
  - Precision: `pm4py.precision_token_based_replay(log, net, im, fm)`
  - Generalization: `pm4py.generalization_tbr(log, net, im, fm)`
  - Simplicity: `pm4py.simplicity_petri_net(net, im, fm)`

---

## 3. Konfigurasi & Hasil Aktual Eksperimen Sepsis (Full Log)

- **Dataset**: `Sepsis Cases - Event Log.xes.gz` (4TU.ResearchData, dataset 12707639, MD5 `b5671166ac71eb20680d3c74616c43d2`)
- **Ukuran log**: **1.050 cases**, **15.214 events**, **16 aktivitas unik** (seluruh event memiliki `lifecycle:transition = complete`)
- **Environment**: Python `3.14.0`, `pm4py==2.7.23.13`, `pandas==3.1.1`, `PySide6==6.12.0`
- **Perintah reproduksi**:
  ```bash
  python -m src.run_discovery_eval "data/Sepsis Cases - Event Log.xes.gz" --soundness-timeout 300
  ```

| Aspek / Metrik | Alpha Miner (default) | Inductive Miner (`noise_threshold=0.0`) |
| :--- | :--- | :--- |
| Parameter | `{}` (default) | `{"noise_threshold": 0.0}` |
| Cases / Events | 1.050 / 15.214 | 1.050 / 15.214 |
| Waktu Discovery (eksklusif) | `0.0351 s` | `0.2346 s` |
| Struktur Petri Net | 6 places, 16 transitions (0 silent), 34 arcs | 39 places, 50 transitions (34 silent), 116 arcs |
| **Soundness** | **Not Sound** (`False`) | **N/A** (`None` — timeout > 300s) |
| **Fitness (`log_fitness`)** | `0.2659` | `1.0000` |
| **Precision** | `0.4426` | `0.2576` |
| **Generalization** | `0.9132` | `0.9025` |
| **Simplicity** | `0.4783` | `0.6224` |
| Error / Diagnostik | `Petri Net is a not a worflow net.` | `soundness: TimeoutError: pemeriksaan dihentikan setelah 300 detik tanpa hasil.` |

---

## 4. Interpretasi Hasil & Penjelasan Kendala

1. **Alpha Miner**:
   - **Soundness = Not Sound (`False`)**: WOFLAN segera melaporkan bahwa Petri net yang dihasilkan Alpha Miner bukan merupakan *workflow net* yang valid (terdapat transisi/jalur yang tidak terhubung dengan benar antara *source* dan *sink* karena Alpha tidak menangani *short loops*, *invisible skips*, dan variasi kompleks pada Sepsis).
   - **Fitness = 0.2659 (rendah)**: Model gagal memutar ulang sebagian besar trace pasien Sepsis dengan mulus (banyak *missing/remaining tokens* saat token-based replay).
   - **Precision = 0.4426 (sedang-rendah)**, **Generalization = 0.9132 (tinggi)**, **Simplicity = 0.4783**: Karena model tidak *sound*, nilai metrik berbasis token-based replay perlu ditafsirkan secara hati-hati.
2. **Inductive Miner (`noise_threshold = 0.0`)**:
   - **Fitness = 1.0000 (sempurna)**: Dengan `noise_threshold = 0.0`, Inductive Miner menjamin seluruh trace pada log dapat direplay sepenuhnya oleh model.
   - **Precision = 0.2576 (rendah)**: Untuk mengakomodasi seluruh variasi dan noise tanpa pemangkasan (`noise_threshold = 0.0`), model membentuk banyak struktur paralel dan *loop* bebas (cenderung *underfitting* / terlalu longgar), sehingga mengizinkan banyak perilaku yang tidak muncul di log.
   - **Generalization = 0.9025 (tinggi)** & **Simplicity = 0.6224 (lebih tinggi dari Alpha)**: Secara rata-rata derajat arc tiap node lebih rendah dibanding Alpha yang memiliki place dengan banyak arc silang, meskipun jumlah total place/transition lebih besar (39 places, 50 transitions termasuk 34 silent transitions).
   - **Soundness = N/A (Kendala teknis WOFLAN)**: Meskipun Petri net yang dibentuk dari *process tree* oleh Inductive Miner secara teoretis *sound by construction*, pemeriksaan `pm4py.check_soundness` (WOFLAN) tidak selesai dalam 300 detik. Pemeriksaan *process tree* menunjukkan adanya struktur paralel bertingkat (`+` di dalam `+` di dalam `+`) dan 34 *silent transitions* yang memicu *state-space explosion* saat pembentukan *coverability graph* / *S-components* di WOFLAN. Sesuai ketentuan proyek, sistem mengisolasi kegagalan tersebut menjadi **N/A** beserta penyebabnya (bukan `0` dan bukan `True`), sementara keempat metrik kualitas lainnya tetap berhasil dihitung pada keseluruhan 1.050 case Sepsis.
