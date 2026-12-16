"""F11/F12 - Soundness dan empat dimensi kualitas model dengan PM4Py.

Setiap pemeriksaan diisolasi: bila satu gagal, nilainya ``None`` (ditampilkan
sebagai N/A) beserta penyebabnya di ``errors``; metrik lain tetap dihitung.
Kegagalan tidak pernah diganti dengan 0.
"""

from __future__ import annotations

import contextlib
import copy
import io
import math
import multiprocessing
import sys
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np
import pandas as pd
import pm4py

from src.constants import COL_CASE_ID
from src.discovery import SUPPORTED_ALGORITHMS, discover_model, prepare_event_log

METRIC_NAMES: tuple[str, ...] = ("soundness", "fitness", "precision", "generalization", "simplicity")
MAX_DIAGNOSTIC_CHARS: int = 500
# check_soundness (WOFLAN) bisa berjalan sangat lama pada net yang banyak cabang paralel.
# 60 detik cukup untuk model yang dapat diselesaikan WOFLAN, sekaligus menjaga GUI tetap praktis.
DEFAULT_SOUNDNESS_TIMEOUT: float = 120.0


class EvaluationError(ValueError):
    """Model atau log yang diberikan tidak dapat dievaluasi sama sekali."""


def _check_model(model: Any) -> None:
    if not isinstance(model, Mapping):
        raise EvaluationError("Model belum tersedia. Jalankan discovery terlebih dahulu.")
    missing = [key for key in ("net", "im", "fm") if model.get(key) is None]
    if missing:
        raise EvaluationError(f"Model tidak lengkap, tidak ada: {', '.join(missing)}.")


def _check_same_log(log: pd.DataFrame, model: Mapping[str, Any]) -> None:
    """Tolak bila ukuran log berbeda dari snapshot yang dipakai discovery."""
    metadata = model.get("metadata") or {}
    actual = {"case_count": int(log[COL_CASE_ID].nunique()), "event_count": int(len(log))}
    for key, value in actual.items():
        expected = metadata.get(key)
        if expected is not None and expected != value:
            raise EvaluationError(
                f"Log berbeda dari yang dipakai discovery ({key}: {expected} vs {value}). "
                "Jalankan discovery ulang."
            )


def _as_metric(value: Any) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"PM4Py mengembalikan nilai tidak terhingga/NaN ({number}).")
    return number


def _parse_soundness(raw: Any) -> tuple[bool, dict[str, str]]:
    """Ambil status Boolean dari hasil check_soundness (bukan ``bool(tuple)``)."""
    details: Any = {}
    if isinstance(raw, tuple):
        if not raw:
            raise ValueError("check_soundness mengembalikan tuple kosong.")
        status = raw[0]
        details = raw[1] if len(raw) > 1 else {}
    else:
        status = raw
    if not isinstance(status, (bool, np.bool_)):
        raise TypeError(f"Status soundness bukan Boolean: {type(status).__name__}.")

    diagnostics: dict[str, str] = {}
    if isinstance(details, Mapping):
        for key, value in details.items():
            name = str(getattr(key, "value", key))
            if name == "diagnostic_messages" and isinstance(value, (list, tuple)):
                text = " | ".join(str(item) for item in value)
            else:
                text = str(value)
            if len(text) > MAX_DIAGNOSTIC_CHARS:
                text = text[:MAX_DIAGNOSTIC_CHARS] + " ..."
            diagnostics[name] = text
    return bool(status), diagnostics


def _soundness_child(connection: Any, net: Any, im: Any, fm: Any) -> None:
    """Dijalankan di proses terpisah; kirim hasil atau pesan error ke induk."""
    guard = (
        contextlib.redirect_stderr(io.StringIO())
        if sys.stderr is None
        else contextlib.nullcontext()
    )
    try:
        with guard:
            connection.send((True, _parse_soundness(pm4py.check_soundness(net, im, fm))))
    except BaseException as exc:  # noqa: BLE001 - diteruskan ke proses induk
        connection.send((False, f"{type(exc).__name__}: {exc}"))
    finally:
        connection.close()


def _check_soundness(
    net: Any, im: Any, fm: Any, timeout: float | None
) -> tuple[bool, dict[str, str]]:
    """Soundness dengan batas waktu. ``timeout=None`` berarti tanpa proses terpisah."""
    if timeout is None:
        return _parse_soundness(pm4py.check_soundness(net, im, fm))

    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(
        target=_soundness_child, args=(sender, net, im, fm), daemon=True
    )
    try:
        process.start()
        sender.close()
        if not receiver.poll(timeout):
            raise TimeoutError(
                f"pemeriksaan dihentikan setelah {timeout:g} detik tanpa hasil."
            )
        try:
            ok, payload = receiver.recv()
        except EOFError as exc:
            raise RuntimeError("proses pemeriksaan berhenti tanpa hasil.") from exc
    finally:
        receiver.close()
        if process.pid is not None:
            process.join(1)
            if process.is_alive():
                process.kill()
                process.join()
    if not ok:
        raise RuntimeError(payload)
    return payload


def evaluate_model(
    df: pd.DataFrame,
    model: Mapping[str, Any],
    *,
    soundness_timeout: float | None = DEFAULT_SOUNDNESS_TIMEOUT,
) -> dict[str, Any]:
    """Periksa soundness dan hitung fitness, precision, generalization, simplicity.

    Parameters
    ----------
    df : pd.DataFrame
        Snapshot event log yang sama dengan yang dipakai ``discover_model``.
    model : Mapping
        Hasil ``discover_model`` (``net``, ``im``, ``fm``, ``metadata``).
    soundness_timeout : float | None
        Batas detik untuk soundness. Bila terlampaui, soundness menjadi N/A.

    Returns
    -------
    dict
        ``soundness`` (True/False/None), ``diagnostics``, ``fitness``,
        ``precision``, ``generalization``, ``simplicity``, ``errors``.
        ``None`` berarti N/A.

    Raises
    ------
    EvaluationError
        Bila model tidak lengkap atau log bukan snapshot discovery.
    DiscoveryError
        Bila log tidak valid.
    """
    _check_model(model)
    log = prepare_event_log(df)
    _check_same_log(log, model)

    result: dict[str, Any] = {
        "soundness": None,
        "diagnostics": {},
        **{name: None for name in METRIC_NAMES if name != "soundness"},
        "errors": [],
    }

    def fresh_model() -> tuple[Any, Any, Any]:
        # Salinan per pemeriksaan agar model asli (untuk viewer) tidak tersentuh.
        return copy.deepcopy((model["net"], model["im"], model["fm"]))

    def run(name: str, func: Callable[[], Any]) -> None:
        # Tanpa konsol (pythonw) sys.stderr = None dan progress bar PM4Py gagal.
        guard = (
            contextlib.redirect_stderr(io.StringIO())
            if sys.stderr is None
            else contextlib.nullcontext()
        )
        try:
            with guard:
                result[name] = func()
        except Exception as exc:  # noqa: BLE001 - tiap metrik harus terisolasi
            result["errors"].append(f"{name}: {type(exc).__name__}: {exc}")

    def soundness() -> bool:
        status, diagnostics = _check_soundness(*fresh_model(), soundness_timeout)
        result["diagnostics"] = diagnostics
        return status

    run("soundness", soundness)
    run(
        "fitness",
        lambda: _as_metric(
            pm4py.fitness_token_based_replay(log.copy(), *fresh_model())["log_fitness"]
        ),
    )
    run(
        "precision",
        lambda: _as_metric(pm4py.precision_token_based_replay(log.copy(), *fresh_model())),
    )
    run(
        "generalization",
        lambda: _as_metric(pm4py.generalization_tbr(log.copy(), *fresh_model())),
    )
    run("simplicity", lambda: _as_metric(pm4py.simplicity_petri_net(*fresh_model())))
    return result


def compare_models(
    df: pd.DataFrame,
    models: Mapping[str, Mapping[str, Any]] | None = None,
    *,
    soundness_timeout: float | None = DEFAULT_SOUNDNESS_TIMEOUT,
) -> dict[str, Any]:
    """Evaluate Alpha, Heuristics and Inductive on the same event-log snapshot.

    Returns row-oriented table data and per-algorithm details. A failed metric
    remains ``None`` and its explanation is retained in ``details``.
    """
    log = prepare_event_log(df)
    if models is None:
        models = {name: discover_model(log, name) for name in SUPPORTED_ALGORITHMS}
    missing = [name for name in SUPPORTED_ALGORITHMS if name not in models]
    if missing:
        raise EvaluationError(f"Model belum tersedia: {', '.join(missing)}.")
    evaluations = {
        name: evaluate_model(log, models[name], soundness_timeout=soundness_timeout)
        for name in SUPPORTED_ALGORITHMS
    }
    table = {
        metric: {name: evaluations[name][metric] for name in SUPPORTED_ALGORITHMS}
        for metric in METRIC_NAMES
    }
    return {"algorithms": list(SUPPORTED_ALGORITHMS), "table": table, "details": evaluations}
