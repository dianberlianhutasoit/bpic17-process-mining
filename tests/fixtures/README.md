# Shared Synthetic Fixtures (`tests/fixtures/`)

Fixture sintetis deterministik untuk pengujian seluruh modul Tahap 2 (Loader, Statistics, Filter Engine, Discovery, Evaluation, dan GUI) tanpa bergantung pada dataset BPIC 2017 asli.

## Cara Menggunakan di Pytest

Fixture sudah terdaftar otomatis melalui `tests/conftest.py`:

```python
def test_example(synthetic_df, empty_df, synthetic_xes_path):
    assert not synthetic_df.empty
    assert empty_df.empty
    assert synthetic_xes_path.exists()
```

Atau impor langsung di script/test:

```python
from tests.fixtures import build_synthetic_event_log, build_empty_event_log, SYNTHETIC_XES_PATH

df = build_synthetic_event_log()
```

## Ringkasan Skenario pada `build_synthetic_event_log()`

- `C01`: Aktivitas `Review` di tengah trace, berakhir di `Archive`.
- `C02`: Aktivitas `Review` di akhir trace.
- `C03`: Aktivitas `Audit` berulang dengan lifecycle `start` dan `complete` (2 `complete`, 2 `start`).
- `C04`: Aktivitas `Audit` dengan 2 `start` dan 1 `complete`.
- `C05`: Aktivitas `Review` berulang oleh resource valid yang sama (`R1`).
- `C06`: Aktivitas `Review` berulang oleh resource valid berbeda (`R1`, `R2`).
- `C07`: Aktivitas `Review` dengan resource kosong/placeholder (`""`, `"UNKNOWN"`, `None`).
- `C08`: Urutan tidak bersebelahan `A -> X -> Y -> B`.
- `C09`: Urutan terbalik `B -> X -> A`.
- `C10`: Timestamp identik dengan urutan asli `B` lalu `A`.
- `C11`: Timestamp identik dengan urutan asli `A` lalu `B`.
- `C12`: Satu event `A` saja (tidak boleh lolos `eventually(A, A)`).
- `C13`: Dua event `A -> X -> A` (lolos `eventually(A, A)`).
- `C14`: Control case (`Init -> Close`) yang tidak memenuhi filter target.
