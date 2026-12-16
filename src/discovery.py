"""Process discovery (Alpha, Heuristics, dan Inductive Miner) dengan PM4Py.

Modul ini tidak bergantung pada GUI dan tidak mengunci nama aktivitas atau
dataset apa pun. Interface mengikuti ``docs/stage2_contract.md``.
"""

from __future__ import annotations

import time
from typing import Any

import pandas as pd
import pm4py

from src.constants import COL_ACTIVITY, COL_CASE_ID, COL_TIMESTAMP

ALGORITHM_ALPHA: str = "alpha"
ALGORITHM_HEURISTICS: str = "heuristics"
ALGORITHM_INDUCTIVE: str = "inductive"
SUPPORTED_ALGORITHMS: tuple[str, ...] = (
    ALGORITHM_ALPHA, ALGORITHM_HEURISTICS, ALGORITHM_INDUCTIVE
)

_REQUIRED_COLUMNS: tuple[str, ...] = (COL_CASE_ID, COL_ACTIVITY, COL_TIMESTAMP)


class DiscoveryError(ValueError):
    """Input discovery tidak valid atau PM4Py gagal membentuk model."""


def prepare_event_log(df: pd.DataFrame) -> pd.DataFrame:
    """Preprocessing tunggal untuk discovery DAN evaluasi.

    Mengembalikan salinan berisi case ID, activity, dan timestamp saja, diurutkan
    per case berdasarkan timestamp. Event dengan timestamp sama mempertahankan
    urutan baris asli. ``df`` tidak diubah.
    """
    if not isinstance(df, pd.DataFrame):
        raise DiscoveryError("Event log harus berupa pandas.DataFrame.")
    missing = [col for col in _REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise DiscoveryError(f"Kolom wajib tidak ditemukan: {', '.join(missing)}.")
    if df.empty:
        raise DiscoveryError("Event log kosong (0 event), model tidak dapat dibentuk.")

    log = df.loc[:, list(_REQUIRED_COLUMNS)].reset_index(drop=True)

    for col in (COL_CASE_ID, COL_ACTIVITY):
        blank = log[col].isna() | log[col].astype(str).str.strip().eq("")
        if blank.any():
            raise DiscoveryError(f"Terdapat {int(blank.sum())} event dengan '{col}' kosong.")
        log[col] = log[col].astype(str)

    timestamps = log[COL_TIMESTAMP]
    if pd.api.types.is_datetime64_any_dtype(timestamps):
        if timestamps.dt.tz is None:
            parsed = timestamps.dt.tz_localize("UTC")
        else:
            parsed = timestamps.dt.tz_convert("UTC")
    else:
        parsed = pd.to_datetime(timestamps, utc=True, errors="coerce", format="mixed")
    if parsed.isna().any():
        raise DiscoveryError(
            f"Terdapat {int(parsed.isna().sum())} event dengan timestamp tidak valid."
        )
    log[COL_TIMESTAMP] = parsed

    # Kontrak Tahap 2 aturan 10: timestamp seri diurutkan menurut urutan baris asli
    # (_orig_pos) dengan mergesort agar hasilnya deterministik.
    log["_orig_pos"] = range(len(log))
    log = log.sort_values(
        [COL_CASE_ID, COL_TIMESTAMP, "_orig_pos"], kind="mergesort"
    )
    return log.drop(columns="_orig_pos").reset_index(drop=True)


def _normalize_algorithm(algorithm: str) -> str:
    if isinstance(algorithm, str):
        name = algorithm.strip().lower().removesuffix(" miner")
        if name in SUPPORTED_ALGORITHMS:
            return name
    raise DiscoveryError(
        f"Algoritma {algorithm!r} tidak didukung. Pilihan: {', '.join(SUPPORTED_ALGORITHMS)}."
    )


def discover_model(
    df: pd.DataFrame,
    algorithm: str,
    noise_threshold: float = 0.0,
) -> dict[str, Any]:
    """Bentuk Petri net dari event log.

    Parameters
    ----------
    df : pd.DataFrame
        Event log dengan kolom XES standar.
    algorithm : str
        ``"alpha"`` (pengaturan default) atau ``"inductive"``.
    noise_threshold : float
        Hanya dipakai Inductive Miner, rentang 0.0 sampai 1.0. Baseline 0.0.

    Returns
    -------
    dict
        ``net``, ``im``, ``fm``, dan ``metadata``. ``discovery_seconds`` hanya
        mengukur pemanggilan PM4Py (tanpa impor, preprocessing, dan render).

    Raises
    ------
    DiscoveryError
        Bila input tidak valid atau PM4Py gagal.
    """
    name = _normalize_algorithm(algorithm)

    parameter: dict[str, Any] = {}
    if name == ALGORITHM_INDUCTIVE:
        if (
            isinstance(noise_threshold, bool)
            or not isinstance(noise_threshold, (int, float))
            or not 0.0 <= noise_threshold <= 1.0
        ):
            raise DiscoveryError("noise_threshold harus berupa angka antara 0.0 dan 1.0.")
        parameter = {"noise_threshold": float(noise_threshold)}

    log = prepare_event_log(df)
    case_count = int(log[COL_CASE_ID].nunique())
    event_count = int(len(log))

    try:
        start = time.perf_counter()
        if name == ALGORITHM_ALPHA:
            net, im, fm = pm4py.discover_petri_net_alpha(log)
        elif name == ALGORITHM_HEURISTICS:
            net, im, fm = pm4py.discover_petri_net_heuristics(log)
            parameter = {}
        else:
            net, im, fm = pm4py.discover_petri_net_inductive(log, **parameter)
        seconds = time.perf_counter() - start
    except Exception as exc:
        raise DiscoveryError(
            f"Discovery {name} gagal: {type(exc).__name__}: {exc}"
        ) from exc

    structure = model_structure(net)
    return {
        "net": net,
        "im": im,
        "fm": fm,
        "metadata": {
            "algorithm": name,
            "parameter": parameter,
            "parameter_description": (
                "pengaturan default" if name == ALGORITHM_HEURISTICS else None
            ),
            "case_count": case_count,
            "event_count": event_count,
            "structure": structure,
            "discovery_seconds": float(seconds),
            "pm4py_version": str(pm4py.__version__),
        },
    }


def model_structure(net: Any) -> dict[str, int]:
    """Hitung ukuran Petri net untuk ringkasan soal UAS bagian B."""
    transitions = list(net.transitions)
    return {
        "places": len(net.places),
        "visible_transitions": sum(transition.label is not None for transition in transitions),
        "silent_transitions": sum(transition.label is None for transition in transitions),
        "arcs": len(net.arcs),
    }
