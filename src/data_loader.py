"""F01 / F08 — General-Purpose XES Event Log Importer & Validator using PM4Py.

Loads user-selected `.xes` / `.xes.gz` event logs via PM4Py, validates
mandatory XES attributes (`case:concept:name`, `concept:name`, `time:timestamp`),
detects optional attributes (`lifecycle:transition` and `org:resource`), sorts
events deterministically per case by timestamp with original row order as
tie-breaker, and packages the active DataFrame for downstream modules without
re-reading the file.
"""

from __future__ import annotations

import gzip
import inspect
import platform
import re
import time
import xml.etree.ElementTree as stdlib_et
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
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
from src.contracts import COL_UTC_OFFSET_MINUTES

REQUIRED_COLUMNS: tuple[str, ...] = (
    COL_CASE_ID,
    COL_ACTIVITY,
    COL_TIMESTAMP,
)

OPTIONAL_KEY_COLUMNS: tuple[str, ...] = (
    COL_LIFECYCLE,
    COL_RESOURCE,
)

# Internal helper column storing each event's original XES UTC offset in minutes
# while keeping `time:timestamp` strictly in UTC for cross-module compatibility.
INTERNAL_COLUMNS: frozenset[str] = frozenset({COL_UTC_OFFSET_MINUTES})

CASE_ATTR_TYPE_NUMERIC: str = "numeric"
CASE_ATTR_TYPE_TEXT: str = "text"

_ISO_TZ_RE: re.Pattern[str] = re.compile(
    r"[T\s]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?\s*(?:([Zz])|([+-])(\d{2})(?::?(\d{2}))?)$"
)
_ZERO_PADDED_INT_RE: re.Pattern[str] = re.compile(r"^[+-]?0\d+$")
_NON_FINITE_TOKENS: frozenset[str] = frozenset(
    {"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}
)

SUPPORTED_XES_EXTENSIONS: tuple[str, ...] = (".xes", ".xes.gz")
XES_FILE_FILTER: str = "XES Event Log (*.xes *.xes.gz);;All Files (*)"

ProgressCallback = Callable[[str, int], None]


class EventLogLoadError(Exception):
    """Base exception for event log loading and validation failures."""


class EventLogFileError(EventLogLoadError, OSError):
    """Raised when the XES file cannot be found, opened, or parsed."""


class EventLogFileNotFoundError(EventLogFileError, FileNotFoundError):
    """Raised when the specified XES file path does not exist."""


class EventLogValidationError(EventLogLoadError, ValueError):
    """Raised when the event log fails structural or attribute validation."""


@dataclass
class LoadedEventLog:
    """Container for a loaded and validated event log shared across modules.

    Attributes
    ----------
    dataframe : pd.DataFrame
        Active event log DataFrame preserving standard XES column names.
    file_path : str
        Resolved absolute path of the active XES file.
    file_name : str
        Filename of the active XES file.
    file_size_bytes : int
        Size of the active file in bytes.
    status : str
        Import status: ``"loaded"``, ``"loaded_with_warnings"``, or ``"empty"``.
    load_time_seconds : float
        Total wall-clock time spent loading and validating the file.
    total_cases : int
        Total number of unique cases (`case:concept:name`).
    total_events : int
        Total number of events (rows).
    attributes : dict[str, Any]
        Metadata about detected attributes, required/optional flags, lifecycle
        values, and resource coverage.
    warnings : list[str]
        Non-fatal warnings (e.g., missing optional attributes or missing resources).
    environment : dict[str, str]
        Runtime versions of Python, Pandas, PM4Py, and PySide6 for reproducibility.
    """

    dataframe: pd.DataFrame
    file_path: str
    file_name: str
    file_size_bytes: int
    status: str
    load_time_seconds: float
    total_cases: int
    total_events: int
    attributes: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    environment: dict[str, str] = field(default_factory=dict)
    _event_log_cache: Any = field(default=None, repr=False, compare=False)

    @property
    def file_size_mb(self) -> float:
        """File size in megabytes (MiB)."""
        return round(self.file_size_bytes / (1024 * 1024), 2)

    @property
    def has_lifecycle(self) -> bool:
        """Whether `lifecycle:transition` is present in the active log."""
        return bool(self.attributes.get("has_lifecycle", False))

    @property
    def has_resource(self) -> bool:
        """Whether `org:resource` is present in the active log."""
        return bool(self.attributes.get("has_resource", False))

    def get_event_log(self) -> Any:
        """Lazily convert and cache the active DataFrame as a PM4Py EventLog."""
        if self._event_log_cache is None:
            try:
                import pm4py
            except ModuleNotFoundError as exc:
                if exc.name == "pm4py":
                    raise EventLogLoadError(
                        "Library PM4Py tidak tersedia untuk konversi ke EventLog."
                    ) from exc
                raise EventLogLoadError(
                    f"Gagal mengimpor dependensi PM4Py: {exc}"
                ) from exc
            except ImportError as exc:
                raise EventLogLoadError(
                    f"Gagal mengimpor library PM4Py (DLL/environment error): {exc}"
                ) from exc
            self._event_log_cache = pm4py.convert_to_event_log(self.dataframe)
        return self._event_log_cache

    def to_metadata_dict(self) -> dict[str, Any]:
        """Return a serializable metadata dictionary for GUI status & reporting."""
        return {
            "file_path": self.file_path,
            "file_name": self.file_name,
            "file_size_bytes": self.file_size_bytes,
            "file_size_mb": self.file_size_mb,
            "status": self.status,
            "load_time_seconds": self.load_time_seconds,
            "total_cases": self.total_cases,
            "total_events": self.total_events,
            "attributes": self.attributes,
            "warnings": list(self.warnings),
            "environment": dict(self.environment),
        }


def get_environment_info() -> dict[str, str]:
    """Collect installed versions of core dependencies for reproducibility."""
    info: dict[str, str] = {
        "python": platform.python_version(),
        "pandas": pd.__version__,
    }

    for pkg_name, import_name in (("pm4py", "pm4py"), ("pyside6", "PySide6")):
        try:
            module = __import__(import_name)
            info[pkg_name] = str(getattr(module, "__version__", "unknown"))
        except ImportError:
            info[pkg_name] = "not_installed"

    return info


def _emit_progress(
    callback: ProgressCallback | None,
    message: str,
    percent: int,
) -> None:
    """Safely invoke an optional GUI/worker progress callback."""
    if callback is not None:
        callback(message, max(0, min(100, int(percent))))


def _has_supported_xes_extension(path: Path) -> bool:
    """Return True if path ends with `.xes` or `.xes.gz` (case-insensitive)."""
    name_lower = path.name.lower()
    return any(name_lower.endswith(ext) for ext in SUPPORTED_XES_EXTENSIONS)


def _coerce_to_dataframe(log: Any, *, copy: bool = True) -> pd.DataFrame:
    """Convert LoadedEventLog, DataFrame, or PM4Py EventLog to a DataFrame."""
    if isinstance(log, LoadedEventLog):
        return log.dataframe.copy() if copy else log.dataframe

    if isinstance(log, pd.DataFrame):
        return log.copy() if copy else log

    if log is None:
        raise EventLogValidationError("Event log tidak boleh kosong (None).")

    try:
        import pm4py
    except ModuleNotFoundError as exc:
        if exc.name == "pm4py":
            raise EventLogValidationError(
                "Input harus berupa pandas.DataFrame atau objek PM4Py EventLog "
                "(library pm4py tidak terpasang)."
            ) from exc
        raise EventLogValidationError(
            f"Gagal mengimpor dependensi PM4Py: {exc}"
        ) from exc
    except ImportError as exc:
        raise EventLogValidationError(
            f"Gagal mengimpor library PM4Py (DLL/environment error): {exc}"
        ) from exc

    try:
        df = pm4py.convert_to_dataframe(log)
    except Exception as exc:
        raise EventLogValidationError(
            f"Gagal mengonversi objek event log ({type(log).__name__}) ke DataFrame: {exc}"
        ) from exc

    if not isinstance(df, pd.DataFrame):
        raise EventLogValidationError(
            f"Hasil konversi event log tidak valid: {type(df).__name__}"
        )
    return df.copy() if copy else df


def parse_iso_offset_minutes(value: Any) -> int:
    """Extract UTC offset in integer minutes from an ISO-8601 string or datetime.

    Examples
    --------
    - ``"2011-11-01T00:30:00.000+01:00"`` -> ``60``
    - ``"2011-10-29T01:30:00.000+02:00"`` -> ``120``
    - ``"2011-11-01T00:30:00-05:30"``     -> ``-330``
    - ``"2011-11-01T00:30:00Z"``          -> ``0``
    - Naive timestamp without offset       -> ``0``
    """
    if value is None:
        return 0
    if isinstance(value, (datetime, pd.Timestamp)):
        if pd.isna(value):
            return 0
        off = value.utcoffset()
        return int(round(off.total_seconds() / 60.0)) if off is not None else 0
    try:
        if not isinstance(value, str) and pd.isna(value):
            return 0
    except (TypeError, ValueError):
        pass

    text = str(value).strip()
    if not text:
        return 0
    match = _ISO_TZ_RE.search(text)
    if match is None or match.group(1) is not None:
        return 0
    sign = 1 if match.group(2) == "+" else -1
    hours = int(match.group(3))
    minutes = int(match.group(4)) if match.group(4) else 0
    total_minutes = sign * (hours * 60 + minutes)
    if total_minutes < -1439 or total_minutes > 1439:
        raise EventLogValidationError(
            f"Offset zona waktu tidak valid ({total_minutes} menit) pada timestamp '{text}'. "
            "Nilai harus berada antara -1439 dan 1439 menit."
        )
    return total_minutes


def _extract_utc_offset_minutes_from_series(series: pd.Series) -> pd.Series:
    """Extract per-row original UTC offsets (in integer minutes) from a timestamp Series."""
    if series.empty:
        return pd.Series(dtype="int64", index=series.index)

    if isinstance(series.dtype, pd.DatetimeTZDtype):
        local_naive = series.dt.tz_localize(None)
        utc_naive = series.dt.tz_convert("UTC").dt.tz_localize(None)
        mins = (local_naive - utc_naive).dt.total_seconds() / 60.0
        return mins.where(mins.between(-1439, 1439) & (mins % 1 == 0)).astype("Int64")

    offsets = [_known_utc_offset(value) for value in series]
    return pd.Series(offsets, index=series.index, dtype="Int64")


def _known_utc_offset(value: Any) -> int | None:
    """Return an explicit whole-minute offset, including zero for explicit UTC."""
    if isinstance(value, datetime) and not pd.isna(value):
        offset = value.utcoffset()
        if offset is not None:
            seconds = offset.total_seconds()
            if seconds % 60 == 0:
                return int(seconds // 60)
    elif isinstance(value, str) and _ISO_TZ_RE.search(value.strip()):
        return parse_iso_offset_minutes(value)
    return None


def _extract_xes_event_utc_offsets(
    file_path: Path, df: pd.DataFrame
) -> tuple[np.ndarray, np.ndarray]:
    """Match XML events by identity. Return offsets by PM4Py row and the XES row order."""
    try:
        from lxml import etree as xml_et  # type: ignore[import-not-found]
    except ImportError:
        xml_et = stdlib_et  # type: ignore[assignment]

    opener = gzip.open if file_path.name.lower().endswith(".gz") else open
    offsets = np.full(len(df), np.nan)
    source_order = np.empty(len(df), dtype=np.intp)
    case_ids = df[COL_CASE_ID].astype("string").str.strip()
    positions_by_case = df.groupby(case_ids, sort=False).indices
    timestamps = _parse_timestamps_utc(df[COL_TIMESTAMP]).array
    activities = df[COL_ACTIVITY].astype("string").str.strip().array
    lifecycle = df[COL_LIFECYCLE].astype("string").array if COL_LIFECYCLE in df else None
    resources = df[COL_RESOURCE].astype("string").array if COL_RESOURCE in df else None
    cursor = 0

    def fields(element):
        return {child.get("key"): child.get("value") for child in element if child.get("key")}

    def optional_value(column, pos):
        return None if column is None or pd.isna(column[pos]) else column[pos]

    with opener(file_path, "rb") as fh:
        for _, trace in xml_et.iterparse(fh, events=("end",)):
            if not isinstance(trace.tag, str) or trace.tag.rsplit("}", 1)[-1] != "trace":
                continue
            case_id = (fields(trace).get(COL_ACTIVITY) or "").strip()
            events = [child for child in trace if isinstance(child.tag, str)
                      and child.tag.rsplit("}", 1)[-1] == "event"]
            trace.clear()
            if not events:
                continue
            positions = positions_by_case.pop(case_id, ())
            if len(positions) != len(events):
                raise ValueError(f"Jumlah event pada case {case_id!r} berbeda antara XES dan PM4Py.")

            by_identity = defaultdict(deque)
            for pos in positions:
                identity = (timestamps[pos], activities[pos], optional_value(lifecycle, pos),
                            optional_value(resources, pos))
                by_identity[identity].append(pos)

            matched = []
            original_offsets = {}
            ambiguous = set()
            for event in events:
                attr = fields(event)
                stamp = attr.get(COL_TIMESTAMP)
                utc = pd.Timestamp(stamp)
                if pd.isna(utc):
                    raise ValueError(f"Timestamp event pada case {case_id!r} tidak tersedia.")
                utc = utc.tz_localize("UTC") if utc.tzinfo is None else utc.tz_convert("UTC")
                identity = (utc, (attr.get(COL_ACTIVITY) or "").strip(),
                            attr.get(COL_LIFECYCLE), attr.get(COL_RESOURCE))
                if not by_identity[identity]:
                    raise ValueError(f"Identitas event pada case {case_id!r} berbeda antara XES dan PM4Py.")
                offset = _known_utc_offset(stamp)
                if original_offsets.setdefault(identity, offset) != offset:
                    ambiguous.add(identity)
                matched.append((identity, by_identity[identity].popleft()))

            for identity, pos in matched:
                offset = original_offsets[identity]
                if identity not in ambiguous and offset is not None:
                    offsets[pos] = offset
                source_order[cursor] = pos
                cursor += 1
    if positions_by_case or cursor != len(df):
        raise ValueError("Tidak semua event PM4Py memiliki pasangan dalam XES.")
    return offsets, source_order


def get_event_local_timestamps(df: pd.DataFrame) -> pd.Series:
    """Compute timezone-naive local wall-clock timestamps in each event's original timezone.

    Uses ``df["time:utc_offset_minutes"]`` alongside UTC ``df["time:timestamp"]``
    when available, or extracts per-event offsets directly from ``df["time:timestamp"]``.
    An unknown offset produces ``NaT``.
    ``df`` and ``df["time:timestamp"]`` are never mutated.
    """
    if COL_TIMESTAMP not in df.columns:
        raise EventLogValidationError(
            f"Kolom wajib '{COL_TIMESTAMP}' tidak ditemukan pada DataFrame."
        )
    if df.empty:
        return pd.Series(dtype="datetime64[ns]", index=df.index)

    if COL_UTC_OFFSET_MINUTES in df.columns:
        offsets = pd.to_numeric(df[COL_UTC_OFFSET_MINUTES], errors="coerce")
        offsets = offsets.where(offsets.between(-1439, 1439) & (offsets % 1 == 0))
    else:
        offsets = _extract_utc_offset_minutes_from_series(df[COL_TIMESTAMP])

    utc_ts = _parse_timestamps_utc(df[COL_TIMESTAMP])
    if utc_ts.isna().any():
        bad_count = int(utc_ts.isna().sum())
        raise EventLogValidationError(
            f"Terdapat {bad_count:,} event dengan nilai '{COL_TIMESTAMP}' tidak valid."
        )
    utc_wall = utc_ts.dt.tz_localize(None)
    offset_delta = pd.to_timedelta(offsets.astype("float64"), unit="m")
    return utc_wall + offset_delta.dt.as_unit(utc_ts.dtype.unit)


def _try_convert_case_series_to_numeric(series: pd.Series) -> tuple[pd.Series, bool]:
    """Convert a case attribute Series to numeric if and only if all non-null values are valid numbers."""
    if pd.api.types.is_bool_dtype(series) or pd.api.types.is_datetime64_any_dtype(series):
        return series, False

    if pd.api.types.is_numeric_dtype(series):
        if isinstance(series.dtype, pd.api.extensions.ExtensionDtype):
            if pd.api.types.is_integer_dtype(series.dtype) and not series.isna().any():
                return series.astype("int64"), True
            return series.astype("float64"), True
        return series, True

    non_null_mask = series.notna()
    if not non_null_mask.any():
        return series, False

    non_null_str = series.loc[non_null_mask].astype("string").str.strip()
    if (
        non_null_str.eq("").any()
        or non_null_str.str.lower().isin(_NON_FINITE_TOKENS).any()
        or non_null_str.str.match(_ZERO_PADDED_INT_RE).fillna(False).any()
    ):
        return series, False

    parsed_num = pd.to_numeric(non_null_str, errors="coerce")
    if parsed_num.isna().any():
        return series, False

    float_vals = parsed_num.to_numpy(dtype="float64")
    if not np.isfinite(float_vals).all():
        return series, False

    is_exact_int = bool(
        np.all(np.floor(float_vals) == float_vals)
        and np.all(float_vals >= float(np.iinfo(np.int64).min))
        and np.all(float_vals <= float(np.iinfo(np.int64).max))
    )
    if non_null_mask.all() and is_exact_int:
        return pd.Series(float_vals.astype("int64"), index=series.index, name=series.name), True

    out = pd.Series(np.nan, index=series.index, dtype="float64", name=series.name)
    out.loc[non_null_mask] = float_vals
    return out, True


def normalize_case_attributes(df: pd.DataFrame, *, copy: bool = True) -> pd.DataFrame:
    """Convert numeric-valued text `case:*` attributes (excluding `case:concept:name`) to numbers."""
    target = df.copy() if copy else df
    if target.empty:
        return target
    for col in list(target.columns):
        col_name = str(col)
        if (
            not col_name.startswith("case:")
            or col_name == COL_CASE_ID
            or col_name in INTERNAL_COLUMNS
        ):
            continue
        converted, is_num = _try_convert_case_series_to_numeric(target[col])
        if is_num:
            target[col] = converted
    return target


def inspect_case_attributes(
    df: pd.DataFrame,
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Inspect all `case:*` columns and classify each as ``'numeric'`` or ``'text'``."""
    types_map: dict[str, str] = {}
    details: list[dict[str, Any]] = []

    for col in df.columns:
        col_name = str(col)
        if not col_name.startswith("case:") or col_name in INTERNAL_COLUMNS:
            continue
        series = df[col]
        is_case_id = col_name == COL_CASE_ID
        if is_case_id:
            converted, is_num = series, False
        else:
            converted, is_num = _try_convert_case_series_to_numeric(series)

        kind = CASE_ATTR_TYPE_NUMERIC if is_num else CASE_ATTR_TYPE_TEXT
        label_id = "angka" if is_num else "teks"
        types_map[col_name] = kind

        non_null_cnt = int(converted.notna().sum()) if len(df) > 0 else 0
        unique_cnt = int(converted.nunique(dropna=True)) if len(df) > 0 else 0
        min_val: int | float | None = None
        max_val: int | float | None = None
        values_list: list[str] = []

        if is_num and non_null_cnt > 0:
            raw_min = converted.min(skipna=True)
            raw_max = converted.max(skipna=True)
            if pd.api.types.is_integer_dtype(converted.dtype):
                min_val = int(raw_min)
                max_val = int(raw_max)
            else:
                min_val = float(raw_min)
                max_val = float(raw_max)
        elif not is_num and not is_case_id and non_null_cnt > 0:
            s_clean = series.dropna().astype("string").str.strip()
            s_clean = s_clean.loc[s_clean.ne("")]
            values_list = sorted(str(v) for v in s_clean.unique().tolist())

        details.append(
            {
                "attribute": col_name,
                "type": kind,
                "type_label": label_id,
                "is_numeric": is_num,
                "is_case_id": is_case_id,
                "dtype": str(converted.dtype),
                "non_null_count": non_null_cnt,
                "unique_count": unique_cnt,
                "min": min_val,
                "max": max_val,
                "values": values_list,
            }
        )

    return types_map, details


def get_lifecycle_values(df: pd.DataFrame) -> list[str]:
    """Return sorted unique non-empty `lifecycle:transition` values present in `df`."""
    if COL_LIFECYCLE not in df.columns or df.empty:
        return []
    lc_str = df[COL_LIFECYCLE].astype("string").str.strip()
    valid_mask = df[COL_LIFECYCLE].notna() & lc_str.ne("")
    return sorted(str(v) for v in lc_str.loc[valid_mask].unique().tolist())


def _parse_timestamps_utc(series: pd.Series) -> pd.Series:
    """Parse event timestamps to timezone-aware UTC datetime64, preserving NaT on errors."""
    if isinstance(series.dtype, pd.DatetimeTZDtype):
        if str(series.dt.tz) == "UTC":
            return series
        return series.dt.tz_convert("UTC")

    if pd.api.types.is_datetime64_any_dtype(series):
        return series.dt.tz_localize("UTC")

    parsed = pd.to_datetime(series, utc=True, errors="coerce")
    if parsed.isna().any():
        # Retry with mixed format for logs with varying fractional seconds or formats
        non_null_input = series.notna()
        if (parsed.isna() & non_null_input).any():
            try:
                parsed_mixed = pd.to_datetime(
                    series,
                    format="mixed",
                    utc=True,
                    errors="coerce",
                )
                if parsed_mixed.notna().sum() > parsed.notna().sum():
                    parsed = parsed_mixed
            except (TypeError, ValueError):
                pass
    return parsed


def _inspect_attributes(df: pd.DataFrame) -> tuple[dict[str, Any], list[str]]:
    """Inspect all columns, required/optional flags, case attribute types, lifecycle, and resources."""
    warnings: list[str] = []
    has_timezone_offset = COL_UTC_OFFSET_MINUTES in df.columns
    if has_timezone_offset:
        unknown_offsets = int(df[COL_UTC_OFFSET_MINUTES].isna().sum())
        has_timezone_offset = unknown_offsets == 0
        if unknown_offsets:
            warnings.append(
                f"Offset zona waktu asli tidak dapat dipastikan untuk {unknown_offsets:,} event."
            )
    raw_columns = [str(col) for col in df.columns]
    internal_columns = [col for col in raw_columns if col in INTERNAL_COLUMNS]
    all_columns = [col for col in raw_columns if col not in INTERNAL_COLUMNS]
    case_attributes = [col for col in all_columns if col.startswith("case:")]
    event_attributes = [col for col in all_columns if not col.startswith("case:")]
    case_attribute_types, case_attribute_details = inspect_case_attributes(df)

    required_present = {col: (col in df.columns) for col in REQUIRED_COLUMNS}
    optional_present = {col: (col in df.columns) for col in OPTIONAL_KEY_COLUMNS}
    has_lifecycle = optional_present[COL_LIFECYCLE]
    has_resource = optional_present[COL_RESOURCE]

    lifecycle_values: list[str] = []
    missing_lifecycle_events = 0
    if has_lifecycle:
        if not df.empty:
            lc_str = df[COL_LIFECYCLE].astype("string").str.strip()
            lc_missing_mask = df[COL_LIFECYCLE].isna() | lc_str.eq("")
            missing_lifecycle_events = int(lc_missing_mask.sum())
            valid_lc = lc_str.loc[~lc_missing_mask]
            lifecycle_values = sorted(str(v) for v in valid_lc.unique().tolist())
            if missing_lifecycle_events == len(df):
                warnings.append(
                    f"Kolom '{COL_LIFECYCLE}' tersedia tetapi seluruh nilainya kosong. "
                    "Fitur filter atau analisis berbasis status lifecycle tidak tersedia."
                )
            elif missing_lifecycle_events > 0:
                warnings.append(
                    f"Terdapat {missing_lifecycle_events:,} event tanpa nilai '{COL_LIFECYCLE}'."
                )
    else:
        warnings.append(
            f"Atribut opsional '{COL_LIFECYCLE}' tidak ditemukan. "
            "Fitur filter atau analisis berbasis status lifecycle tidak tersedia."
        )

    unique_resources = 0
    missing_resource_events = 0
    if has_resource:
        if not df.empty:
            res_str = df[COL_RESOURCE].astype("string").str.strip()
            res_missing_mask = df[COL_RESOURCE].isna() | res_str.str.lower().isin(
                DEFAULT_MISSING_RESOURCE_TOKENS
            )
            missing_resource_events = int(res_missing_mask.sum())
            unique_resources = int(res_str.loc[~res_missing_mask].nunique())
            if missing_resource_events == len(df):
                warnings.append(
                    f"Kolom '{COL_RESOURCE}' tersedia tetapi seluruh nilainya kosong/tidak valid."
                )
            elif missing_resource_events > 0:
                warnings.append(
                    f"Terdapat {missing_resource_events:,} event dengan '{COL_RESOURCE}' "
                    "kosong/tidak teridentifikasi (dikecualikan dari statistik dan filter resource)."
                )
    else:
        warnings.append(
            f"Atribut opsional '{COL_RESOURCE}' tidak ditemukan. "
            "Statistik resource dan filter berbasis resource tidak tersedia."
        )

    attributes_info: dict[str, Any] = {
        "all_columns": all_columns,
        "column_count": len(all_columns),
        "internal_columns": internal_columns,
        "has_timezone_offset": has_timezone_offset,
        "case_attributes": case_attributes,
        "case_attribute_types": case_attribute_types,
        "case_attribute_details": case_attribute_details,
        "event_attributes": event_attributes,
        "required_present": required_present,
        "optional_present": optional_present,
        "has_lifecycle": has_lifecycle,
        "has_resource": has_resource,
        "lifecycle_values": lifecycle_values,
        "missing_lifecycle_events": missing_lifecycle_events,
        "unique_resources": unique_resources,
        "missing_resource_events": missing_resource_events,
    }
    return attributes_info, warnings


def _sort_events_per_case(df: pd.DataFrame, ts_parsed: pd.Series) -> pd.DataFrame:
    """Sort events chronologically within each case, keeping original order on ties."""
    if len(df) <= 1:
        return df.reset_index(drop=True)

    case_codes, _ = pd.factorize(df[COL_CASE_ID].astype(str), sort=False)
    order_frame = pd.DataFrame(
        {
            "_case_order": case_codes,
            "_ts_parsed": ts_parsed,
            "_orig_pos": range(len(df)),
        },
        index=df.index,
    )
    sorted_idx = order_frame.sort_values(
        by=["_case_order", "_ts_parsed", "_orig_pos"],
        kind="mergesort",
    ).index
    if sorted_idx.equals(df.index):
        return df.reset_index(drop=True)
    return df.loc[sorted_idx].reset_index(drop=True)


def validate_event_log(
    log: Any,
    *,
    allow_empty: bool = False,
    normalize_timestamps: bool = True,
    sort_events: bool = False,
    copy: bool = True,
    allow_unknown_offsets: bool = False,
) -> tuple[pd.DataFrame, dict[str, Any], list[str]]:
    """Validate an event log DataFrame or PM4Py EventLog.

    Parameters
    ----------
    log : LoadedEventLog | pd.DataFrame | EventLog
        Event log object to validate.
    allow_empty : bool, default False
        If False, raises ``EventLogValidationError`` when the log has zero events.
        If True, returns an empty DataFrame with a warning.
    normalize_timestamps : bool, default True
        Convert ``time:timestamp`` column to timezone-aware UTC datetime64 and
        normalize ``case:concept:name`` / ``concept:name`` strings.
    sort_events : bool, default False
        Sort events chronologically within each case using original row order as
        deterministic tie-breaker.
    copy : bool, default True
        Work on a defensive copy of the input DataFrame (never mutates caller log).
    allow_unknown_offsets : bool, default False
        Allow missing values in the offset column when the file importer cannot
        verify the original offsets.

    Returns
    -------
    tuple[pd.DataFrame, dict[str, Any], list[str]]
        ``(validated_dataframe, attributes_info, warnings)``
    """
    df = _coerce_to_dataframe(log, copy=copy)

    # Differentiate truly empty log (0 rows, 0 columns or valid schema) vs missing schema
    if df.empty:
        if len(df.columns) > 0:
            missing_cols = [col for col in REQUIRED_COLUMNS if col not in df.columns]
            if missing_cols:
                raise EventLogValidationError(
                    "Atribut wajib tidak ditemukan pada event log: "
                    f"{', '.join(missing_cols)}. "
                    f"Atribut wajib yang diperlukan: {', '.join(REQUIRED_COLUMNS)}."
                )

        if not allow_empty:
            raise EventLogValidationError(
                "Event log kosong (tidak mengandung trace atau event)."
            )

        if len(df.columns) == 0:
            df = pd.DataFrame(columns=list(REQUIRED_COLUMNS))
        if normalize_timestamps and COL_UTC_OFFSET_MINUTES not in df.columns:
            df[COL_UTC_OFFSET_MINUTES] = pd.Series(dtype="int64")
        attributes_info, warnings = _inspect_attributes(df)
        warnings.insert(0, "Event log kosong (0 case, 0 event).")
        return df, attributes_info, warnings

    # 1. Check required columns
    missing_cols = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_cols:
        raise EventLogValidationError(
            "Atribut wajib tidak ditemukan pada event log: "
            f"{', '.join(missing_cols)}. "
            f"Atribut wajib yang diperlukan: {', '.join(REQUIRED_COLUMNS)}."
        )

    # 2. Check missing / blank values in Case ID and Activity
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

    # 3. Validate and parse timestamps (handles mixed CET/CEST offsets in BPIC17)
    parsed_ts = _parse_timestamps_utc(df[COL_TIMESTAMP])
    if parsed_ts.isna().any():
        bad_count = int(parsed_ts.isna().sum())
        raise EventLogValidationError(
            f"Terdapat {bad_count:,} event dengan nilai '{COL_TIMESTAMP}' kosong atau "
            "tidak dapat di-parse sebagai timestamp."
        )

    if normalize_timestamps:
        if COL_UTC_OFFSET_MINUTES in df.columns:
            raw_offsets = df[COL_UTC_OFFSET_MINUTES]
            num_offsets = pd.to_numeric(raw_offsets, errors="coerce")
            known_offsets = num_offsets.dropna()
            if (
                (not allow_unknown_offsets and raw_offsets.isna().any())
                or (raw_offsets.notna() & num_offsets.isna()).any()
                or (known_offsets % 1 != 0).any()
                or not known_offsets.between(-1439, 1439, inclusive="both").all()
            ):
                raise EventLogValidationError(
                    f"Kolom '{COL_UTC_OFFSET_MINUTES}' harus berisi offset UTC bilangan bulat "
                    "dalam menit antara -1439 dan 1439 untuk setiap event."
                )
            offset_dtype = "int64" if len(known_offsets) == len(df) else "Int64"
            df[COL_UTC_OFFSET_MINUTES] = num_offsets.astype(offset_dtype)
        else:
            df[COL_UTC_OFFSET_MINUTES] = _extract_utc_offset_minutes_from_series(
                df[COL_TIMESTAMP]
            )
        df[COL_CASE_ID] = df[COL_CASE_ID].astype(str).str.strip()
        df[COL_ACTIVITY] = df[COL_ACTIVITY].astype(str).str.strip()
        df[COL_TIMESTAMP] = parsed_ts
        normalize_case_attributes(df, copy=False)

    if sort_events:
        df = _sort_events_per_case(df, parsed_ts)

    # 4. Inspect all attributes and optional key columns
    attributes_info, warnings = _inspect_attributes(df)
    return df, attributes_info, warnings


def _read_xes_with_pm4py(file_path: Path) -> pd.DataFrame:
    """Invoke `pm4py.read_xes` with version-safe arguments."""
    try:
        import pm4py
    except ModuleNotFoundError as exc:
        if exc.name == "pm4py":
            raise EventLogLoadError(
                "Library PM4Py belum terpasang. Jalankan 'pip install -r requirements.txt'."
            ) from exc
        raise EventLogLoadError(
            f"Gagal mengimpor dependensi PM4Py: {exc}"
        ) from exc
    except ImportError as exc:
        raise EventLogLoadError(
            f"Gagal mengimpor library PM4Py (DLL/environment error): {exc}"
        ) from exc

    read_kwargs: dict[str, Any] = {}
    try:
        sig = inspect.signature(pm4py.read_xes)
        if "return_legacy_log_object" in sig.parameters:
            read_kwargs["return_legacy_log_object"] = False
        if "show_progress_bar" in sig.parameters:
            read_kwargs["show_progress_bar"] = False
    except (TypeError, ValueError):
        pass

    try:
        raw_log = pm4py.read_xes(str(file_path), **read_kwargs)
    except Exception as exc:
        raise EventLogFileError(
            f"File XES '{file_path.name}' rusak atau gagal dibaca oleh PM4Py: {exc}"
        ) from exc

    if isinstance(raw_log, pd.DataFrame):
        df = raw_log
    else:
        try:
            df = pm4py.convert_to_dataframe(raw_log)
        except Exception as exc:
            raise EventLogFileError(
                f"Gagal mengonversi isi file XES '{file_path.name}' ke DataFrame: {exc}"
            ) from exc

        if not isinstance(df, pd.DataFrame):
            raise EventLogFileError(
                f"PM4Py mengembalikan tipe data tidak terduga: {type(df).__name__}"
            )

    if not df.empty and all(column in df.columns for column in REQUIRED_COLUMNS):
        try:
            offsets, order = _extract_xes_event_utc_offsets(file_path, df)
            if not np.array_equal(order, np.arange(len(df))):
                df = df.iloc[order].reset_index(drop=True)
                offsets = offsets[order]
        except (OSError, SyntaxError, ValueError, EventLogValidationError):
            # PM4Py timestamps may already be UTC. Keep the actual origin unknown.
            offsets = np.full(len(df), np.nan)
        df[COL_UTC_OFFSET_MINUTES] = pd.array(offsets, dtype="Int64")
    return df


def load_xes(
    file_path: str | Path,
    *,
    allow_empty: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> LoadedEventLog:
    """Load and validate an XES event log file using PM4Py.

    The returned ``LoadedEventLog`` holds a single validated DataFrame that can
    be passed directly to ``overview``, ``analysis_117``, ``advanced_analysis``,
    and ``case_explorer`` without reading the file again.

    Parameters
    ----------
    file_path : str | Path
        Path to the `.xes` or `.xes.gz` event log file selected by the user.
    allow_empty : bool, default False
        Whether an event log with 0 events is permitted instead of raising an error.
    progress_callback : Callable[[str, int], None] | None, optional
        Optional callback receiving ``(status_message, percent_0_to_100)`` for
        updating GUI progress indicators.

    Returns
    -------
    LoadedEventLog
        Validated event log bundle containing the DataFrame, metadata, and warnings.
    """
    start_time = time.perf_counter()
    _emit_progress(progress_callback, "Memeriksa file XES...", 5)

    if not file_path or str(file_path).strip() == "":
        raise EventLogFileError("Path file XES tidak boleh kosong.")

    path = Path(file_path).expanduser()
    if not path.exists():
        raise EventLogFileNotFoundError(
            f"File XES tidak ditemukan: '{path}'."
        )
    if path.is_dir():
        raise EventLogFileError(
            f"Path yang dipilih adalah folder, bukan file XES: '{path}'."
        )
    if not _has_supported_xes_extension(path):
        raise EventLogFileError(
            f"Format file '{path.name}' tidak didukung. "
            "Harap pilih file berekstensi '.xes' atau '.xes.gz'."
        )

    file_size_bytes = path.stat().st_size
    if file_size_bytes == 0:
        raise EventLogFileError(
            f"File XES '{path.name}' kosong (0 byte) dan tidak dapat dibaca."
        )

    resolved_path = path.resolve()
    _emit_progress(
        progress_callback,
        f"Membaca '{resolved_path.name}' dengan PM4Py...",
        20,
    )

    raw_df = _read_xes_with_pm4py(resolved_path)

    _emit_progress(
        progress_callback,
        "Memvalidasi atribut wajib, opsional, dan timestamp...",
        75,
    )

    df, attributes_info, warnings = validate_event_log(
        raw_df,
        allow_empty=allow_empty,
        normalize_timestamps=True,
        sort_events=True,
        copy=False,
        allow_unknown_offsets=True,
    )

    total_events = int(len(df))
    total_cases = (
        int(df[COL_CASE_ID].astype("string").nunique())
        if total_events > 0
        else 0
    )

    if total_events == 0:
        status = "empty"
    elif warnings:
        status = "loaded_with_warnings"
    else:
        status = "loaded"

    elapsed = round(time.perf_counter() - start_time, 3)
    _emit_progress(
        progress_callback,
        f"Selesai memuat {total_cases:,} case dan {total_events:,} event.",
        100,
    )

    return LoadedEventLog(
        dataframe=df,
        file_path=str(resolved_path),
        file_name=resolved_path.name,
        file_size_bytes=file_size_bytes,
        status=status,
        load_time_seconds=elapsed,
        total_cases=total_cases,
        total_events=total_events,
        attributes=attributes_info,
        warnings=warnings,
        environment=get_environment_info(),
    )


def open_xes_file_dialog(
    parent: Any = None,
    initial_dir: str | Path | None = None,
    title: str = "Pilih File Event Log XES",
) -> str | None:
    """Open a PySide6 file selection dialog for `.xes` / `.xes.gz` files.

    Lazy-imports PySide6 so headless scripts and unit tests can import
    ``src.data_loader`` without requiring a Qt GUI session.
    """
    try:
        from PySide6.QtWidgets import QFileDialog
    except ImportError as exc:
        raise EventLogLoadError(
            "PySide6 tidak tersedia untuk membuka dialog pemilihan file."
        ) from exc

    start_dir = str(initial_dir) if initial_dir is not None else ""
    selected_path, _ = QFileDialog.getOpenFileName(
        parent,
        title,
        start_dir,
        XES_FILE_FILTER,
    )
    return selected_path if selected_path else None
