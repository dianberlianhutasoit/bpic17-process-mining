"""Fungsi bantu untuk AppState Tahap 2 (tanpa Qt, bisa dites tanpa GUI).

Aturan dari docs/stage2_contract.md:
- revision_id naik setiap dataset berubah, filter diterapkan, atau filter di-reset (aturan 5, 6).
- Model dan evaluasi lama dihapus pada setiap perubahan log (aturan 5, 7).
- Hasil worker hanya boleh dipakai bila revision_id-nya masih sama dengan
  revision_id aplikasi saat ini (aturan 6).
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from src.constants import COL_CASE_ID
from src.contracts import AppState, FilterSpec


def _invalidate_results(state: AppState) -> None:
    """Buang model dan evaluasi yang bergantung pada log lama."""
    state.active_model = None
    state.evaluation = None
    state.models_by_algorithm.clear()
    state.evaluations_by_algorithm.clear()
    state.evaluation_comparison = None


def is_current(state: AppState, revision_id: int) -> bool:
    """True bila hasil worker dengan ``revision_id`` ini masih berlaku."""
    return revision_id == state.revision_id


def has_log(state: AppState) -> bool:
    return state.original_df is not None


def original_case_count(state: AppState) -> int:
    """Jumlah case unik pada log asal (denominator persentase filter)."""
    if state.original_df is None or state.original_df.empty:
        return 0
    return int(state.original_df[COL_CASE_ID].astype(str).nunique())


def active_case_count(state: AppState) -> int:
    if state.active_df is None or state.active_df.empty:
        return 0
    return int(state.active_df[COL_CASE_ID].astype(str).nunique())


def set_log(state: AppState, df: pd.DataFrame) -> int:
    """Pasang log hasil impor sebagai log asal dan log aktif; kembalikan revisi baru."""
    state.original_df = df
    state.active_df = df
    state.filter_specs = []
    _invalidate_results(state)
    state.revision_id += 1
    return state.revision_id


def apply_filter_result(
    state: AppState,
    revision_id: int,
    spec: FilterSpec | dict[str, Any],
    filtered_df: pd.DataFrame,
) -> bool:
    """Pasang hasil filter sebagai log aktif.

    Mengembalikan False (state tidak berubah) bila ``revision_id`` sudah usang,
    misalnya pengguna mengimpor file baru atau mereset filter saat worker berjalan.
    """
    if not is_current(state, revision_id) or state.original_df is None:
        return False
    state.filter_specs = [*state.filter_specs, dict(spec)]
    state.active_df = filtered_df
    _invalidate_results(state)
    state.revision_id += 1
    return True


def reset_filters(state: AppState) -> int:
    """Kembalikan log aktif ke log asal; kembalikan revisi baru."""
    state.active_df = state.original_df
    state.filter_specs = []
    _invalidate_results(state)
    state.revision_id += 1
    return state.revision_id


def set_model(state: AppState, revision_id: int, model: dict[str, Any]) -> bool:
    """Simpan hasil discovery bila revisinya masih berlaku; evaluasi lama dibuang."""
    if not is_current(state, revision_id):
        return False
    state.active_model = model
    algorithm = str((model.get("metadata") or {}).get("algorithm", ""))
    if algorithm:
        state.models_by_algorithm[algorithm] = model
        state.evaluations_by_algorithm.pop(algorithm, None)
    state.evaluation_comparison = None
    state.evaluation = None
    return True


def set_evaluation(state: AppState, revision_id: int, evaluation: dict[str, Any]) -> bool:
    """Simpan hasil evaluasi bila revisinya masih berlaku dan modelnya ada."""
    if not is_current(state, revision_id) or state.active_model is None:
        return False
    state.evaluation = evaluation
    algorithm = str((state.active_model.get("metadata") or {}).get("algorithm", ""))
    if algorithm:
        state.evaluations_by_algorithm[algorithm] = evaluation
    return True


def set_model_for_algorithm(
    state: AppState, revision_id: int, algorithm: str, model: dict[str, Any]
) -> bool:
    """Simpan discovery per algoritma hanya untuk revisi log yang aktif."""
    if not is_current(state, revision_id):
        return False
    state.models_by_algorithm[algorithm] = model
    state.active_model = model
    state.evaluation = None
    state.evaluations_by_algorithm.pop(algorithm, None)
    state.evaluation_comparison = None
    return True


def set_evaluation_comparison(
    state: AppState, revision_id: int, comparison: dict[str, Any]
) -> bool:
    """Simpan hasil evaluasi semua algoritma untuk revisi aktif."""
    if not is_current(state, revision_id):
        return False
    details = comparison.get("details") or {}
    state.evaluations_by_algorithm = {
        str(name): result for name, result in details.items()
    }
    state.evaluation_comparison = comparison
    state.evaluation = None
    return True


def clear_all(state: AppState) -> None:
    """Kosongkan seluruh state (tanpa menurunkan revision_id)."""
    state.original_df = None
    state.active_df = None
    state.filter_specs = []
    _invalidate_results(state)
    state.revision_id += 1
