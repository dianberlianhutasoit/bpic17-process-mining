"""F07 - Ekspor hasil analisis ke CSV (UTF-8 dengan BOM agar terbaca di Excel).

Modul ini tidak menghitung ulang analisis. Semua angka diambil dari dict hasil
modul lain.

Tahap 1 (exercise BPIC17, kontrak 5-key):
    export_summary_csv(results, path) -> None
    export_case_list_csv(key, result, path) -> list[str]

Tahap 2 (general purpose, untuk log apa pun):
    export_statistics_csv(stats, path, *, dataset, filters=()) -> list[str]
    export_filter_result_csv(result, path, *, dataset, filters=None) -> list[str]
    describe_filter(spec) -> str
    describe_filters(specs) -> str

Setiap file Tahap 2 membawa kolom ``dataset`` dan ``filter`` sehingga satu file
yang dibuka sendirian tetap jelas asalnya. Durasi selalu dalam hari dan angka
desimal ditulis dengan 4 angka di belakang titik.

UAS (sublog XES, mis. BPIC2012_A.xes):
    export_xes(df, path) -> str
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from src.constants import (
    COL_ACTIVITY,
    COL_CASE_ID,
    COL_LIFECYCLE,
    COL_RESOURCE,
    COL_TIMESTAMP,
)

KEY_117 = "11.7"
EXPORT_ORDER = (KEY_117, "11.15", "11.18", "11.22")

SUMMARY_COLUMNS = [
    "analisis",
    "judul",
    "aturan_filter",
    "aturan_tambahan",
    "jumlah_case",
    "mean_cycle_time_hari",
    "persentase",
    "denominator",
]

# Kolom evidence yang ditaruh paling depan; atribut XES lain menyusul di kanan.
EVIDENCE_FIRST_COLUMNS = [
    COL_CASE_ID,
    COL_TIMESTAMP,
    COL_ACTIVITY,
    COL_LIFECYCLE,
    COL_RESOURCE,
    "evidence_subquestion",
    "evidence_role",
]

RULE_LABELS = (
    ("lifecycle_rule", "Lifecycle"),
    ("resource_rule", "Resource"),
    ("order_rule", "Urutan event"),
    ("denominator_rule", "Denominator"),
    ("notes", "Catatan"),
)

CYCLE_TIME_RULE = (
    "Cycle time = timestamp event terakhir - event pertama pada trace asli (hari)."
)
CONTAINS_RULE = (
    "Contains: minimal satu event; satu case dihitung sekali; C dan D boleh overlap."
)
EXTRA_RULES_117 = {
    "A": "Setiap case ID unik dihitung satu kali.",
    "B": CYCLE_TIME_RULE,
    "C": f"{CONTAINS_RULE} {CYCLE_TIME_RULE}",
    "D": f"{CONTAINS_RULE} {CYCLE_TIME_RULE}",
    "E": f"Endpoint: hanya event TERAKHIR pada trace yang diperiksa. {CYCLE_TIME_RULE}",
}


def export_summary_csv(results: dict[str, dict[str, Any]], path: str) -> None:
    """Simpan ringkasan semua hasil yang sudah dijalankan (satu baris per soal)."""
    known = [key for key in EXPORT_ORDER if key in results]
    others = [key for key in results if key not in EXPORT_ORDER]
    rows: list[dict[str, Any]] = []
    for key in known + others:
        rows.extend(_summary_rows(key, results[key]))
    _write_csv(pd.DataFrame(rows, columns=SUMMARY_COLUMNS), path)


def export_case_list_csv(key: str, result: dict[str, Any], path: str) -> list[str]:
    """Simpan daftar case satu analisis beserta aturan dan evidence-nya.

    Menulis tiga file dan mengembalikan path-nya:
    - ``path``               : daftar case terpilih
    - ``<nama>_evidence.csv``: event pembukti
    - ``<nama>_ringkasan.csv``: aturan/filter, jumlah case, dan denominator
    """
    target = Path(path)
    outputs = [
        (target, _case_list_frame(key, result)),
        (_sibling(target, "evidence"), _evidence_frame(key, result)),
        (
            _sibling(target, "ringkasan"),
            pd.DataFrame(_summary_rows(key, result), columns=SUMMARY_COLUMNS),
        ),
    ]
    for file_path, frame in outputs:
        _write_csv(frame, file_path)
    return [str(file_path) for file_path, _ in outputs]


# ---------------------------------------------------------------- penyusun tabel
def _label(key: str) -> str:
    """Teks, bukan angka: Excel lokal Indonesia membaca 11.15 sebagai jam."""
    return f"Exercise {key}"


def _summary_rows(key: str, result: dict[str, Any]) -> list[dict[str, Any]]:
    meta, summary = result["metadata"], result["summary"]
    title = meta.get("title", "")

    if key == KEY_117:
        return [
            {
                "analisis": f"{_label(key)} {row['question']}",
                "judul": title,
                "aturan_filter": row["description"],
                "aturan_tambahan": EXTRA_RULES_117.get(row["question"], ""),
                "jumlah_case": row["case_count"],
                "mean_cycle_time_hari": row["mean_cycle_time_days"],
                "persentase": None,
                "denominator": summary["total_cases"],
            }
            for row in summary["by_question"].to_dict("records")
        ]

    return [
        {
            "analisis": _label(key),
            "judul": title,
            "aturan_filter": meta.get("filter_rule", ""),
            "aturan_tambahan": " | ".join(
                f"{label}: {meta[name]}" for name, label in RULE_LABELS if meta.get(name)
            ),
            "jumlah_case": summary["matching_cases"],
            "mean_cycle_time_hari": None,
            "persentase": summary["percentage"],
            "denominator": summary["total_cases"],
        }
    ]


def _case_list_frame(key: str, result: dict[str, Any]) -> pd.DataFrame:
    per_case = result.get("per_case")
    if per_case is None or (per_case.empty and result["case_ids"]):
        # per_case bersifat opsional pada kontrak; case_ids selalu ada.
        frame = pd.DataFrame({COL_CASE_ID: list(result["case_ids"])})
    else:
        frame = per_case.copy()

    if key == KEY_117:
        # A dan B mencakup semua case, jadi hanya C/D/E yang perlu penanda.
        ids_by_question = result["summary"]["case_ids_by_question"]
        for question in ("C", "D", "E"):
            selected = frame[COL_CASE_ID].isin(set(ids_by_question[question]))
            frame[f"lolos_11.7_{question}"] = selected.map({True: "Ya", False: "Tidak"})

    frame.insert(0, "analisis", _label(key))
    return frame


def _evidence_frame(key: str, result: dict[str, Any]) -> pd.DataFrame:
    evidence = result.get("evidence")
    frame = pd.DataFrame() if evidence is None else evidence.copy()
    first = [col for col in EVIDENCE_FIRST_COLUMNS if col in frame.columns]
    rest = [col for col in frame.columns if col not in first]
    frame = frame[first + rest]
    frame.insert(0, "analisis", _label(key))
    return frame


# ------------------------------------------------------------------ penulisan file
def _sibling(path: Path, suffix: str) -> Path:
    return path.with_name(f"{path.stem}_{suffix}.csv")


def _write_csv(
    frame: pd.DataFrame, path: str | Path, *, float_format: str | None = None
) -> None:
    try:
        frame.to_csv(path, index=False, encoding="utf-8-sig", float_format=float_format)
    except PermissionError as exc:
        raise PermissionError(
            f"Tidak bisa menulis '{path}'. Tutup file itu jika sedang dibuka "
            "(misalnya di Excel), atau pilih folder lain."
        ) from exc


# ====================================================================== Tahap 2
DECIMALS = 4
FLOAT_FORMAT = f"%.{DECIMALS}f"
DURATION_UNIT = "hari"
NO_FILTER = "Tanpa filter (log asli)"
CONTEXT_COLUMNS = ["dataset", "filter"]

STATISTICS_COLUMNS = [*CONTEXT_COLUMNS, "metrik", "nilai", "satuan"]

# (key di summary, label, satuan). Key yang tidak ada di summary dilewati.
STATISTICS_METRICS = (
    ("total_cases", "Jumlah case", "case"),
    ("total_events", "Jumlah event", "event"),
    ("unique_activities", "Aktivitas unik", "aktivitas"),
    ("unique_resources", "Resource unik", "resource"),
    ("start_timestamp", "Event pertama (UTC)", "timestamp"),
    ("end_timestamp", "Event terakhir (UTC)", "timestamp"),
    ("mean_cycle_time_days", "Mean cycle time", DURATION_UNIT),
    ("median_cycle_time_days", "Median cycle time", DURATION_UNIT),
    ("min_cycle_time_days", "Min cycle time", DURATION_UNIT),
    ("max_cycle_time_days", "Max cycle time", DURATION_UNIT),
    ("std_cycle_time_days", "Std dev cycle time", DURATION_UNIT),
    ("mean_events_per_case", "Rata-rata event per case", "event/case"),
)

FILTER_SUMMARY_COLUMNS = [
    *CONTEXT_COLUMNS,
    "tipe_filter",
    "case_input",
    "case_lolos",
    "event_lolos",
    "denominator_case",
    "aturan_denominator",
    "persentase",
    "persentase_dari_input",
    "mean_cycle_time_hari",
    "satuan_durasi",
    "aturan_urutan",
]


TIME_MODES = {
    "starts_in": "dimulai",
    "ends_in": "berakhir",
    "contained": "seluruhnya",
    "intersecting": "beririsan",
}


def describe_filter(spec: Mapping[str, Any]) -> str:
    """Nama filter yang bisa dibaca orang, mis. ``contains 'Review'``.

    Filter tingkat case dengan ``negate: true`` diberi awalan ``NOT``.
    """
    text = _describe_filter_body(spec)
    return f"NOT {text}" if spec.get("negate") else text


def _describe_filter_body(spec: Mapping[str, Any]) -> str:
    kind = spec.get("type") or spec.get("filter_type")
    activity = spec.get("activity")
    if kind == "contains":
        return f"contains '{activity}'"
    if kind == "starts_with":
        return f"starts with '{activity}'"
    if kind == "ends_with":
        return f"ends with '{activity}'"
    if kind == "eventually":
        return f"eventually '{activity}' -> '{spec.get('second_activity')}'"
    if kind in ("repeated", "same_resource"):
        lifecycle = spec.get("lifecycle")
        scope = f"lifecycle {lifecycle}" if lifecycle else "semua lifecycle"
        who = " oleh resource yang sama" if kind == "same_resource" else ""
        return f"{kind} '{activity}' >= {spec.get('min_count', 2)}x{who} ({scope})"
    if kind == "event_activity":
        if spec.get("prefix") is not None:
            return f"hanya event aktivitas berawalan '{spec['prefix']}'"
        return f"hanya event aktivitas {_quoted(spec.get('activities'))}"
    if kind == "event_lifecycle":
        return f"hanya event lifecycle {_quoted(spec.get('values'))}"
    if kind == "case_attribute":
        return _describe_case_attribute(spec)
    if kind == "time_range":
        mode = spec.get("mode")
        verb = TIME_MODES.get(mode, str(mode))
        return f"case {verb} {spec.get('start')} s.d. {spec.get('end')} (zona waktu asli)"
    if kind == "variant_top":
        return f"top {spec.get('k')} variant"
    return str(dict(spec))


def _quoted(values: Any) -> str:
    items = [values] if isinstance(values, str) else list(values or [])
    return ", ".join(f"'{value}'" for value in items)


def _number(value: Any) -> str:
    """10000.0 -> '10000', 12.5 -> '12.5' (tanpa notasi ilmiah)."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _describe_case_attribute(spec: Mapping[str, Any]) -> str:
    name = spec.get("attribute")
    if spec.get("values") is not None:
        return f"{name} = {_quoted(spec['values'])}"
    low, high = spec.get("min"), spec.get("max")
    if low is not None and high is not None:
        return f"{name} {_number(low)}..{_number(high)} (inklusif)"
    if low is not None:
        return f"{name} >= {_number(low)}"
    return f"{name} <= {_number(high)}"


def describe_filters(specs: Sequence[Mapping[str, Any]]) -> str:
    """Rantai filter (AND) dalam satu baris; kosong berarti log asli."""
    return " AND ".join(describe_filter(spec) for spec in specs) or NO_FILTER


def export_statistics_csv(
    stats: Mapping[str, Any],
    path: str | Path,
    *,
    dataset: str,
    filters: Sequence[Mapping[str, Any]] = (),
) -> list[str]:
    """Simpan statistik log aktif.

    ``stats`` boleh hasil ``build_statistics`` (summary, activities, resources,
    per_case) atau ``compute_overview`` (aktivitas ada di
    ``summary["activity_frequencies"]``). Menulis empat file dan mengembalikan path-nya:
    - ``path``                : metrik ringkas (metrik, nilai, satuan)
    - ``<nama>_aktivitas.csv``: frekuensi per aktivitas
    - ``<nama>_resource.csv`` : frekuensi per resource (header saja bila log tanpa resource)
    - ``<nama>_per_case.csv`` : jumlah event dan cycle time tiap case
    """
    summary = stats["summary"]
    context = {"dataset": dataset, "filter": describe_filters(filters)}
    activities = stats.get("activities")
    if activities is None:
        activities = summary.get("activity_frequencies")

    metrics = pd.DataFrame(
        [
            {**context, "metrik": label, "nilai": _format_value(summary[key]), "satuan": unit}
            for key, label, unit in STATISTICS_METRICS
            if key in summary
        ],
        columns=STATISTICS_COLUMNS,
    )
    target = Path(path)
    outputs = [
        (target, metrics),
        (_sibling(target, "aktivitas"), _with_context(activities, context)),
        (_sibling(target, "resource"), _with_context(stats.get("resources"), context)),
        (_sibling(target, "per_case"), _with_context(stats.get("per_case"), context)),
    ]
    for file_path, frame in outputs:
        _write_csv(frame, file_path, float_format=FLOAT_FORMAT)
    return [str(file_path) for file_path, _ in outputs]


def export_filter_result_csv(
    result: Mapping[str, Any],
    path: str | Path,
    *,
    dataset: str,
    filters: Sequence[Mapping[str, Any]] | None = None,
    include_events: bool = True,
) -> list[str]:
    """Simpan hasil ``apply_filter`` beserta nama filter, dataset, dan denominator.

    ``filters`` adalah rantai filter yang menghasilkan ``result`` (mis.
    ``AppState.filter_specs``). Bila ``None``, nama filter diambil dari
    ``result["metadata"]``. Menulis empat file dan mengembalikan path-nya:
    - ``path``               : satu baris ringkasan (case lolos, denominator, persentase)
    - ``<nama>_case.csv``    : case yang lolos beserta cycle time
    - ``<nama>_evidence.csv``: event pembukti
    - ``<nama>_event.csv``   : seluruh event dari case yang lolos (trace utuh);
      dilewati bila ``include_events=False`` (BPIC17: ~780 ribu event, ~170 MB)
    """
    meta, summary = result["metadata"], result["summary"]
    if filters is None:
        filters = [{"type": meta["filter_type"], **meta.get("parameters", {})}]
    context = {"dataset": dataset, "filter": describe_filters(filters)}

    row = {
        **context,
        "tipe_filter": meta["filter_type"],
        "case_input": summary["input_cases"],
        "case_lolos": summary["matching_cases"],
        "event_lolos": summary["filtered_events"],
        "denominator_case": summary["denominator_cases"],
        "aturan_denominator": meta["denominator_rule"],
        "persentase": summary["percentage"],
        "persentase_dari_input": summary["percentage_of_input"],
        "mean_cycle_time_hari": summary["mean_cycle_time_days"],
        "satuan_durasi": DURATION_UNIT,
        "aturan_urutan": meta["order_rule"],
    }
    per_case = result.get("per_case")
    if per_case is None or (per_case.empty and result["case_ids"]):
        per_case = pd.DataFrame({COL_CASE_ID: list(result["case_ids"])})

    target = Path(path)
    outputs = [
        (target, pd.DataFrame([row], columns=FILTER_SUMMARY_COLUMNS)),
        (_sibling(target, "case"), _with_context(per_case, context)),
        (_sibling(target, "evidence"), _with_context(_event_table(result.get("evidence")), context)),
    ]
    for file_path, frame in outputs:
        _write_csv(frame, file_path, float_format=FLOAT_FORMAT)
    written = [str(file_path) for file_path, _ in outputs]
    if include_events:
        # Atribut event ditulis apa adanya (Age 85 tetap 85, bukan 85.0000).
        events_path = _sibling(target, "event")
        _write_csv(_with_context(_event_table(result.get("filtered_df")), context), events_path)
        written.append(str(events_path))
    return written


# ---------------------------------------------------------------- ekspor XES
XES_SUFFIXES = (".xes", ".xes.gz")
# Offset zona waktu asli per event dari loader (kontrak UAS). Dipakai untuk menulis
# timestamp dalam zona waktu aslinya, bukan ditulis sebagai atribut tersendiri.
UTC_OFFSET_COLUMN = "time:utc_offset_minutes"


def export_xes(df: pd.DataFrame, path: str | Path) -> str:
    """Simpan log aktif sebagai XES (``.xes`` atau ``.xes.gz``, gzip otomatis).

    Semua atribut case (``case:*``) dan event ditulis apa adanya; kolom internal
    (berawalan ``_``) dibuang. Urutan event per case mengikuti ``df`` sehingga
    pemutus seri timestamp tetap sama saat file diimpor ulang. Bila ``df`` punya
    kolom ``time:utc_offset_minutes``, timestamp ditulis dalam zona waktu aslinya
    (mis. ``2011-11-01T01:10:00+01:00``); tanpa kolom itu ditulis dalam UTC.
    """
    target = Path(path)
    if not target.name.lower().endswith(XES_SUFFIXES):
        raise ValueError(
            f"Nama file '{target.name}' harus berakhiran .xes atau .xes.gz."
        )
    if df is None or df.empty:
        raise ValueError("Log aktif kosong; tidak ada event yang bisa diekspor.")
    missing = [col for col in (COL_CASE_ID, COL_ACTIVITY, COL_TIMESTAMP) if col not in df.columns]
    if missing:
        raise ValueError(f"Kolom wajib tidak ada: {', '.join(missing)}.")

    import pm4py  # impor lambat: modul ekspor CSV tidak butuh PM4Py

    frame = df[[col for col in df.columns if not str(col).startswith("_")]].copy()
    frame[COL_CASE_ID] = frame[COL_CASE_ID].astype(str)
    if not pd.api.types.is_datetime64_any_dtype(frame[COL_TIMESTAMP]):
        # Kontrak membolehkan timestamp berupa teks ISO-8601; PM4Py butuh tipe tanggal.
        try:
            frame[COL_TIMESTAMP] = pd.to_datetime(frame[COL_TIMESTAMP], utc=True, format="ISO8601")
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Kolom {COL_TIMESTAMP} tidak bisa dibaca sebagai tanggal: {exc}") from exc
    log = pm4py.convert_to_event_log(frame, case_id_key=COL_CASE_ID)
    if UTC_OFFSET_COLUMN in frame.columns:
        # Offset dibawa sebagai atribut event selama konversi (tidak bergantung pada
        # urutan), lalu dilepas dan dipakai untuk mengubah zona waktu timestamp.
        for trace in log:
            for event in trace:
                if UTC_OFFSET_COLUMN not in event:
                    continue
                minutes = event[UTC_OFFSET_COLUMN]
                del event[UTC_OFFSET_COLUMN]
                if minutes is None or pd.isna(minutes):
                    continue
                event[COL_TIMESTAMP] = event[COL_TIMESTAMP].astimezone(
                    timezone(timedelta(minutes=int(minutes)))
                )
    pm4py.write_xes(log, str(target), case_id_key=COL_CASE_ID, show_progress_bar=False)
    return str(target)


def _format_value(value: Any) -> Any:
    """Nilai metrik campuran (int, float, timestamp) dalam satu kolom teks."""
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    if isinstance(value, float):
        return f"{value:.{DECIMALS}f}"
    return value


def _event_table(frame: pd.DataFrame | None) -> pd.DataFrame:
    """Kolom utama di depan, atribut lain menyusul; kolom internal (``_orig_pos``) dibuang."""
    if frame is None:
        return pd.DataFrame()
    public = [col for col in frame.columns if not str(col).startswith("_")]
    first = [col for col in EVIDENCE_FIRST_COLUMNS if col in public]
    return frame[first + [col for col in public if col not in first]].copy()


def _with_context(frame: pd.DataFrame | None, context: dict[str, str]) -> pd.DataFrame:
    out = pd.DataFrame() if frame is None else frame.copy()
    for position, (name, value) in enumerate(context.items()):
        out.insert(position, name, pd.Series(value, index=out.index, dtype="object"))
    return out
