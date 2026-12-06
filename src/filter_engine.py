"""Generic case-level process mining filter engine for Stage 2.

Implements a single public interface ``apply_filter(df, spec)`` supporting five
activity/resource/sequence filters without hard-coding dataset or activity names:
- ``contains``
- ``ends_with``
- ``repeated``
- ``same_resource``
- ``eventually``
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pandas as pd

from src.constants import (
    COL_ACTIVITY,
    COL_CASE_ID,
    COL_LIFECYCLE,
    COL_RESOURCE,
    COL_TIMESTAMP,
    DEFAULT_MISSING_RESOURCE_TOKENS,
)

SUPPORTED_FILTER_TYPES: frozenset[str] = frozenset(
    {"contains", "ends_with", "repeated", "same_resource", "eventually"}
)

PER_CASE_BASE_COLUMNS: list[str] = [
    COL_CASE_ID,
    "event_count",
    "first_event",
    "last_event",
    "cycle_time_days",
]


def _require_non_empty_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Filter parameter '{field_name}' must be a non-empty string.")
    return value.strip()


def _parse_min_count(value: Any, default: int = 2) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("Filter parameter 'min_count' must be an integer >= 1.")
    return value


def _parse_lifecycle(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Filter parameter 'lifecycle' must be None or a non-empty string.")
    return value.strip()


def _validate_spec(spec: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    if not isinstance(spec, Mapping):
        raise TypeError("Filter 'spec' must be a mapping/dictionary.")

    filter_type = spec.get("type")
    if not isinstance(filter_type, str) or filter_type not in SUPPORTED_FILTER_TYPES:
        allowed = ", ".join(sorted(SUPPORTED_FILTER_TYPES))
        raise ValueError(
            f"Unsupported filter type {filter_type!r}. Expected one of: {allowed}."
        )

    activity = _require_non_empty_str(spec.get("activity"), "activity")
    params: dict[str, Any] = {"activity": activity}

    if filter_type in ("repeated", "same_resource"):
        params["min_count"] = _parse_min_count(spec.get("min_count"), default=2)
        params["lifecycle"] = _parse_lifecycle(spec.get("lifecycle"))
    elif filter_type == "eventually":
        params["second_activity"] = _require_non_empty_str(
            spec.get("second_activity"), "second_activity"
        )

    return filter_type, params


def _normalize_resource_series(
    series: pd.Series,
    missing_tokens: frozenset[str] = DEFAULT_MISSING_RESOURCE_TOKENS,
) -> pd.Series:
    cleaned: list[str | None] = []
    for val in series.tolist():
        if pd.isna(val):
            cleaned.append(None)
            continue
        text = str(val).strip()
        cleaned.append(None if text.lower() in missing_tokens else text)
    return pd.Series(cleaned, index=series.index, dtype="object")


def _parse_timestamps_utc(series: pd.Series) -> pd.Series:
    if series.empty:
        return pd.to_datetime(series, utc=True)
    if pd.api.types.is_datetime64_any_dtype(series):
        if getattr(series.dt, "tz", None) is None:
            parsed = series.dt.tz_localize("UTC")
        else:
            parsed = series.dt.tz_convert("UTC")
    else:
        parsed = pd.to_datetime(series, utc=True, errors="coerce", format="mixed")

    if parsed.isna().any():
        bad_count = int(parsed.isna().sum())
        raise ValueError(
            f"Found {bad_count} event(s) with unparseable '{COL_TIMESTAMP}' values."
        )
    return parsed


def _build_empty_result(
    df: pd.DataFrame,
    filter_type: str,
    params: dict[str, Any],
    input_cases: int,
    original_case_count: int | None,
) -> dict[str, Any]:
    denominator_cases = (
        original_case_count if original_case_count is not None else input_cases
    )
    pct_original = 0.0 if original_case_count is not None else None

    empty_evidence = df.iloc[0:0].copy()
    empty_evidence["evidence_role"] = pd.Series(dtype="object")

    return {
        "metadata": {
            "filter_type": filter_type,
            "parameters": params,
            "denominator_rule": (
                "matching_cases / original_case_count"
                if original_case_count is not None
                else "matching_cases / input_cases"
            ),
            "denominator_cases": denominator_cases,
            "input_cases": input_cases,
            "original_case_count": original_case_count,
            "order_rule": (
                f"Sorted by {COL_TIMESTAMP} ascending per case; ties keep original log row order."
            ),
        },
        "summary": {
            "input_cases": input_cases,
            "matching_cases": 0,
            "filtered_events": 0,
            "denominator_cases": denominator_cases,
            "percentage": 0.0,
            "percentage_of_input": 0.0,
            "percentage_of_original": pct_original,
            "mean_cycle_time_days": None,
        },
        "case_ids": [],
        "evidence": empty_evidence,
        "per_case": pd.DataFrame(columns=PER_CASE_BASE_COLUMNS),
        "filtered_df": df.iloc[0:0].copy(),
    }


def apply_filter(
    df: pd.DataFrame,
    spec: Mapping[str, Any],
    *,
    original_case_count: int | None = None,
) -> dict[str, Any]:
    """Apply a case-level generic process mining filter to an event log DataFrame.

    Parameters
    ----------
    df : pd.DataFrame
        Event log containing at least ``case:concept:name``, ``concept:name``,
        and ``time:timestamp``. Never mutated in place.
    spec : Mapping[str, Any]
        Filter specification dictionary containing ``type`` and parameters.
    original_case_count : int | None, optional
        Total unique cases in the un-filtered original log for computing
        ``percentage_of_original`` across chained AND filters.

    Returns
    -------
    dict[str, Any]
        Standardized 6-key contract: ``metadata``, ``summary``, ``case_ids``,
        ``evidence``, ``per_case``, and ``filtered_df``.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("Input 'df' must be a pandas.DataFrame.")

    if original_case_count is not None and (
        isinstance(original_case_count, bool)
        or not isinstance(original_case_count, int)
        or original_case_count < 0
    ):
        raise ValueError("'original_case_count' must be None or a non-negative integer.")

    filter_type, params = _validate_spec(spec)

    required_cols = [COL_CASE_ID, COL_ACTIVITY, COL_TIMESTAMP]
    if filter_type == "same_resource":
        required_cols.append(COL_RESOURCE)
    if filter_type in ("repeated", "same_resource") and params["lifecycle"] is not None:
        required_cols.append(COL_LIFECYCLE)

    missing_cols = [col for col in required_cols if col not in df.columns]
    if missing_cols:
        raise ValueError(f"Missing required XES column(s): {', '.join(missing_cols)}")

    if df.empty:
        return _build_empty_result(df, filter_type, params, 0, original_case_count)

    ts_parsed = _parse_timestamps_utc(df[COL_TIMESTAMP])
    case_series = df[COL_CASE_ID].astype(str)
    act_series = df[COL_ACTIVITY].astype("string").str.strip().fillna("")
    input_cases = int(case_series.nunique())

    # Index posisi (0..n-1), bukan df.index: index df boleh duplikat (mis. hasil
    # pd.concat), dan baris df selalu diambil kembali lewat posisi (iloc).
    work = pd.DataFrame(
        {
            "_orig_pos": range(len(df)),
            "_case_str": case_series.to_numpy(),
            "_act_str": act_series.to_numpy(),
            "_ts_parsed": ts_parsed.to_numpy(),
        }
    )

    activity = params["activity"]
    evidence_indices: list[Any] = []
    evidence_roles: dict[Any, str] = {}
    extra_per_case: dict[str, dict[str, Any]] = {}

    if filter_type == "contains":
        matched_events = work.loc[work["_act_str"] == activity]
        if matched_events.empty:
            return _build_empty_result(df, filter_type, params, input_cases, original_case_count)

        matching_case_ids = sorted(matched_events["_case_str"].unique().tolist())
        counts = matched_events.groupby("_case_str", sort=False).size().to_dict()
        for cid, cnt in counts.items():
            extra_per_case[str(cid)] = {"match_count": int(cnt)}
        evidence_indices = matched_events.index.tolist()
        evidence_roles = {idx: f"contains:{activity}" for idx in evidence_indices}

    elif filter_type == "ends_with":
        ordered = work.sort_values(
            by=["_case_str", "_ts_parsed", "_orig_pos"],
            kind="mergesort",
        )
        last_events = ordered.groupby("_case_str", sort=False).tail(1)
        matched_last = last_events.loc[last_events["_act_str"] == activity]
        if matched_last.empty:
            return _build_empty_result(df, filter_type, params, input_cases, original_case_count)

        matching_case_ids = sorted(matched_last["_case_str"].unique().tolist())
        evidence_indices = matched_last.index.tolist()
        evidence_roles = {idx: f"last_event:{activity}" for idx in evidence_indices}

    elif filter_type == "repeated":
        min_count = params["min_count"]
        lifecycle = params["lifecycle"]
        mask = work["_act_str"] == activity
        if lifecycle is not None:
            lc_series = df[COL_LIFECYCLE].astype("string").str.strip().str.lower().fillna("")
            mask = mask & (lc_series == lifecycle.lower()).to_numpy()

        candidates = work.loc[mask]
        if candidates.empty:
            return _build_empty_result(df, filter_type, params, input_cases, original_case_count)

        counts = candidates.groupby("_case_str", sort=False).size()
        qualifying = counts.loc[counts >= min_count]
        if qualifying.empty:
            return _build_empty_result(df, filter_type, params, input_cases, original_case_count)

        matching_case_ids = sorted(str(cid) for cid in qualifying.index.tolist())
        case_set = set(matching_case_ids)
        for cid, cnt in qualifying.items():
            extra_per_case[str(cid)] = {"match_count": int(cnt)}

        ev_df = candidates.loc[candidates["_case_str"].isin(case_set)]
        evidence_indices = ev_df.index.tolist()
        evidence_roles = {idx: f"repeated:{activity}" for idx in evidence_indices}

    elif filter_type == "same_resource":
        min_count = params["min_count"]
        lifecycle = params["lifecycle"]
        mask = work["_act_str"] == activity
        if lifecycle is not None:
            lc_series = df[COL_LIFECYCLE].astype("string").str.strip().str.lower().fillna("")
            mask = mask & (lc_series == lifecycle.lower()).to_numpy()

        candidates = work.loc[mask].copy()
        if candidates.empty:
            return _build_empty_result(df, filter_type, params, input_cases, original_case_count)

        resources = df[COL_RESOURCE].iloc[candidates.index.to_numpy()]
        candidates["_valid_res"] = _normalize_resource_series(
            resources.set_axis(candidates.index)
        )
        valid = candidates.loc[candidates["_valid_res"].notna()]
        if valid.empty:
            return _build_empty_result(df, filter_type, params, input_cases, original_case_count)

        pair_counts = valid.groupby(["_case_str", "_valid_res"], sort=False).size()
        qualifying_pairs = pair_counts.loc[pair_counts >= min_count]
        if qualifying_pairs.empty:
            return _build_empty_result(df, filter_type, params, input_cases, original_case_count)

        qualifying_pair_set = {
            (str(cid), str(res)) for cid, res in qualifying_pairs.index.tolist()
        }
        matching_case_ids = sorted({cid for cid, _ in qualifying_pair_set})

        case_res_summary: dict[str, tuple[int, list[str]]] = {}
        for (cid, res), cnt in qualifying_pairs.items():
            cid_s = str(cid)
            prev_cnt, prev_res = case_res_summary.get(cid_s, (0, []))
            case_res_summary[cid_s] = (max(prev_cnt, int(cnt)), [*prev_res, str(res)])
        for cid_s, (max_cnt, res_list) in case_res_summary.items():
            extra_per_case[cid_s] = {
                "max_same_resource_count": max_cnt,
                "qualifying_resources": ", ".join(sorted(res_list)),
            }

        pair_mask = [
            (str(c), str(r)) in qualifying_pair_set
            for c, r in zip(valid["_case_str"], valid["_valid_res"])
        ]
        ev_df = valid.loc[pair_mask]
        evidence_indices = ev_df.index.tolist()
        evidence_roles = {idx: f"same_resource:{activity}" for idx in evidence_indices}

    else:  # eventually
        second_activity = params["second_activity"]
        rel = work.loc[work["_act_str"].isin([activity, second_activity])]
        if rel.empty:
            return _build_empty_result(df, filter_type, params, input_cases, original_case_count)

        rel_ordered = rel.sort_values(
            by=["_case_str", "_ts_parsed", "_orig_pos"],
            kind="mergesort",
        )
        matching_case_ids_list: list[str] = []
        for cid, grp in rel_ordered.groupby("_case_str", sort=False):
            acts = grp["_act_str"].tolist()
            idxs = grp.index.tolist()
            first_positions = [i for i, a in enumerate(acts) if a == activity]
            if not first_positions:
                continue
            earliest_first = first_positions[0]
            second_after = [
                i for i, a in enumerate(acts) if i > earliest_first and a == second_activity
            ]
            if not second_after:
                continue

            cid_s = str(cid)
            matching_case_ids_list.append(cid_s)
            last_second = second_after[-1]
            first_second = second_after[0]
            extra_per_case[cid_s] = {
                "first_count": len(first_positions),
                "following_second_count": len(second_after),
            }
            for pos in first_positions:
                if pos < last_second:
                    ridx = idxs[pos]
                    evidence_indices.append(ridx)
                    evidence_roles[ridx] = (
                        f"earliest_{activity}" if pos == earliest_first else activity
                    )
            for pos in second_after:
                ridx = idxs[pos]
                evidence_indices.append(ridx)
                evidence_roles[ridx] = (
                    f"first_following_{second_activity}"
                    if pos == first_second
                    else f"following_{second_activity}"
                )

        if not matching_case_ids_list:
            return _build_empty_result(df, filter_type, params, input_cases, original_case_count)
        matching_case_ids = sorted(matching_case_ids_list)

    case_id_set = set(matching_case_ids)
    filtered_mask = work["_case_str"].isin(case_id_set)
    filtered_df = df.loc[filtered_mask.to_numpy()].copy()

    # Compute per_case metrics strictly across the FULL trace of each matching case
    matching_work = work.loc[filtered_mask]
    trace_stats = (
        matching_work.groupby("_case_str", sort=False)
        .agg(
            event_count=("_orig_pos", "size"),
            first_event=("_ts_parsed", "min"),
            last_event=("_ts_parsed", "max"),
        )
        .reset_index()
        .rename(columns={"_case_str": COL_CASE_ID})
    )
    trace_stats["cycle_time_days"] = (
        trace_stats["last_event"] - trace_stats["first_event"]
    ).dt.total_seconds() / 86400.0
    trace_stats = trace_stats.sort_values(by=COL_CASE_ID, kind="mergesort").reset_index(
        drop=True
    )

    if extra_per_case:
        extra_keys = list(next(iter(extra_per_case.values())).keys())
        for key in extra_keys:
            trace_stats[key] = [
                extra_per_case.get(str(cid), {}).get(key)
                for cid in trace_stats[COL_CASE_ID]
            ]

    unique_ev_indices = list(dict.fromkeys(evidence_indices))
    evidence_df = df.iloc[unique_ev_indices].copy()
    evidence_df["evidence_role"] = [evidence_roles[idx] for idx in unique_ev_indices]

    matching_cases = len(matching_case_ids)
    mean_cycle_time_days = float(trace_stats["cycle_time_days"].mean())
    pct_input = round((matching_cases / input_cases) * 100.0, 4) if input_cases > 0 else 0.0
    if original_case_count is not None:
        denominator_cases = original_case_count
        pct_original: float | None = (
            round((matching_cases / original_case_count) * 100.0, 4)
            if original_case_count > 0
            else 0.0
        )
        percentage = pct_original
        denominator_rule = "matching_cases / original_case_count"
    else:
        denominator_cases = input_cases
        pct_original = None
        percentage = pct_input
        denominator_rule = "matching_cases / input_cases"

    return {
        "metadata": {
            "filter_type": filter_type,
            "parameters": params,
            "denominator_rule": denominator_rule,
            "denominator_cases": denominator_cases,
            "input_cases": input_cases,
            "original_case_count": original_case_count,
            "order_rule": (
                f"Sorted by {COL_TIMESTAMP} ascending per case; ties keep original log row order."
            ),
        },
        "summary": {
            "input_cases": input_cases,
            "matching_cases": matching_cases,
            "filtered_events": int(len(filtered_df)),
            "denominator_cases": denominator_cases,
            "percentage": percentage,
            "percentage_of_input": pct_input,
            "percentage_of_original": pct_original,
            "mean_cycle_time_days": mean_cycle_time_days,
        },
        "case_ids": matching_case_ids,
        "evidence": evidence_df,
        "per_case": trace_stats,
        "filtered_df": filtered_df,
    }
