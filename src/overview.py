"""F02 / Stage 2 — Dynamic Event Log Overview & General-Purpose Statistics.

Provides two public entry points over any valid XES DataFrame / EventLog:
1. ``build_statistics(df)`` — Stage 2 general-purpose contract (`StatisticsResult`
   in ``src/contracts.py``): returns ``summary``, ``activities`` (with per-activity
   event count, distinct case count, and mean cycle time of related cases),
   ``resources`` (dynamic resource statistics when ``org:resource`` exists, or
   an empty schema-valid DataFrame otherwise), and ``per_case``.
2. ``compute_overview(log)`` — Stage 1 5-key contract preserved for full
   backward compatibility and regression testing.

Original input DataFrames are never mutated in-place.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.constants import (
    COL_ACTIVITY,
    COL_CASE_ID,
    COL_LIFECYCLE,
    COL_RESOURCE,
    COL_TIMESTAMP,
    DEFAULT_MISSING_RESOURCE_TOKENS,
)
from src.data_loader import (
    COL_UTC_OFFSET_MINUTES,
    INTERNAL_COLUMNS,
    OPTIONAL_KEY_COLUMNS,
    REQUIRED_COLUMNS,
    EventLogValidationError,
    LoadedEventLog,
    _coerce_to_dataframe,
    _parse_timestamps_utc,
    inspect_case_attributes,
)

# Stage 1 backward-compatible columns
ACTIVITY_FREQ_COLUMNS: list[str] = [
    COL_ACTIVITY,
    "event_count",
    "event_percentage",
    "case_count",
    "case_percentage",
]

# Stage 2 dynamic activity & resource statistics columns
ACTIVITY_STATS_COLUMNS: list[str] = [
    COL_ACTIVITY,
    "event_count",
    "event_percentage",
    "case_count",
    "case_percentage",
    "mean_cycle_time_days",
]

RESOURCE_STATS_COLUMNS: list[str] = [
    COL_RESOURCE,
    "event_count",
    "event_percentage",
    "case_count",
    "case_percentage",
    "mean_cycle_time_days",
]

LIFECYCLE_FREQ_COLUMNS: list[str] = [
    COL_LIFECYCLE,
    "event_count",
    "event_percentage",
]

ATTRIBUTE_SUMMARY_COLUMNS: list[str] = [
    "attribute",
    "scope",
    "dtype",
    "non_null_count",
    "missing_count",
    "missing_percentage",
    "unique_count",
    "is_required",
    "is_key_optional",
]

PER_CASE_COLUMNS: list[str] = [
    COL_CASE_ID,
    "event_count",
    "first_event",
    "last_event",
    "cycle_time_days",
    "cycle_time_hours",
    "cycle_time_seconds",
    "first_activity",
    "last_activity",
]

STAGE2_PER_CASE_COLUMNS: list[str] = [
    COL_CASE_ID,
    "event_count",
    "first_event",
    "last_event",
    "cycle_time_days",
    "first_activity",
    "last_activity",
]

VARIANT_STATS_COLUMNS: list[str] = [
    "rank",
    "variant",
    "case_count",
    "case_percentage",
]

VARIANT_STATS_WITH_CASES_COLUMNS: list[str] = [
    *VARIANT_STATS_COLUMNS,
    "case_ids",
]

CASE_VARIANT_COLUMNS: list[str] = [
    COL_CASE_ID,
    "rank",
    "variant",
    "variant_tuple",
    "event_count",
]

VARIANT_SEPARATOR: str = " -> "
VARIANT_TIE_BREAKER_RULE: str = (
    "Sorted by case_count descending; ties broken lexicographically by activity tuple ascending."
)


def _build_attribute_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Summarize every column present in the event log DataFrame (including timezone offset)."""
    total_rows = len(df)
    rows: list[dict[str, Any]] = []
    for col in df.columns:
        col_name = str(col)
        series = df[col]
        non_null = int(series.notna().sum())
        missing = total_rows - non_null
        missing_pct = round((missing / total_rows) * 100.0, 2) if total_rows > 0 else 0.0
        unique_cnt = int(series.nunique(dropna=True)) if total_rows > 0 else 0
        rows.append(
            {
                "attribute": col_name,
                "scope": "case" if col_name.startswith("case:") else "event",
                "dtype": str(series.dtype),
                "non_null_count": non_null,
                "missing_count": missing,
                "missing_percentage": missing_pct,
                "unique_count": unique_cnt,
                "is_required": col_name in REQUIRED_COLUMNS,
                "is_key_optional": col_name in OPTIONAL_KEY_COLUMNS,
            }
        )
    return (
        pd.DataFrame(rows, columns=ATTRIBUTE_SUMMARY_COLUMNS)
        if rows
        else pd.DataFrame(columns=ATTRIBUTE_SUMMARY_COLUMNS)
    )


def _build_overview_metrics_table(summary: dict[str, Any], precision: int) -> pd.DataFrame:
    """Build a flat key-value DataFrame of headline overview KPIs for UI/CSV export."""
    def _fmt_float(val: float | None) -> Any:
        return round(val, precision) if val is not None else None

    rows = [
        {"metric": "Total Cases", "value": summary["total_cases"], "unit": "cases"},
        {"metric": "Total Events", "value": summary["total_events"], "unit": "events"},
        {"metric": "Unique Activities", "value": summary["unique_activities"], "unit": "activities"},
        {"metric": "Process Variants", "value": summary.get("variant_count", 0), "unit": "variants"},
        {
            "metric": "Unique Resources",
            "value": summary["unique_resources"],
            "unit": "resources",
        },
        {
            "metric": "Start Timestamp (UTC)",
            "value": str(summary["start_timestamp"]) if summary["start_timestamp"] is not None else None,
            "unit": "timestamp",
        },
        {
            "metric": "End Timestamp (UTC)",
            "value": str(summary["end_timestamp"]) if summary["end_timestamp"] is not None else None,
            "unit": "timestamp",
        },
        {"metric": "Log Time Span", "value": _fmt_float(summary["log_span_days"]), "unit": "days"},
        {
            "metric": "Mean Cycle Time",
            "value": _fmt_float(summary["mean_cycle_time_days"]),
            "unit": "days",
        },
        {
            "metric": "Median Cycle Time",
            "value": _fmt_float(summary["median_cycle_time_days"]),
            "unit": "days",
        },
        {
            "metric": "Min Cycle Time",
            "value": _fmt_float(summary["min_cycle_time_days"]),
            "unit": "days",
        },
        {
            "metric": "Max Cycle Time",
            "value": _fmt_float(summary["max_cycle_time_days"]),
            "unit": "days",
        },
        {
            "metric": "Std Dev Cycle Time",
            "value": _fmt_float(summary["std_cycle_time_days"]),
            "unit": "days",
        },
        {
            "metric": "Mean Events per Case",
            "value": _fmt_float(summary["mean_events_per_case"]),
            "unit": "events/case",
        },
    ]
    return pd.DataFrame(rows, columns=["metric", "value", "unit"])


def _validate_required_values(df: pd.DataFrame) -> pd.Series:
    """Validate non-empty Case ID, Activity, and parseable UTC Timestamp without mutating `df`."""
    case_series = df[COL_CASE_ID]
    bad_case_mask = case_series.isna() | case_series.astype("string").str.strip().eq("")
    if bad_case_mask.any():
        bad_count = int(bad_case_mask.sum())
        raise EventLogValidationError(
            f"Terdapat {bad_count:,} event dengan nilai '{COL_CASE_ID}' kosong atau hilang."
        )

    act_series = df[COL_ACTIVITY]
    bad_act_mask = act_series.isna() | act_series.astype("string").str.strip().eq("")
    if bad_act_mask.any():
        bad_count = int(bad_act_mask.sum())
        raise EventLogValidationError(
            f"Terdapat {bad_count:,} event dengan nilai '{COL_ACTIVITY}' kosong atau hilang."
        )

    ts_parsed = _parse_timestamps_utc(df[COL_TIMESTAMP])
    if ts_parsed.isna().any():
        bad_count = int(ts_parsed.isna().sum())
        raise EventLogValidationError(
            f"Terdapat {bad_count:,} event dengan nilai '{COL_TIMESTAMP}' tidak valid."
        )
    return ts_parsed


def _compute_group_statistics(
    work: pd.DataFrame,
    group_col: str,
    output_col: str,
    case_durations: pd.Series,
    total_events: int,
    total_cases: int,
    precision: int,
) -> pd.DataFrame:
    """Vectorized event count, distinct case count, and related-case mean cycle time."""
    output_columns = [
        output_col,
        "event_count",
        "event_percentage",
        "case_count",
        "case_percentage",
        "mean_cycle_time_days",
    ]
    if work.empty:
        return pd.DataFrame(columns=output_columns)

    event_counts = (
        work.groupby(group_col, sort=False)
        .size()
        .rename("event_count")
        .reset_index()
    )

    distinct_pairs = work[[group_col, "_case_str"]].drop_duplicates()
    distinct_pairs = distinct_pairs.assign(
        _case_duration=distinct_pairs["_case_str"].map(case_durations)
    )
    case_stats = (
        distinct_pairs.groupby(group_col, sort=False)
        .agg(
            case_count=("_case_str", "size"),
            mean_cycle_time_days=("_case_duration", "mean"),
        )
        .reset_index()
    )

    merged = event_counts.merge(case_stats, on=group_col, how="left").rename(
        columns={group_col: output_col}
    )
    merged["event_percentage"] = (
        (merged["event_count"] / total_events) * 100.0
    ).round(precision)
    merged["case_percentage"] = (
        (merged["case_count"] / total_cases) * 100.0
    ).round(precision)
    merged["mean_cycle_time_days"] = merged["mean_cycle_time_days"].round(precision)

    return (
        merged[output_columns]
        .sort_values(
            by=["event_count", output_col],
            ascending=[False, True],
            kind="mergesort",
        )
        .reset_index(drop=True)
    )


def _prepare_sorted_work(df: pd.DataFrame) -> pd.DataFrame:
    """Validate required fields and sort events deterministically per case (UTC + XES tie-breaker)."""
    ts_parsed = _validate_required_values(df)
    work = pd.DataFrame(
        {
            "_case_str": df[COL_CASE_ID].astype(str).to_numpy(),
            "_activity": df[COL_ACTIVITY].astype("string").str.strip().fillna("").to_numpy(),
            "_ts_parsed": ts_parsed.to_numpy(),
            "_orig_pos": range(len(df)),
        }
    )
    return work.sort_values(
        by=["_case_str", "_ts_parsed", "_orig_pos"],
        kind="mergesort",
    )


def _compute_variant_ranking_from_sorted_work(
    sorted_work: pd.DataFrame,
    *,
    precision: int = 4,
) -> dict[str, Any]:
    """Compute both the shared ``VariantRanking`` dict (for Dian's ``variant_top``)
    and the ranked ``variants`` DataFrame table (for ``build_statistics`` / GUI).
    """
    if sorted_work.empty:
        empty_table = pd.DataFrame(columns=VARIANT_STATS_COLUMNS)
        empty_table.attrs["total_cases"] = 0
        empty_table.attrs["variant_count"] = 0
        empty_table.attrs["separator"] = VARIANT_SEPARATOR
        empty_table.attrs["tie_breaker_rule"] = VARIANT_TIE_BREAKER_RULE
        return {
            "variants": [],
            "tie_breaker": VARIANT_TIE_BREAKER_RULE,
            "table": empty_table,
            "total_cases": 0,
            "variant_count": 0,
        }

    cases_arr = sorted_work["_case_str"].to_numpy()
    acts_arr = sorted_work["_activity"].to_numpy()
    change_idx = np.flatnonzero(cases_arr[1:] != cases_arr[:-1]) + 1

    boundaries = np.empty(len(change_idx) + 2, dtype=np.intp)
    boundaries[0] = 0
    boundaries[1:-1] = change_idx
    boundaries[-1] = len(cases_arr)

    acts_list: list[str] = acts_arr.tolist()
    unique_cases_list: list[str] = cases_arr[boundaries[:-1]].tolist()
    total_cases = len(unique_cases_list)

    variant_cases: dict[tuple[str, ...], list[str]] = {}
    for idx, cid in enumerate(unique_cases_list):
        start = int(boundaries[idx])
        end = int(boundaries[idx + 1])
        v_tuple = tuple(acts_list[start:end])
        bucket = variant_cases.get(v_tuple)
        if bucket is None:
            variant_cases[v_tuple] = [cid]
        else:
            bucket.append(cid)

    # Sort by frequency descending; break ties lexicographically by exact activity tuple
    sorted_items = sorted(
        variant_cases.items(),
        key=lambda item: (-len(item[1]), item[0]),
    )

    ranked_entries: list[dict[str, Any]] = []
    table_rows: list[dict[str, Any]] = []

    for rank, (v_tuple, cids) in enumerate(sorted_items, start=1):
        variant_str = VARIANT_SEPARATOR.join(v_tuple)
        count = len(cids)
        pct = round((count / total_cases) * 100.0, precision)
        ranked_entries.append(
            {
                "rank": rank,
                "variant": v_tuple,
                "variant_label": variant_str,
                "case_ids": list(cids),
                "case_count": count,
                "case_percentage": pct,
            }
        )
        table_rows.append(
            {
                "rank": rank,
                "variant": variant_str,
                "case_count": count,
                "case_percentage": pct,
            }
        )

    variants_df = pd.DataFrame(table_rows, columns=VARIANT_STATS_COLUMNS)
    variants_df.attrs["total_cases"] = total_cases
    variants_df.attrs["variant_count"] = len(sorted_items)
    variants_df.attrs["separator"] = VARIANT_SEPARATOR
    variants_df.attrs["tie_breaker_rule"] = VARIANT_TIE_BREAKER_RULE

    return {
        "variants": ranked_entries,
        "tie_breaker": VARIANT_TIE_BREAKER_RULE,
        "table": variants_df,
        "total_cases": total_cases,
        "variant_count": len(sorted_items),
    }


def compute_variants(
    log: Any,
    *,
    precision: int = 4,
) -> dict[str, Any]:
    """Compute unique process variants shared between Statistics and `variant_top` filter.

    Implements the ``VariantRanking`` contract in ``docs/uas_contract.md``:
    - Variant = ordered sequence (`tuple[str, ...]`) of ``concept:name`` per case,
      sorted ascending by UTC ``time:timestamp`` with original row order as tie-breaker.
    - Ranked by frequency (`case_count`) descending, then lexicographically by activity
      tuple ascending on ties.
    - Never mutates the input DataFrame.

    Returns
    -------
    dict[str, Any]
        Dictionary conforming to ``VariantRanking``:
        - ``variants``: list of ``RankedVariant`` dicts with ``variant: tuple[str, ...]``,
          ``case_ids: list[str]``, ``rank: int``, ``case_count: int``,
          ``case_percentage: float``, and ``variant_label: str``.
        - ``tie_breaker``: human-readable tie-breaking rule string for filter metadata.
        - ``table``: ``pd.DataFrame`` with columns
          ``["rank", "variant", "case_count", "case_percentage"]``.
        - ``total_cases``: total unique cases in the log.
        - ``variant_count``: total unique process variants.
    """
    if precision < 0:
        raise ValueError("precision harus >= 0.")

    df = _coerce_to_dataframe(log, copy=False)
    missing_cols = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_cols:
        raise EventLogValidationError(
            f"Atribut dataset tidak ditemukan: {', '.join(missing_cols)}"
        )

    if df.empty:
        return _compute_variant_ranking_from_sorted_work(
            pd.DataFrame(),
            precision=precision,
        )

    sorted_work = _prepare_sorted_work(df)
    return _compute_variant_ranking_from_sorted_work(
        sorted_work,
        precision=precision,
    )


def build_variants_table(log: Any, *, precision: int = 4) -> pd.DataFrame:
    """Return the ranked variants DataFrame (rank, variant, case_count, case_percentage)."""
    return compute_variants(log, precision=precision)["table"]


def compute_case_variants(log: Any) -> pd.DataFrame:
    """Map every case in `log` to its variant string, activity tuple, event count, and rank."""
    ranking = compute_variants(log)
    if not ranking["variants"]:
        return pd.DataFrame(columns=CASE_VARIANT_COLUMNS)

    rows: list[dict[str, Any]] = []
    for entry in ranking["variants"]:
        rank = int(entry["rank"])
        v_tup = entry["variant"]
        v_str = str(entry["variant_label"])
        ev_cnt = len(v_tup)
        for cid in entry["case_ids"]:
            rows.append(
                {
                    COL_CASE_ID: cid,
                    "rank": rank,
                    "variant": v_str,
                    "variant_tuple": v_tup,
                    "event_count": ev_cnt,
                }
            )
    return (
        pd.DataFrame(rows, columns=CASE_VARIANT_COLUMNS)
        .sort_values(by=COL_CASE_ID, kind="mergesort")
        .reset_index(drop=True)
    )


def build_statistics(log: Any, *, precision: int = 4) -> dict[str, Any]:
    """Compute Stage 2 dynamic general-purpose statistics for any XES DataFrame.

    Never hard-codes dataset names, activity names, or resource names, and never
    mutates the input DataFrame in-place.

    Parameters
    ----------
    log : pd.DataFrame | LoadedEventLog | EventLog
        Active event log (full log or `filtered_df` from `apply_filter`).
    precision : int, default 4
        Decimal places for rounded float metrics.

    Returns
    -------
    StatisticsResult
        Dictionary with mandatory Stage 2 contract keys:
        - ``summary``: Dataset-level KPIs, timestamp bounds, cycle time stats,
          optional attribute availability flags, and helper summary tables.
        - ``activities``: Per-activity event count, case count, percentages, and
          mean cycle time of cases containing the activity.
        - ``resources``: Per-resource event count, case count, percentages, and
          mean cycle time of cases touched by the resource (empty schema-valid
          DataFrame if ``org:resource`` is absent or has no valid values).
        - ``per_case``: Per-case event count, start/end timestamps, full-trace
          cycle time in days, and first/last activities.
    """
    if precision < 0:
        raise ValueError("precision harus >= 0.")

    file_name: str | None = None
    file_path: str | None = None
    if isinstance(log, LoadedEventLog):
        file_name = log.file_name
        file_path = log.file_path

    df = _coerce_to_dataframe(log, copy=False)

    # Validate required schema (empty schema-valid DataFrames are allowed per Rule 9)
    missing_cols = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_cols:
        raise EventLogValidationError(
            f"Atribut dataset tidak ditemukan: {', '.join(missing_cols)}"
        )

    has_lifecycle = COL_LIFECYCLE in df.columns
    has_resource = COL_RESOURCE in df.columns
    has_timezone_offset = (
        COL_UTC_OFFSET_MINUTES in df.columns and bool(df[COL_UTC_OFFSET_MINUTES].notna().all())
    )
    case_attribute_types, case_attribute_details = inspect_case_attributes(df)
    case_attributes = list(case_attribute_types.keys())
    attribute_summary = _build_attribute_summary(df)

    if df.empty:
        empty_activities = pd.DataFrame(columns=ACTIVITY_STATS_COLUMNS)
        empty_resources = pd.DataFrame(columns=RESOURCE_STATS_COLUMNS)
        empty_ranking = _compute_variant_ranking_from_sorted_work(
            pd.DataFrame(), precision=precision
        )
        empty_variants = empty_ranking["table"]
        empty_lifecycles = pd.DataFrame(columns=LIFECYCLE_FREQ_COLUMNS)
        empty_summary: dict[str, Any] = {
            "total_cases": 0,
            "total_events": 0,
            "unique_activities": 0,
            "variant_count": 0,
            "variant_tie_breaker": empty_ranking["tie_breaker"],
            "unique_resources": 0 if has_resource else None,
            "missing_resource_events": 0,
            "has_lifecycle": has_lifecycle,
            "has_resource": has_resource,
            "has_timezone_offset": has_timezone_offset,
            "lifecycle_transitions": [],
            "lifecycle_values": [],
            "case_attributes": case_attributes,
            "case_attribute_types": case_attribute_types,
            "case_attribute_details": case_attribute_details,
            "start_timestamp": None,
            "end_timestamp": None,
            "log_span_days": None,
            "mean_cycle_time_days": None,
            "median_cycle_time_days": None,
            "min_cycle_time_days": None,
            "max_cycle_time_days": None,
            "std_cycle_time_days": None,
            "mean_events_per_case": None,
            "min_events_per_case": None,
            "max_events_per_case": None,
            "duration_unit": "days",
            "precision_digits": precision,
            "file_name": file_name,
            "file_path": file_path,
            "lifecycle_frequencies": empty_lifecycles,
            "attribute_summary": attribute_summary,
        }
        empty_summary["overview_metrics"] = _build_overview_metrics_table(
            empty_summary, precision
        )
        return {
            "summary": empty_summary,
            "activities": empty_activities,
            "resources": empty_resources,
            "variants": empty_variants,
            "per_case": pd.DataFrame(columns=STAGE2_PER_CASE_COLUMNS),
        }

    ts_parsed = _validate_required_values(df)

    work = pd.DataFrame(
        {
            "_case_str": df[COL_CASE_ID].astype(str).str.strip(),
            "_activity": df[COL_ACTIVITY].astype(str).str.strip(),
            "_ts_parsed": ts_parsed,
            "_orig_pos": range(len(df)),
        }
    )

    sorted_work = work.sort_values(
        by=["_case_str", "_ts_parsed", "_orig_pos"],
        kind="mergesort",
    )
    variant_ranking = _compute_variant_ranking_from_sorted_work(
        sorted_work, precision=precision
    )
    variants_df = variant_ranking["table"]

    # 1. Per-case durations on full trace of each case in `df`
    per_case = (
        sorted_work.groupby("_case_str", sort=False)
        .agg(
            event_count=("_activity", "size"),
            first_event=("_ts_parsed", "first"),
            last_event=("_ts_parsed", "last"),
            first_activity=("_activity", "first"),
            last_activity=("_activity", "last"),
        )
        .reset_index()
        .rename(columns={"_case_str": COL_CASE_ID})
    )
    per_case["cycle_time_days"] = (
        (per_case["last_event"] - per_case["first_event"]).dt.total_seconds() / 86400.0
    )
    per_case = (
        per_case[STAGE2_PER_CASE_COLUMNS]
        .sort_values(by=COL_CASE_ID, kind="mergesort")
        .reset_index(drop=True)
    )

    total_cases = int(len(per_case))
    total_events = int(len(df))
    case_duration_map = per_case.set_index(COL_CASE_ID)["cycle_time_days"]

    # 2. Dynamic per-activity statistics
    activities_df = _compute_group_statistics(
        work=work,
        group_col="_activity",
        output_col=COL_ACTIVITY,
        case_durations=case_duration_map,
        total_events=total_events,
        total_cases=total_cases,
        precision=precision,
    )

    # 3. Dynamic per-resource statistics (only if `org:resource` exists)
    unique_resources: int | None = None
    missing_resource_events = 0
    if has_resource:
        res_clean = df[COL_RESOURCE].astype("string").str.strip()
        res_missing_mask = df[COL_RESOURCE].isna() | res_clean.str.lower().isin(
            DEFAULT_MISSING_RESOURCE_TOKENS
        )
        missing_resource_events = int(res_missing_mask.sum())
        valid_mask = (~res_missing_mask).to_numpy()
        if valid_mask.any():
            res_work = pd.DataFrame(
                {
                    "_resource": res_clean.loc[valid_mask].astype(str).to_numpy(),
                    "_case_str": work.loc[valid_mask, "_case_str"].to_numpy(),
                }
            )
            resources_df = _compute_group_statistics(
                work=res_work,
                group_col="_resource",
                output_col=COL_RESOURCE,
                case_durations=case_duration_map,
                total_events=total_events,
                total_cases=total_cases,
                precision=precision,
            )
            unique_resources = int(len(resources_df))
        else:
            resources_df = pd.DataFrame(columns=RESOURCE_STATS_COLUMNS)
            unique_resources = 0
    else:
        resources_df = pd.DataFrame(columns=RESOURCE_STATS_COLUMNS)

    # 4. Lifecycle frequencies (if available)
    if has_lifecycle:
        lc_clean = df[COL_LIFECYCLE].astype("string").str.strip()
        lc_valid = lc_clean.loc[df[COL_LIFECYCLE].notna() & lc_clean.ne("")]
        lc_counts = lc_valid.value_counts(dropna=True)
        lifecycle_df = pd.DataFrame(
            {
                COL_LIFECYCLE: lc_counts.index.astype(str),
                "event_count": lc_counts.values.astype(int),
                "event_percentage": ((lc_counts.values / total_events) * 100.0).round(precision),
            },
            columns=LIFECYCLE_FREQ_COLUMNS,
        ).reset_index(drop=True)
        lifecycle_transitions = sorted(lifecycle_df[COL_LIFECYCLE].tolist())
    else:
        lifecycle_df = pd.DataFrame(columns=LIFECYCLE_FREQ_COLUMNS)
        lifecycle_transitions = []

    # 5. Scalar summary metrics
    start_ts = per_case["first_event"].min()
    end_ts = per_case["last_event"].max()
    log_span_days = round(float((end_ts - start_ts).total_seconds() / 86400.0), precision)

    durations = per_case["cycle_time_days"]
    mean_days = round(float(durations.mean()), precision)
    median_days = round(float(durations.median()), precision)
    min_days = round(float(durations.min()), precision)
    max_days = round(float(durations.max()), precision)
    std_days = (
        round(float(durations.std(ddof=1)), precision)
        if total_cases > 1
        else 0.0
    )

    event_counts = per_case["event_count"]
    mean_events_per_case = round(float(event_counts.mean()), precision)
    min_events_per_case = int(event_counts.min())
    max_events_per_case = int(event_counts.max())

    summary: dict[str, Any] = {
        "total_cases": total_cases,
        "total_events": total_events,
        "unique_activities": int(len(activities_df)),
        "variant_count": int(variant_ranking["variant_count"]),
        "variant_tie_breaker": variant_ranking["tie_breaker"],
        "unique_resources": unique_resources,
        "missing_resource_events": missing_resource_events,
        "has_lifecycle": has_lifecycle,
        "has_resource": has_resource,
        "has_timezone_offset": has_timezone_offset,
        "lifecycle_transitions": lifecycle_transitions,
        "lifecycle_values": list(lifecycle_transitions),
        "case_attributes": case_attributes,
        "case_attribute_types": case_attribute_types,
        "case_attribute_details": case_attribute_details,
        "start_timestamp": start_ts,
        "end_timestamp": end_ts,
        "log_span_days": log_span_days,
        "mean_cycle_time_days": mean_days,
        "median_cycle_time_days": median_days,
        "min_cycle_time_days": min_days,
        "max_cycle_time_days": max_days,
        "std_cycle_time_days": std_days,
        "mean_events_per_case": mean_events_per_case,
        "min_events_per_case": min_events_per_case,
        "max_events_per_case": max_events_per_case,
        "duration_unit": "days",
        "precision_digits": precision,
        "file_name": file_name,
        "file_path": file_path,
        "lifecycle_frequencies": lifecycle_df,
        "attribute_summary": attribute_summary,
    }
    summary["overview_metrics"] = _build_overview_metrics_table(summary, precision)

    return {
        "summary": summary,
        "activities": activities_df,
        "resources": resources_df,
        "variants": variants_df,
        "per_case": per_case,
    }


def compute_overview(log: Any, *, precision: int = 4) -> dict[str, Any]:
    """Compute Stage 1 F02 Event Log Overview (5-key contract preserved for regression)."""
    if precision < 0:
        raise ValueError("precision harus >= 0.")

    file_name: str | None = None
    file_path: str | None = None
    file_meta: dict[str, Any] | None = None
    if isinstance(log, LoadedEventLog):
        file_name = log.file_name
        file_path = log.file_path
        file_meta = log.to_metadata_dict()

    df = _coerce_to_dataframe(log, copy=False)

    metadata: dict[str, Any] = {
        "exercise": "overview",
        "feature": "F02",
        "title": "Event Log Overview & Basic Statistics",
        "duration_unit": "days",
        "precision_digits": precision,
        "duration_rule": (
            "Case duration = last event timestamp - first event timestamp on the "
            "original trace (without dropping any events)."
        ),
        "order_rule": (
            f"Sorted by {COL_TIMESTAMP} ascending per case; ties keep original XES event order."
        ),
        "file_name": file_name,
        "file_path": file_path,
        "file_metadata": file_meta,
    }

    if not (df.empty and len(df.columns) == 0):
        missing_cols = [col for col in REQUIRED_COLUMNS if col not in df.columns]
        if missing_cols:
            raise ValueError(
                f"Atribut dataset tidak ditemukan: {', '.join(missing_cols)}"
            )

    has_lifecycle = COL_LIFECYCLE in df.columns
    has_resource = COL_RESOURCE in df.columns
    attribute_summary = _build_attribute_summary(df)

    if df.empty:
        empty_activities = pd.DataFrame(columns=ACTIVITY_FREQ_COLUMNS)
        empty_lifecycles = pd.DataFrame(columns=LIFECYCLE_FREQ_COLUMNS)
        empty_variants = pd.DataFrame(columns=VARIANT_STATS_COLUMNS)
        empty_summary: dict[str, Any] = {
            "total_cases": 0,
            "total_events": 0,
            "unique_activities": 0,
            "variant_count": 0,
            "unique_resources": 0 if has_resource else None,
            "has_lifecycle": has_lifecycle,
            "has_resource": has_resource,
            "lifecycle_transitions": [],
            "start_timestamp": None,
            "end_timestamp": None,
            "log_span_days": None,
            "mean_cycle_time_days": None,
            "median_cycle_time_days": None,
            "min_cycle_time_days": None,
            "max_cycle_time_days": None,
            "std_cycle_time_days": None,
            "mean_events_per_case": None,
            "min_events_per_case": None,
            "max_events_per_case": None,
            "duration_unit": "days",
            "precision_digits": precision,
            "activity_frequencies": empty_activities,
            "lifecycle_frequencies": empty_lifecycles,
            "variants": empty_variants,
            "attribute_summary": attribute_summary,
        }
        empty_summary["overview_metrics"] = _build_overview_metrics_table(
            empty_summary, precision
        )
        return {
            "metadata": metadata,
            "summary": empty_summary,
            "case_ids": [],
            "evidence": empty_activities.copy(),
            "per_case": pd.DataFrame(columns=PER_CASE_COLUMNS),
        }

    stats = build_statistics(df, precision=precision)
    s2_summary = stats["summary"]

    # Stage 1 compatibility: 5-column activity_frequencies with 2-decimal percentages
    act_stats = stats["activities"][ACTIVITY_FREQ_COLUMNS].copy()
    act_stats["event_percentage"] = act_stats["event_percentage"].round(2)
    act_stats["case_percentage"] = act_stats["case_percentage"].round(2)

    lc_df = s2_summary["lifecycle_frequencies"].copy()
    if not lc_df.empty:
        lc_df["event_percentage"] = lc_df["event_percentage"].round(2)

    per_case = stats["per_case"].copy()
    per_case["cycle_time_seconds"] = (
        per_case["last_event"] - per_case["first_event"]
    ).dt.total_seconds()
    per_case["cycle_time_hours"] = per_case["cycle_time_seconds"] / 3600.0
    per_case = per_case[PER_CASE_COLUMNS]

    case_ids = per_case[COL_CASE_ID].tolist()

    summary: dict[str, Any] = {
        "total_cases": s2_summary["total_cases"],
        "total_events": s2_summary["total_events"],
        "unique_activities": s2_summary["unique_activities"],
        "variant_count": s2_summary["variant_count"],
        "unique_resources": s2_summary["unique_resources"],
        "has_lifecycle": has_lifecycle,
        "has_resource": has_resource,
        "lifecycle_transitions": s2_summary["lifecycle_transitions"],
        "start_timestamp": s2_summary["start_timestamp"],
        "end_timestamp": s2_summary["end_timestamp"],
        "log_span_days": s2_summary["log_span_days"],
        "mean_cycle_time_days": s2_summary["mean_cycle_time_days"],
        "median_cycle_time_days": s2_summary["median_cycle_time_days"],
        "min_cycle_time_days": s2_summary["min_cycle_time_days"],
        "max_cycle_time_days": s2_summary["max_cycle_time_days"],
        "std_cycle_time_days": s2_summary["std_cycle_time_days"],
        "mean_events_per_case": s2_summary["mean_events_per_case"],
        "min_events_per_case": s2_summary["min_events_per_case"],
        "max_events_per_case": s2_summary["max_events_per_case"],
        "duration_unit": "days",
        "precision_digits": precision,
        "activity_frequencies": act_stats,
        "lifecycle_frequencies": lc_df,
        "variants": stats["variants"],
        "attribute_summary": attribute_summary,
    }
    summary["overview_metrics"] = _build_overview_metrics_table(summary, precision)

    return {
        "metadata": metadata,
        "summary": summary,
        "case_ids": case_ids,
        "evidence": act_stats.copy(),
        "per_case": per_case,
    }


def filter_case_durations(
    per_case: pd.DataFrame,
    *,
    search_query: str = "",
    min_days: float | None = None,
    max_days: float | None = None,
    sort_by: str = COL_CASE_ID,
    ascending: bool = True,
) -> pd.DataFrame:
    """Filter and sort the per-case duration table for GUI search/exploration."""
    if per_case.empty:
        return per_case.copy()

    if COL_CASE_ID not in per_case.columns or "cycle_time_days" not in per_case.columns:
        raise ValueError(
            f"Tabel per_case harus memiliki kolom '{COL_CASE_ID}' dan 'cycle_time_days'."
        )

    mask = pd.Series(True, index=per_case.index)
    query = search_query.strip()
    if query:
        mask &= per_case[COL_CASE_ID].astype(str).str.contains(
            query, case=False, na=False, regex=False
        )
    if min_days is not None:
        mask &= per_case["cycle_time_days"] >= float(min_days)
    if max_days is not None:
        mask &= per_case["cycle_time_days"] <= float(max_days)

    filtered = per_case.loc[mask].copy()
    if sort_by in filtered.columns and not filtered.empty:
        filtered = filtered.sort_values(
            by=sort_by, ascending=ascending, kind="mergesort"
        )
    return filtered.reset_index(drop=True)


def format_duration(
    days: float | None,
    *,
    unit: str = "days",
    precision: int = 2,
) -> str:
    """Format a cycle time duration in days, hours, or seconds with clear unit label."""
    if days is None or pd.isna(days):
        return "-"

    unit_lower = unit.strip().lower()
    if unit_lower in ("day", "days", "hari"):
        return f"{days:.{precision}f} hari"
    if unit_lower in ("hour", "hours", "jam"):
        return f"{days * 24.0:.{precision}f} jam"
    if unit_lower in ("second", "seconds", "detik"):
        return f"{days * 86400.0:.{precision}f} detik"
    raise ValueError(f"Satuan durasi tidak dikenal: '{unit}'.")


# Convenience aliases
analyze_overview = compute_overview
build_overview = compute_overview
