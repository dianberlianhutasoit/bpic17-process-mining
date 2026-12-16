"""Generic case-level and event-level filters for an active process mining log."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from numbers import Integral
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
from src.contracts import COL_UTC_OFFSET_MINUTES, FilterMetadata, FilterResult, VariantRanking

EVENT_FILTER_TYPES = frozenset({"event_activity", "event_lifecycle"})
LEGACY_FILTER_TYPES = frozenset(
    {"contains", "ends_with", "repeated", "same_resource", "eventually"}
)
ACTIVITY_CASE_FILTER_TYPES = LEGACY_FILTER_TYPES | {"starts_with"}
SUPPORTED_FILTER_TYPES = EVENT_FILTER_TYPES | ACTIVITY_CASE_FILTER_TYPES | {
    "case_attribute", "time_range", "variant_top",
}

PER_CASE_BASE_COLUMNS = [COL_CASE_ID, "event_count", "first_event", "last_event", "cycle_time_days"]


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


def _require_value_list(spec: Mapping[str, Any], field: str) -> list[Any]:
    values = spec.get(field)
    if not isinstance(values, (list, tuple)) or not values:
        raise ValueError(f"Filter parameter '{field}' must be a non-empty list or tuple.")
    return list(values)


def _decimal_number(value: Any) -> Decimal | None:
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _parse_date(value: Any, field: str) -> date:
    message = f"Filter parameter '{field}' must be a valid date in YYYY-MM-DD format."
    if not isinstance(value, str):
        raise ValueError(message)
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(message) from exc
    if parsed.isoformat() != value:
        raise ValueError(message)
    return parsed


def _validate_spec(spec: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    if not isinstance(spec, Mapping):
        raise TypeError("Filter 'spec' must be a mapping/dictionary.")

    filter_type = spec.get("type")
    if not isinstance(filter_type, str) or filter_type not in SUPPORTED_FILTER_TYPES:
        allowed = ", ".join(sorted(SUPPORTED_FILTER_TYPES))
        raise ValueError(
            f"Unsupported filter type {filter_type!r}. Expected one of: {allowed}."
        )

    params: dict[str, Any] = {}
    if "negate" in spec:
        if not isinstance(spec["negate"], bool):
            raise ValueError("Filter parameter 'negate' must be a boolean.")
        if filter_type in EVENT_FILTER_TYPES:
            raise ValueError(f"Filter '{filter_type}' does not support 'negate'.")
        params["negate"] = spec["negate"]

    if filter_type in ACTIVITY_CASE_FILTER_TYPES:
        params["activity"] = _require_non_empty_str(spec.get("activity"), "activity")

    if filter_type in ("repeated", "same_resource"):
        params["min_count"] = _parse_min_count(spec.get("min_count"), default=2)
        params["lifecycle"] = _parse_lifecycle(spec.get("lifecycle"))
    elif filter_type == "eventually":
        params["second_activity"] = _require_non_empty_str(
            spec.get("second_activity"), "second_activity"
        )
    elif filter_type == "event_activity":
        if ("prefix" in spec) == ("activities" in spec):
            raise ValueError("Specify exactly one of 'prefix' or 'activities'.")
        if "prefix" in spec:
            _require_non_empty_str(spec["prefix"], "prefix")
            params["prefix"] = spec["prefix"]
        else:
            activities = _require_value_list(spec, "activities")
            for activity in activities:
                _require_non_empty_str(activity, "activities")
            params["activities"] = activities
    elif filter_type == "event_lifecycle":
        params["values"] = [
            _require_non_empty_str(value, "values")
            for value in _require_value_list(spec, "values")
        ]
    elif filter_type == "case_attribute":
        _require_non_empty_str(spec.get("attribute"), "attribute")
        params["attribute"] = spec["attribute"]
        if "values" in spec:
            if "min" in spec or "max" in spec:
                raise ValueError("Specify either 'values' or the 'min' and 'max' bounds.")
            values = _require_value_list(spec, "values")
            if any(
                not pd.api.types.is_scalar(value) or not isinstance(value, Hashable)
                or pd.isna(value) or (isinstance(value, str) and not value.strip())
                for value in values
            ):
                raise ValueError("Parameter 'values' must contain non-null, non-empty scalars.")
            params["values"] = values
        else:
            lower = _decimal_number(spec.get("min"))
            upper = _decimal_number(spec.get("max"))
            if lower is None or upper is None or lower > upper:
                raise ValueError("Finite numeric 'min' and 'max' with min <= max are required.")
            params.update(min=spec["min"], max=spec["max"])
    elif filter_type == "time_range":
        mode = spec.get("mode")
        if not isinstance(mode, str) or mode not in (
            "starts_in", "ends_in", "contained", "intersecting"
        ):
            raise ValueError("Parameter 'mode' must be starts_in, ends_in, contained, or intersecting.")
        start, end = _parse_date(spec.get("start"), "start"), _parse_date(spec.get("end"), "end")
        if start > end:
            raise ValueError("Parameter 'start' must be on or before 'end'.")
        params.update(mode=mode, start=spec["start"], end=spec["end"])
    elif filter_type == "variant_top":
        k = spec.get("k")
        if isinstance(k, bool) or not isinstance(k, Integral) or k < 1:
            raise ValueError("Filter parameter 'k' must be a positive integer.")
        params["k"] = int(k)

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


def _sort_trace_events(work: pd.DataFrame) -> pd.DataFrame:
    return work.sort_values(["_case_str", "_ts_parsed", "_orig_pos"], kind="mergesort")


def _matching_case_attributes(
    df: pd.DataFrame, work: pd.DataFrame, params: dict[str, Any]
) -> set[str]:
    attribute = params["attribute"]
    values = df[attribute].reset_index(drop=True)
    if "values" not in params:
        # Preserve invalid non-null values for the consistency check, including a
        # conflict between an invalid value and a valid number in the same case.
        def normalize(value: Any) -> Decimal | tuple[Any]:
            numeric = _decimal_number(value)
            return numeric if numeric is not None else (value,)

        values = values.map(normalize, na_action="ignore")

    grouped = values.groupby(work["_case_str"], sort=False)
    try:
        counts = grouped.nunique(dropna=True)
    except TypeError as exc:
        raise ValueError(f"Case attribute '{attribute}' must contain scalar values.") from exc
    conflicts = counts[counts > 1]
    if not conflicts.empty:
        raise ValueError(f"Conflicting values for '{attribute}' in case {min(conflicts.index)!r}.")

    case_values = grouped.first()
    if "values" in params:
        matches = case_values.isin(params["values"])
    else:
        lower, upper = _decimal_number(params["min"]), _decimal_number(params["max"])
        matches = case_values.map(lambda value: isinstance(value, Decimal) and lower <= value <= upper)
    return set(case_values.index[matches])


def _matching_time_range(
    df: pd.DataFrame, work: pd.DataFrame, params: dict[str, Any]
) -> set[str]:
    offsets = df[COL_UTC_OFFSET_MINUTES].astype(object).map(_decimal_number, na_action="ignore")
    offset_error = (
        f"'{COL_UTC_OFFSET_MINUTES}' must contain an original UTC offset "
        "in whole minutes between -1439 and 1439 for every event."
    )
    if not offsets.between(-1439, 1439, inclusive="both").all():
        raise ValueError(offset_error)
    offset_minutes = offsets.astype("int64")
    if not offsets.eq(offset_minutes).all():
        raise ValueError(offset_error)

    # Microsecond precision is sufficient for calendar dates with whole-minute
    # offsets and avoids overflow at the edges of the nanosecond timestamp range.
    utc_ts = work["_ts_parsed"].dt.as_unit("us").dt.tz_localize(None)
    local_ts = utc_ts + pd.to_timedelta(offset_minutes.to_numpy(), unit="min").as_unit("us")
    local_dates = local_ts.dt.date
    start, end = date.fromisoformat(params["start"]), date.fromisoformat(params["end"])
    mode = params["mode"]
    if mode in ("starts_in", "ends_in"):
        traces = _sort_trace_events(work).groupby("_case_str", sort=False)
        endpoints = traces.head(1) if mode == "starts_in" else traces.tail(1)
        within_dates = local_dates.loc[endpoints.index].between(start, end)
        return set(endpoints.loc[within_dates, "_case_str"])

    bounds = local_dates.groupby(work["_case_str"], sort=False).agg(["min", "max"])
    if mode == "contained":
        matches = bounds["min"].ge(start) & bounds["max"].le(end)
    else:  # intersecting, using the local calendar date envelope
        matches = bounds["min"].le(end) & bounds["max"].ge(start)
    return set(bounds.index[matches])


def _load_variant_ranking(df: pd.DataFrame) -> VariantRanking:
    from src import overview

    compute_variants = getattr(overview, "compute_variants", None)
    if not callable(compute_variants):
        raise ValueError(
            "Filter 'variant_top' requires src.overview.compute_variants(df) "
            "from the shared statistics module. This dependency is not available yet."
        )
    return compute_variants(df)


def apply_filter(
    df: pd.DataFrame,
    spec: Mapping[str, Any],
    *,
    original_case_count: int | None = None,
) -> FilterResult:
    """Apply a case-level or event-level filter to an active event log DataFrame.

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
    if filter_type == "event_lifecycle":
        required_cols.append(COL_LIFECYCLE)
    elif filter_type == "case_attribute" and params["attribute"] not in required_cols:
        required_cols.append(params["attribute"])
    elif filter_type == "time_range" and COL_UTC_OFFSET_MINUTES not in df.columns:
        raise ValueError(
            f"Filter 'time_range' requires '{COL_UTC_OFFSET_MINUTES}' with the original "
            "UTC offset for every event. The loader must preserve this column."
        )

    missing_cols = [col for col in required_cols if col not in df.columns]
    if missing_cols:
        raise ValueError(f"Missing required XES column(s): {', '.join(missing_cols)}")
    if df[COL_CASE_ID].hasnans:
        raise ValueError(f"Required XES column '{COL_CASE_ID}' contains missing Case IDs.")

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
            "_ts_parsed": ts_parsed.array,
        }
    )

    activity = params.get("activity")
    case_ids: set[str] = set()
    event_mask: pd.Series | None = None
    variant_tie_breaker: str | None = None
    evidence_indices: list[int] = []
    evidence_roles: dict[int, str] = {}
    extra_per_case: dict[str, dict[str, Any]] = {}

    if filter_type == "contains":
        matched_events = work.loc[work["_act_str"] == activity]
        case_ids = set(matched_events["_case_str"])
        counts = matched_events.groupby("_case_str", sort=False).size().to_dict()
        for cid, cnt in counts.items():
            extra_per_case[str(cid)] = {"match_count": int(cnt)}
        evidence_indices = matched_events.index.tolist()
        evidence_roles = {idx: f"contains:{activity}" for idx in evidence_indices}

    elif filter_type in ("starts_with", "ends_with"):
        traces = _sort_trace_events(work).groupby("_case_str", sort=False)
        first = filter_type == "starts_with"
        endpoints = traces.head(1) if first else traces.tail(1)
        matched = endpoints.loc[endpoints["_act_str"] == activity]
        case_ids = set(matched["_case_str"])
        evidence_indices = matched.index.tolist()
        role = "first_event" if first else "last_event"
        evidence_roles = {idx: f"{role}:{activity}" for idx in evidence_indices}

    elif filter_type == "event_activity":
        activities = df[COL_ACTIVITY].reset_index(drop=True)
        if "prefix" in params:
            event_mask = activities.astype("string").str.startswith(params["prefix"], na=False)
        else:
            event_mask = activities.isin(params["activities"])

    elif filter_type == "event_lifecycle":
        lifecycle = df[COL_LIFECYCLE].reset_index(drop=True).astype("string")
        event_mask = lifecycle.str.strip().str.casefold().isin(
            [value.casefold() for value in params["values"]]
        )

    elif filter_type == "case_attribute":
        case_ids = _matching_case_attributes(df, work, params)

    elif filter_type == "time_range":
        case_ids = _matching_time_range(df, work, params)

    elif filter_type == "variant_top":
        ranking = _load_variant_ranking(df)
        variant_tie_breaker = ranking["tie_breaker"]
        case_ids = {
            str(case_id)
            for variant in ranking["variants"][:params["k"]]
            for case_id in variant["case_ids"]
        }

    elif filter_type == "repeated":
        min_count = params["min_count"]
        lifecycle = params["lifecycle"]
        mask = work["_act_str"] == activity
        if lifecycle is not None:
            lc_series = df[COL_LIFECYCLE].astype("string").str.strip().str.lower().fillna("")
            mask = mask & (lc_series == lifecycle.lower()).to_numpy()

        candidates = work.loc[mask]
        counts = candidates.groupby("_case_str", sort=False).size()
        qualifying = counts.loc[counts >= min_count]
        case_ids = set(qualifying.index)
        for cid, cnt in qualifying.items():
            extra_per_case[str(cid)] = {"match_count": int(cnt)}

        ev_df = candidates.loc[candidates["_case_str"].isin(case_ids)]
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
        resources = df[COL_RESOURCE].iloc[candidates.index.to_numpy()]
        candidates["_valid_res"] = _normalize_resource_series(
            resources.set_axis(candidates.index)
        )
        valid = candidates.loc[candidates["_valid_res"].notna()]
        pair_counts = valid.groupby(["_case_str", "_valid_res"], sort=False).size()
        qualifying_pairs = pair_counts.loc[pair_counts >= min_count]
        qualifying_pair_set = {
            (str(cid), str(res)) for cid, res in qualifying_pairs.index.tolist()
        }
        case_ids = {cid for cid, _ in qualifying_pair_set}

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

    elif filter_type == "eventually":
        second_activity = params["second_activity"]
        rel = work.loc[work["_act_str"].isin([activity, second_activity])]
        rel_ordered = _sort_trace_events(rel)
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
            case_ids.add(cid_s)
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

    if params.get("negate"):
        case_ids = set(work["_case_str"].unique()) - case_ids
        evidence_indices.clear()
        evidence_roles.clear()
        extra_per_case.clear()

    filtered_mask = event_mask if event_mask is not None else work["_case_str"].isin(case_ids)
    filtered_df = df.loc[filtered_mask.to_numpy()].copy()

    # Aggregate retained events. For tied timestamps, idxmin takes the first
    # original row and idxmax takes the last via the reversed row order.
    matching_work = work.loc[filtered_mask]
    traces = matching_work.groupby("_case_str", sort=False)
    trace_stats = traces.agg(
        event_count=("_orig_pos", "size"),
        first_event=("_ts_parsed", "min"),
        last_event=("_ts_parsed", "max"),
    )
    trace_stats["cycle_time_days"] = (
        trace_stats["last_event"] - trace_stats["first_event"]
    ).dt.total_seconds() / 86400.0
    first_positions = traces["_ts_parsed"].idxmin()
    last_positions = (
        matching_work.iloc[::-1].groupby("_case_str", sort=False)["_ts_parsed"].idxmax()
        .reindex(trace_stats.index)
    )
    trace_stats["first_activity"] = df[COL_ACTIVITY].iloc[first_positions.to_numpy()].array
    trace_stats["last_activity"] = df[COL_ACTIVITY].iloc[last_positions.to_numpy()].array
    trace_stats = trace_stats.sort_index().rename_axis(COL_CASE_ID).reset_index()
    if trace_stats.empty and filter_type in LEGACY_FILTER_TYPES:
        trace_stats = trace_stats.astype(dict.fromkeys(PER_CASE_BASE_COLUMNS, object))
    matching_case_ids = trace_stats[COL_CASE_ID].tolist()

    if extra_per_case:
        extra_keys = list(next(iter(extra_per_case.values())).keys())
        for key in extra_keys:
            trace_stats[key] = [
                extra_per_case.get(str(cid), {}).get(key)
                for cid in trace_stats[COL_CASE_ID]
            ]

    unique_ev_indices = list(dict.fromkeys(evidence_indices))
    evidence_df = df.iloc[unique_ev_indices].copy()
    evidence_df["evidence_role"] = (
        [evidence_roles[idx] for idx in unique_ev_indices]
        if unique_ev_indices else pd.Series(dtype="object")
    )

    matching_cases = len(matching_case_ids)
    mean_cycle_time_days = float(trace_stats["cycle_time_days"].mean()) if matching_cases else None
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

    metadata: FilterMetadata = {
        "filter_type": filter_type,
        "parameters": params,
        "denominator_rule": denominator_rule,
        "denominator_cases": denominator_cases,
        "input_cases": input_cases,
        "original_case_count": original_case_count,
        "order_rule": (
            f"Sorted by {COL_TIMESTAMP} ascending per case; ties keep original log row order."
        ),
    }
    if variant_tie_breaker is not None:
        metadata["variant_tie_breaker"] = variant_tie_breaker

    return {
        "metadata": metadata,
        "summary": {
            "input_cases": input_cases,
            "matching_cases": matching_cases,
            "filtered_events": int(len(filtered_df)),
            "removed_events": len(df) - len(filtered_df) if event_mask is not None else 0,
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
