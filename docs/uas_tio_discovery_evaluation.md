# UAS BPIC 2012: Discovery dan Evaluasi (Tio)

Dokumen ini menjelaskan perubahan discovery dan evaluasi untuk soal B dan C. Implementasi tetap general-purpose: kode aplikasi tidak mengunci nama aktivitas atau atribut BPIC 2012.

## Cakupan

- Discovery Alpha Miner, Heuristics Miner, dan Inductive Miner melalui PM4Py.
- Heuristics Miner dipanggil tanpa argumen parameter tambahan. Metadata berisi `parameter: {}` dan `parameter_description: "pengaturan default"`.
- Metadata model mencakup `structure`: jumlah `places`, `visible_transitions`, `silent_transitions`, dan `arcs`.
- Evaluasi semua model memakai preprocessing dan log aktif yang sama, dengan soundness, token-based replay fitness, precision, generalization TBR, dan simplicity PM4Py.
- Batas default pemeriksaan soundness adalah 120 detik. Nilai yang gagal dihitung tetap `None` (ditampilkan sebagai N/A oleh pemanggil) dan penyebabnya tersedia pada `errors`; diagnostik soundness ada pada `diagnostics`.

## Penggunaan

```python
from src.discovery import discover_model
from src.evaluation import compare_models

models = {
    name: discover_model(active_df, name)
    for name in ("alpha", "heuristics", "inductive")
}
comparison = compare_models(active_df, models)
comparison["table"]   # metric -> algorithm -> value
comparison["details"] # seluruh hasil dan alasan N/A per algoritma
```

Tanpa argumen `models`, `compare_models(active_df)` menjalankan discovery ketiga algoritma sendiri. Nilai timeout dapat diberikan dengan `soundness_timeout=...`; `None` menjalankan pemeriksaan tanpa batas waktu.

## Bentuk hasil perbandingan

`table` mempunyai baris `soundness`, `fitness`, `precision`, `generalization`, dan `simplicity`, dengan kolom `alpha`, `heuristics`, dan `inductive`. Nilai metrik yang gagal tetap `None`. Gunakan `details[algorithm]["errors"]` untuk keterangannya dan `details[algorithm]["diagnostics"]` untuk rincian soundness.

`metadata["structure"]` menghitung transisi visible dari transisi yang memiliki label; transisi tanpa label dihitung sebagai silent. Ringkasan ini tidak mengubah net atau marking yang dikirim ke viewer.

## Verifikasi

Test khusus ada di `tests/test_discovery.py` dan `tests/test_evaluation.py`. Jalankan dari root repository:

```powershell
.venv\Scripts\python.exe -m pytest tests/test_discovery.py tests/test_evaluation.py
```

Angka BPIC2012_A untuk discovery dan evaluasi harus dibandingkan dengan `uas_reference_bpic2012.md`. Perbedaan angka perlu dilaporkan dan ditelusuri, bukan disesuaikan secara manual.
