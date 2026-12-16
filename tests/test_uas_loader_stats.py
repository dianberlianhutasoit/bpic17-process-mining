"""Tes UAS untuk loader dan statistik (Husein): zona waktu asli (A6), tipe atribut
case (A3), daftar nilai lifecycle (A2), serta fungsi variant bersama & statistik (A7, 3.4).

Kode aplikasi tetap general-purpose; nama aktivitas/atribut BPIC 2012 hanya dipakai
sebagai contoh uji sintetis dan tes opsional dataset BPIC 2012.
"""

from __future__ import annotations

import gzip
from pathlib import Path
from xml.sax.saxutils import escape

import pandas as pd
import pytest

from src.constants import (
    COL_ACTIVITY,
    COL_CASE_ID,
    COL_LIFECYCLE,
    COL_RESOURCE,
    COL_TIMESTAMP,
)
from src.data_loader import (
    COL_UTC_OFFSET_MINUTES,
    EventLogValidationError,
    _extract_xes_event_utc_offsets,
    get_event_local_timestamps,
    get_lifecycle_values,
    inspect_case_attributes,
    load_xes,
    normalize_case_attributes,
    parse_iso_offset_minutes,
    validate_event_log,
)
from src.filter_engine import apply_filter
from src.overview import (
    VARIANT_STATS_COLUMNS,
    build_statistics,
    build_variants_table,
    compute_case_variants,
    compute_overview,
    compute_variants,
)

AMOUNT = "case:AMOUNT_REQ"


def _write_xes(
    path: Path,
    traces: list[tuple[str, dict[str, str], list[tuple[str, str, str | None]]]],
    *,
    gzip_output: bool = False,
) -> Path:
    """Tulis berkas XES sintetis dengan <global> default untuk menguji parser offset."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8" ?>',
        '<log xes.version="1.0" xmlns="http://www.xes-standard.org/">',
        '  <global scope="event">',
        '    <date key="time:timestamp" value="1970-01-01T00:00:00.000+00:00"/>',
        "  </global>",
    ]
    for case_id, attrs, events in traces:
        lines.append("  <trace>")
        lines.append(f'    <string key="concept:name" value="{escape(case_id)}"/>')
        for key, value in attrs.items():
            lines.append(f'    <string key="{escape(key)}" value="{escape(value)}"/>')
        for activity, stamp, lifecycle in events:
            lines.append("    <event>")
            lines.append(f'      <string key="concept:name" value="{escape(activity)}"/>')
            lines.append(f'      <date key="time:timestamp" value="{stamp}"/>')
            if lifecycle is not None:
                lines.append(
                    f'      <string key="lifecycle:transition" value="{escape(lifecycle)}"/>'
                )
            lines.append("    </event>")
        lines.append("  </trace>")
    lines.append("</log>")
    payload = "\n".join(lines).encode("utf-8")
    if gzip_output:
        with gzip.open(path, "wb") as fh:
            fh.write(payload)
    else:
        path.write_bytes(payload)
    return path


def _frame(rows: list[tuple[str, str, str]]) -> pd.DataFrame:
    return pd.DataFrame(
        [{COL_CASE_ID: c, COL_ACTIVITY: a, COL_TIMESTAMP: t} for c, a, t in rows]
    )


# ------------------------------------------------------------ zona waktu asli (A6)
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2011-11-01T00:30:00.000+01:00", 60),
        ("2011-10-29T01:30:00.000+02:00", 120),
        ("2011-11-01T00:30:00-05:30", -330),
        ("2011-11-01T00:30:00+0100", 60),
        ("2011-11-01T00:30:00Z", 0),
        ("2011-11-01T00:30:00", 0),
        ("2011-11-01", 0),
        ("", 0),
        (None, 0),
    ],
)
def test_parse_iso_offset_minutes(text, expected) -> None:
    assert parse_iso_offset_minutes(text) == expected


def test_parse_iso_offset_rejects_out_of_range_offset() -> None:
    with pytest.raises(EventLogValidationError):
        parse_iso_offset_minutes("2011-11-01T00:30:00+25:00")


def test_parse_offset_from_timezone_aware_timestamp() -> None:
    stamp = pd.Timestamp("2011-11-01T00:30:00+01:00")
    assert parse_iso_offset_minutes(stamp) == 60
    assert parse_iso_offset_minutes(pd.Timestamp("2011-11-01T00:30:00", tz="UTC")) == 0


@pytest.mark.parametrize("gzip_output", [False, True])
def test_load_xes_keeps_original_offset_and_utc_timestamp(tmp_path, gzip_output) -> None:
    path = _write_xes(
        tmp_path / ("zona.xes.gz" if gzip_output else "zona.xes"),
        [
            (
                "K1",
                {},
                [
                    ("A_X", "2011-10-31T23:30:00.000+01:00", "COMPLETE"),
                    ("A_Y", "2011-11-01T00:30:00.000+01:00", "COMPLETE"),
                    ("A_Z", "2011-10-29T01:30:00.000+02:00", "COMPLETE"),
                ],
            ),
            ("K2", {}, [("A_X", "2011-11-02T10:00:00.000+00:00", "COMPLETE")]),
        ],
        gzip_output=gzip_output,
    )
    loaded = load_xes(path)
    df = loaded.dataframe

    # time:timestamp tetap UTC (modul lain tidak rusak) dan terurut kronologis per case.
    assert str(df[COL_TIMESTAMP].dt.tz) == "UTC"
    k1 = df[df[COL_CASE_ID] == "K1"]
    assert k1[COL_ACTIVITY].tolist() == ["A_Z", "A_X", "A_Y"]
    assert k1[COL_TIMESTAMP].tolist() == [
        pd.Timestamp("2011-10-28T23:30:00Z"),
        pd.Timestamp("2011-10-31T22:30:00Z"),
        pd.Timestamp("2011-10-31T23:30:00Z"),
    ]
    # Offset asli tetap melekat pada event masing-masing setelah pengurutan.
    assert k1[COL_UTC_OFFSET_MINUTES].tolist() == [120, 60, 60]
    assert df[df[COL_CASE_ID] == "K2"][COL_UTC_OFFSET_MINUTES].tolist() == [0]
    assert loaded.attributes["has_timezone_offset"] is True


@pytest.mark.parametrize("gzip_output", [False, True])
def test_xes_matches_event_identity_and_restores_xml_order_on_utc_ties(tmp_path, gzip_output) -> None:
    path = _write_xes(
        tmp_path / ("identity.xes.gz" if gzip_output else "identity.xes"),
        [("K1", {}, [
            ("A", "2011-11-01T00:30:00+01:00", "START"),
            ("A", "2011-10-31T23:30:00Z", "COMPLETE"),
            ("B", "2011-11-01T01:30:00+02:00", "COMPLETE"),
        ])],
        gzip_output=gzip_output,
    )
    df = load_xes(path).dataframe
    assert df[COL_TIMESTAMP].nunique() == 1
    assert df[COL_UTC_OFFSET_MINUTES].tolist() == [60, 0, 120]
    reversed_rows = df.iloc[::-1]
    offsets, order = _extract_xes_event_utc_offsets(path, reversed_rows)
    assert offsets.tolist() == [120, 0, 60]
    assert order.tolist() == [2, 1, 0]
    assert reversed_rows.iloc[order][COL_LIFECYCLE].tolist() == ["START", "COMPLETE", "COMPLETE"]
    ranking = compute_variants(df)
    assert ranking["variants"][0]["variant"] == ("A", "A", "B")
    assert apply_filter(df, {"type": "variant_top", "k": 1})["case_ids"] == ["K1"]


def test_xes_does_not_substitute_utc_for_missing_offset(tmp_path) -> None:
    path = _write_xes(tmp_path / "unknown.xes", [("K1", {}, [
        ("A", "2011-11-01T01:00:00Z", "COMPLETE"),
        ("B", "2011-11-01T02:00:00", "COMPLETE"),
    ])])
    loaded = load_xes(path)
    df = loaded.dataframe
    assert df[COL_UTC_OFFSET_MINUTES].iloc[0] == 0
    assert pd.isna(df[COL_UTC_OFFSET_MINUTES].iloc[1])
    assert pd.isna(get_event_local_timestamps(df).iloc[1])
    assert not loaded.attributes["has_timezone_offset"]
    assert not build_statistics(df)["summary"]["has_timezone_offset"]
    assert any("Offset zona waktu asli" in warning for warning in loaded.warnings)
    with pytest.raises(ValueError, match=COL_UTC_OFFSET_MINUTES):
        apply_filter(df, {"type": "time_range", "mode": "starts_in",
                          "start": "2011-11-01", "end": "2011-11-30"})


def test_xes_offset_requires_matching_resource_and_handles_ambiguous_occurrences(tmp_path) -> None:
    path = _write_xes(tmp_path / "ambiguous.xes", [("K1", {}, [
        ("A", "2011-11-01T00:30:00+01:00", "COMPLETE"),
        ("A", "2011-10-31T23:30:00Z", "COMPLETE"),
    ])])
    df = load_xes(path).dataframe
    assert df[COL_UTC_OFFSET_MINUTES].isna().all()
    assert len(df) == 2
    with pytest.raises(ValueError, match="Identitas event"):
        _extract_xes_event_utc_offsets(path, df.assign(**{COL_RESOURCE: "other"}))


def test_local_timestamps_follow_xes_text_not_utc(tmp_path) -> None:
    path = _write_xes(
        tmp_path / "lokal.xes",
        [
            (
                "K1",
                {},
                [
                    ("A_X", "2011-10-31T23:30:00.000+01:00", None),
                    ("A_Y", "2011-11-01T00:30:00.000+01:00", None),
                    ("A_Z", "2011-12-01T00:15:00.000+01:00", None),
                ],
            )
        ],
    )
    df = load_xes(path).dataframe
    local = get_event_local_timestamps(df)
    # Teks asli: 31 Okt 23:30, 1 Nov 00:30, 1 Des 00:15 (di UTC: Okt, Okt, Nov!).
    assert local.tolist() == [
        pd.Timestamp("2011-10-31 23:30:00"),
        pd.Timestamp("2011-11-01 00:30:00"),
        pd.Timestamp("2011-12-01 00:15:00"),
    ]
    assert df[COL_TIMESTAMP].dt.month.tolist() == [10, 10, 11]
    assert local.dt.month.tolist() == [10, 11, 12]


def test_local_timestamps_do_not_mutate_input(tmp_path) -> None:
    df = load_xes(
        _write_xes(tmp_path / "m.xes", [("K1", {}, [("A", "2011-11-01T00:30:00+01:00", None)])])
    ).dataframe
    snapshot = df.copy(deep=True)
    get_event_local_timestamps(df)
    pd.testing.assert_frame_equal(df, snapshot)


def test_local_timestamps_keep_nanosecond_precision() -> None:
    df = pd.DataFrame({
        COL_TIMESTAMP: pd.array(["2011-10-31T23:30:00.000000001Z"], dtype="datetime64[ns, UTC]"),
        COL_UTC_OFFSET_MINUTES: [60],
    })
    assert get_event_local_timestamps(df).iloc[0] == pd.Timestamp("2011-11-01T00:30:00.000000001")


def test_offset_column_is_derived_for_dataframe_input() -> None:
    raw = _frame(
        [
            ("K1", "A", "2011-11-01T00:30:00+01:00"),
            ("K1", "B", "2011-11-01T09:00:00+02:00"),
        ]
    )
    validated, attrs, _ = validate_event_log(raw)
    assert validated[COL_UTC_OFFSET_MINUTES].tolist() == [60, 120]
    assert COL_UTC_OFFSET_MINUTES not in raw.columns
    assert attrs["has_timezone_offset"] is True


def test_offset_column_is_internal_in_loader_and_discoverable_by_filter_panel(tmp_path) -> None:
    loaded = load_xes(
        _write_xes(tmp_path / "i.xes", [("K1", {}, [("A", "2011-11-01T00:30:00+01:00", None)])])
    )
    attrs = loaded.attributes
    assert COL_UTC_OFFSET_MINUTES not in attrs["event_attributes"]
    assert COL_UTC_OFFSET_MINUTES not in attrs["all_columns"]
    assert COL_UTC_OFFSET_MINUTES in attrs["internal_columns"]
    # attribute_summary mencantumkan semua kolom aktif agar FilterPanel.log_columns mengaktifkan A6.
    summary = build_statistics(loaded.dataframe)["summary"]
    assert COL_UTC_OFFSET_MINUTES in summary["attribute_summary"]["attribute"].tolist()
    assert summary["has_timezone_offset"] is True


@pytest.mark.parametrize("bad_offset", [1440, -1440, 60.5, None, "bad"])
def test_validate_event_log_rejects_invalid_explicit_offset(bad_offset) -> None:
    df = _frame([("K1", "A", "2011-11-01T00:30:00Z")])
    df[COL_UTC_OFFSET_MINUTES] = pd.Series([bad_offset], dtype=object)
    with pytest.raises(EventLogValidationError):
        validate_event_log(df)


def test_empty_allowed_log_has_offset_column() -> None:
    empty = pd.DataFrame(columns=[COL_CASE_ID, COL_ACTIVITY, COL_TIMESTAMP])
    validated, _, _ = validate_event_log(empty, allow_empty=True)
    assert COL_UTC_OFFSET_MINUTES in validated.columns


# ------------------------------------------------------------- atribut case (A3)
def test_numeric_text_case_attribute_is_converted_when_all_values_valid() -> None:
    df = pd.DataFrame(
        {
            COL_CASE_ID: ["173688", "173688", "173691", "173694"],
            AMOUNT: ["10000", "10000", "20000", "15000.5"],
            "case:Goal": ["Car", "Car", "Boat", "Car"],
        }
    )
    out = normalize_case_attributes(df)
    assert pd.api.types.is_float_dtype(out[AMOUNT])
    assert out[AMOUNT].tolist() == [10000.0, 10000.0, 20000.0, 15000.5]
    assert df[AMOUNT].tolist() == ["10000", "10000", "20000", "15000.5"]  # asli utuh
    assert not pd.api.types.is_numeric_dtype(out["case:Goal"])
    # case:concept:name yang seluruhnya digit (seperti BPIC 2012) wajib tetap teks!
    assert not pd.api.types.is_numeric_dtype(out[COL_CASE_ID])
    assert out[COL_CASE_ID].tolist() == ["173688", "173688", "173691", "173694"]


def test_integer_text_becomes_int64() -> None:
    df = pd.DataFrame({COL_CASE_ID: ["K1", "K2"], AMOUNT: ["10000", "20000"]})
    out = normalize_case_attributes(df)
    assert str(out[AMOUNT].dtype) == "int64"


@pytest.mark.parametrize(
    "values",
    [
        ["100", "abc"],
        ["007", "123"],
        ["100", ""],
        ["100", "nan"],
        ["100", "inf"],
    ],
)
def test_case_attribute_stays_text_unless_every_value_is_valid(values) -> None:
    df = pd.DataFrame({COL_CASE_ID: [f"K{i}" for i in range(len(values))], AMOUNT: values})
    out = normalize_case_attributes(df)
    assert not pd.api.types.is_numeric_dtype(out[AMOUNT])
    types, _ = inspect_case_attributes(out)
    assert types[AMOUNT] == "text"


def test_missing_values_do_not_block_numeric_conversion() -> None:
    df = pd.DataFrame({COL_CASE_ID: ["K1", "K2", "K3"], AMOUNT: ["10", None, "30"]})
    out = normalize_case_attributes(df)
    assert pd.api.types.is_float_dtype(out[AMOUNT])
    assert out[AMOUNT].isna().tolist() == [False, True, False]


def test_inspect_case_attributes_reports_types_ranges_and_values() -> None:
    df = normalize_case_attributes(
        pd.DataFrame(
            {
                COL_CASE_ID: ["173688", "173691", "173694"],
                AMOUNT: ["5000", "12000", "30000"],
                "case:Goal": ["Car", "Boat", "Car"],
            }
        )
    )
    types, details = inspect_case_attributes(df)
    assert types == {COL_CASE_ID: "text", AMOUNT: "numeric", "case:Goal": "text"}
    by_name = {d["attribute"]: d for d in details}
    assert (by_name[AMOUNT]["min"], by_name[AMOUNT]["max"]) == (5000, 30000)
    assert by_name[AMOUNT]["type_label"] == "angka"
    assert by_name["case:Goal"]["values"] == ["Boat", "Car"]
    assert by_name["case:Goal"]["type_label"] == "teks"
    assert by_name[COL_CASE_ID]["is_case_id"] is True
    assert by_name[COL_CASE_ID]["values"] == []


def test_load_xes_reports_case_attribute_types_and_numeric_dtype_in_summary(tmp_path) -> None:
    path = _write_xes(
        tmp_path / "atribut.xes",
        [
            ("173688", {"AMOUNT_REQ": "10000", "Goal": "Car"}, [("A", "2011-11-01T10:00:00+01:00", None)]),
            ("173691", {"AMOUNT_REQ": "20000", "Goal": "Boat"}, [("A", "2011-11-02T10:00:00+01:00", None)]),
        ],
    )
    loaded = load_xes(path)
    attrs = loaded.attributes
    assert attrs["case_attribute_types"][AMOUNT] == "numeric"
    assert attrs["case_attribute_types"]["case:Goal"] == "text"
    assert attrs["case_attribute_types"][COL_CASE_ID] == "text"
    assert pd.api.types.is_numeric_dtype(loaded.dataframe[AMOUNT])

    stats = build_statistics(loaded.dataframe)
    summary = stats["summary"]
    assert summary["case_attribute_types"][AMOUNT] == "numeric"
    assert AMOUNT in summary["case_attributes"]
    attr_df = summary["attribute_summary"].set_index("attribute")
    assert attr_df.loc[AMOUNT, "scope"] == "case"
    assert attr_df.loc[AMOUNT, "dtype"] == "int64"


# ------------------------------------------------------------ nilai lifecycle (A2)
def test_lifecycle_values_are_reported_everywhere(tmp_path) -> None:
    path = _write_xes(
        tmp_path / "lc.xes",
        [
            (
                "K1",
                {},
                [
                    ("A", "2011-11-01T10:00:00+01:00", "SCHEDULE"),
                    ("A", "2011-11-01T11:00:00+01:00", "COMPLETE"),
                    ("B", "2011-11-01T12:00:00+01:00", "START"),
                ],
            )
        ],
    )
    loaded = load_xes(path)
    expected = ["COMPLETE", "SCHEDULE", "START"]
    assert loaded.attributes["lifecycle_values"] == expected
    assert get_lifecycle_values(loaded.dataframe) == expected
    summary = build_statistics(loaded.dataframe)["summary"]
    assert summary["lifecycle_transitions"] == expected
    assert summary["lifecycle_values"] == expected


def test_lifecycle_values_empty_without_lifecycle_column() -> None:
    df = _frame([("K1", "A", "2011-11-01T10:00:00+00:00")])
    assert get_lifecycle_values(df) == []
    assert build_statistics(df)["summary"]["lifecycle_values"] == []


# ------------------------------------------------------------- variant (A7, 3.4)
def _variant_log() -> pd.DataFrame:
    # A,B,C -> 3 case; A,C -> 2 case; A,B -> 1 case; A,D -> 1 case.
    rows: list[tuple[str, str, str]] = []
    t = 0

    def add(case: str, acts: list[str]) -> None:
        nonlocal t
        for act in acts:
            t += 1
            rows.append((case, act, f"2020-01-01T00:{t // 60:02d}:{t % 60:02d}+00:00"))

    add("c1", ["A", "B", "C"])
    add("c2", ["A", "C"])
    add("c3", ["A", "B", "C"])
    add("c4", ["A", "B"])
    add("c5", ["A", "B", "C"])
    add("c6", ["A", "C"])
    add("c7", ["A", "D"])
    return _frame(rows)


def test_compute_variants_conforms_to_variant_ranking_contract() -> None:
    ranking = compute_variants(_variant_log())
    assert "variants" in ranking and "tie_breaker" in ranking
    assert isinstance(ranking["tie_breaker"], str) and ranking["tie_breaker"].strip()
    assert ranking["variant_count"] == 4
    assert ranking["total_cases"] == 7

    entries = ranking["variants"]
    assert [e["variant"] for e in entries] == [
        ("A", "B", "C"),
        ("A", "C"),
        ("A", "B"),
        ("A", "D"),
    ]
    assert [e["case_ids"] for e in entries] == [
        ["c1", "c3", "c5"],
        ["c2", "c6"],
        ["c4"],
        ["c7"],
    ]
    assert [e["case_count"] for e in entries] == [3, 2, 1, 1]
    assert [e["rank"] for e in entries] == [1, 2, 3, 4]
    assert [e["case_percentage"] for e in entries] == pytest.approx(
        [42.8571, 28.5714, 14.2857, 14.2857]
    )

    table = ranking["table"]
    assert list(table.columns) == VARIANT_STATS_COLUMNS
    assert table["variant"].tolist() == ["A -> B -> C", "A -> C", "A -> B", "A -> D"]
    assert table["case_count"].tolist() == [3, 2, 1, 1]
    assert table["rank"].tolist() == [1, 2, 3, 4]
    pd.testing.assert_frame_equal(build_variants_table(_variant_log()), table)


def test_variant_ties_are_broken_deterministically_by_activity_tuple() -> None:
    ranking = compute_variants(_variant_log())
    assert [e["variant"] for e in ranking["variants"][2:]] == [("A", "B"), ("A", "D")]
    shuffled = _variant_log().sample(frac=1.0, random_state=7)
    assert [e["variant"] for e in compute_variants(shuffled)["variants"]] == [
        e["variant"] for e in ranking["variants"]
    ]


def test_variant_sorts_by_time_and_uses_original_order_for_equal_timestamps() -> None:
    df = _frame(
        [
            ("k1", "Late", "2020-01-01T10:00:00+00:00"),
            ("k1", "First", "2020-01-01T08:00:00+00:00"),
            ("k2", "Tie1", "2020-01-01T09:00:00+00:00"),
            ("k2", "Tie2", "2020-01-01T09:00:00+00:00"),
        ]
    )
    ranking = compute_variants(df)
    assert {e["variant"] for e in ranking["variants"]} == {
        ("First", "Late"),
        ("Tie1", "Tie2"),
    }


def test_variants_do_not_depend_on_index_order_or_duplicate_index() -> None:
    df = _variant_log()
    reindexed = df.iloc[::-1].copy()
    reindexed.index = [3] * len(df)
    assert [e["variant"] for e in compute_variants(reindexed)["variants"]] == [
        e["variant"] for e in compute_variants(df)["variants"]
    ]


def test_case_variant_mapping_and_statistics_consistency() -> None:
    df = _variant_log()
    ranking = compute_variants(df)
    mapping = compute_case_variants(df).set_index(COL_CASE_ID)
    assert mapping.loc["c4", "variant"] == "A -> B"
    assert mapping.loc["c4", "rank"] == 3
    assert mapping.loc["c7", "variant_tuple"] == ("A", "D")
    assert len(mapping) == 7

    stats = build_statistics(df)
    assert stats["summary"]["variant_count"] == len(ranking["variants"]) == 4
    assert stats["summary"]["variant_tie_breaker"] == ranking["tie_breaker"]
    pd.testing.assert_frame_equal(stats["variants"], ranking["table"])
    metrics = stats["summary"]["overview_metrics"].set_index("metric")
    assert metrics.loc["Process Variants", "value"] == 4
    assert compute_overview(df)["summary"]["variant_count"] == 4


def test_variant_count_follows_filtered_log() -> None:
    df = _variant_log()
    subset = df[df[COL_CASE_ID].isin(["c1", "c2"])]
    assert build_statistics(subset)["summary"]["variant_count"] == 2


def test_empty_log_has_zero_variants_not_an_error() -> None:
    empty = pd.DataFrame(columns=[COL_CASE_ID, COL_ACTIVITY, COL_TIMESTAMP])
    stats = build_statistics(empty)
    ranking = compute_variants(empty)
    assert ranking["variants"] == []
    assert ranking["variant_count"] == 0
    assert isinstance(ranking["tie_breaker"], str) and ranking["tie_breaker"]
    assert stats["summary"]["variant_count"] == 0
    assert stats["variants"].empty
    assert list(stats["variants"].columns) == VARIANT_STATS_COLUMNS
    assert compute_case_variants(empty).empty


def test_variant_functions_do_not_mutate_input() -> None:
    df = _variant_log()
    snapshot = df.copy(deep=True)
    compute_variants(df)
    compute_case_variants(df)
    build_statistics(df)
    pd.testing.assert_frame_equal(df, snapshot)


def test_variant_requires_mandatory_columns() -> None:
    with pytest.raises(EventLogValidationError):
        compute_variants(pd.DataFrame({"foo": [1]}))


def test_single_activity_cases_each_form_a_variant() -> None:
    df = _frame([("k1", "A", "2020-01-01T00:00:00+00:00"), ("k2", "B", "2020-01-01T00:00:00+00:00")])
    ranking = compute_variants(df)
    assert [e["case_count"] for e in ranking["variants"]] == [1, 1]
    assert [e["variant"] for e in ranking["variants"]] == [("A",), ("B",)]


def test_lifecycle_does_not_change_variant_definition() -> None:
    """Variant = urutan concept:name; baris dengan lifecycle berbeda tetap satu event tiap baris."""
    df = _frame(
        [
            ("k1", "A", "2020-01-01T00:00:00+00:00"),
            ("k1", "A", "2020-01-01T01:00:00+00:00"),
        ]
    )
    df[COL_LIFECYCLE] = ["start", "complete"]
    assert [e["variant"] for e in compute_variants(df)["variants"]] == [("A", "A")]


def test_real_bpic2012_matches_reference_numbers_if_present() -> None:
    """Validasi BPIC 2012 terhadap angka acuan Shakila (otomatis jalan bila dataset ada di data/)."""
    candidates = (
        Path("data/BPI_Challenge_2012.xes.gz"),
        Path("data/BPI_Challenge_2012.xes"),
        Path("data/BPI Challenge 2012.xes.gz"),
        Path("data/BPI Challenge 2012.xes"),
    )
    dataset_path = next((p for p in candidates if p.exists()), None)
    if dataset_path is None:
        pytest.skip("Dataset BPIC 2012 belum ditempatkan di folder data/.")

    loaded = load_xes(dataset_path)
    df = loaded.dataframe
    stats = build_statistics(df)
    summary = stats["summary"]

    # Acuan docs/uas_reference_bpic2012.md: 13.087 case, 262.200 event, 24 aktivitas, 4.366 variant
    assert loaded.total_cases == 13087
    assert loaded.total_events == 262200
    assert summary["unique_activities"] == 24
    assert summary["variant_count"] == 4366
    assert summary["lifecycle_values"] == ["COMPLETE", "SCHEDULE", "START"]
    assert pd.api.types.is_numeric_dtype(df[AMOUNT])
    assert summary["case_attribute_types"][AMOUNT] == "numeric"

    # A6: tanggal lokal event pertama di November 2011 harus tepat 2.940 case (bukan 2.944 UTC)
    local_ts = get_event_local_timestamps(df)
    first_local = local_ts.groupby(df[COL_CASE_ID], sort=False).first()
    nov_2011_local = ((first_local.dt.year == 2011) & (first_local.dt.month == 11)).sum()
    assert int(nov_2011_local) == 2940

    # A7: 5 variant teratas berjumlah 3.429, 1.872, 271, 209, 160 case
    assert stats["variants"]["case_count"].head(5).tolist() == [3429, 1872, 271, 209, 160]
