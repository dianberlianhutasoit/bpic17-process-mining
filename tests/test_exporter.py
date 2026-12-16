"""Unit test ekspor CSV (F07) memakai hasil analisis asli pada log sintetis."""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest

from src.advanced_analysis import run_all_advanced
from src.analysis_117 import analyze_117
from src.constants import (
    COL_ACTIVITY,
    COL_CASE_ID,
    COL_LIFECYCLE,
    COL_RESOURCE,
    COL_TIMESTAMP,
)
from src.exporter import (
    FILTER_SUMMARY_COLUMNS,
    NO_FILTER,
    STATISTICS_COLUMNS,
    SUMMARY_COLUMNS,
    UTC_OFFSET_COLUMN,
    describe_filter,
    describe_filters,
    export_case_list_csv,
    export_filter_result_csv,
    export_statistics_csv,
    export_summary_csv,
    export_xes,
)
from src.filter_engine import apply_filter
from src.overview import compute_overview

FRAUD = "W_Assess potential fraud"
COLUMNS = [COL_CASE_ID, COL_ACTIVITY, COL_TIMESTAMP, COL_LIFECYCLE, COL_RESOURCE]


def _day(number: int) -> str:
    return f"2020-01-{number:02d} 10:00:00.500+00:00"


ROWS = [
    # C1: accepted dua kali, durasi 2 hari
    ("C1", "A_Create Application", _day(1), "complete", "U1"),
    ("C1", "O_Accepted", _day(2), "complete", "U1"),
    ("C1", "O_Accepted", _day(3), "complete", "U1"),
    # C2: refused + accepted (lolos C dan D), durasi 3 hari
    ("C2", "O_Refused", _day(1), "complete", "U1"),
    ("C2", "O_Accepted", _day(4), "complete", "U1"),
    # C3: cancelled di tengah lalu accepted (lolos C dan 11.22), durasi 4 hari
    ("C3", "O_Cancelled", _day(1), "complete", "U1"),
    ("C3", "A_Pending", _day(2), "complete", "U1"),
    ("C3", "O_Accepted", _day(5), "complete", "U2"),
    # C4: cancelled sebagai event terakhir (lolos E), durasi 8 hari
    ("C4", "A_Create Application", _day(1), "complete", "U1"),
    ("C4", "O_Cancelled", _day(9), "complete", "U1"),
    # C5: complete 2x resource sama; U2 juga 2x, jadi dua baris pada 11.18
    ("C5", FRAUD, _day(1), "complete", "U1"),
    ("C5", FRAUD, _day(2), "complete", "U1"),
    ("C5", FRAUD, _day(3), "complete", "U2"),
    ("C5", FRAUD, _day(4), "complete", "U2"),
    # C6: complete 2x resource berbeda (hanya 11.15)
    ("C6", FRAUD, _day(1), "complete", "U1"),
    ("C6", FRAUD, _day(2), "complete", "U2"),
]


def _analyze(rows: list[tuple]) -> dict[str, dict]:
    df = pd.DataFrame(rows, columns=COLUMNS)
    df[COL_TIMESTAMP] = pd.to_datetime(df[COL_TIMESTAMP], utc=True)
    df["OfferID"] = None  # atribut XES tambahan
    return {"11.7": analyze_117(df), **run_all_advanced(df)}


@pytest.fixture(scope="module")
def results() -> dict[str, dict]:
    return _analyze(ROWS)


def _read(path: str | Path) -> pd.DataFrame:
    return pd.read_csv(path, encoding="utf-8-sig")


# -------------------------------------------------------------------- ringkasan
def test_summary_has_eight_answers_in_exercise_order(results, tmp_path) -> None:
    path = tmp_path / "ringkasan.csv"
    shuffled = {k: results[k] for k in ("11.22", "11.15", "11.7", "11.18")}
    assert export_summary_csv(shuffled, str(path)) is None

    out = _read(path)
    assert list(out.columns) == SUMMARY_COLUMNS
    assert out["analisis"].tolist() == [
        *[f"Exercise 11.7 {q}" for q in "ABCDE"],
        "Exercise 11.15", "Exercise 11.18", "Exercise 11.22",
    ]


def test_summary_values_match_hand_calculation(results, tmp_path) -> None:
    path = tmp_path / "ringkasan.csv"
    export_summary_csv(results, str(path))
    out = _read(path)
    out = out.set_index(out["analisis"].str.removeprefix("Exercise "))

    assert out["jumlah_case"].to_dict() == {
        "11.7 A": 6, "11.7 B": 6, "11.7 C": 3, "11.7 D": 1, "11.7 E": 1,
        "11.15": 2, "11.18": 1, "11.22": 1,
    }
    assert (out["denominator"] == 6).all()
    # durasi: C1=2, C2=3, C3=4, C4=8, C5=3, C6=1
    assert out.loc["11.7 B", "mean_cycle_time_hari"] == 3.5
    assert out.loc["11.7 C", "mean_cycle_time_hari"] == 3.0
    assert out.loc["11.7 E", "mean_cycle_time_hari"] == 8.0
    assert pd.isna(out.loc["11.7 A", "mean_cycle_time_hari"])
    assert out.loc["11.22", "persentase"] == pytest.approx(16.6667)
    assert out["aturan_filter"].notna().all()
    assert "Denominator:" in out.loc["11.22", "aturan_tambahan"]
    assert "Resource:" in out.loc["11.18", "aturan_tambahan"]


def test_summary_only_contains_analyses_that_were_run(results, tmp_path) -> None:
    path = tmp_path / "ringkasan.csv"
    export_summary_csv({"11.18": results["11.18"]}, str(path))
    assert _read(path)["analisis"].tolist() == ["Exercise 11.18"]


def test_summary_of_empty_log_does_not_invent_rows(tmp_path) -> None:
    # analyze_117 mengembalikan by_question kosong untuk log kosong (loader juga
    # menolak log kosong), jadi exporter tidak boleh mengarang baris 11.7.
    path = tmp_path / "ringkasan.csv"
    export_summary_csv(_analyze([]), str(path))
    out = _read(path)
    assert out["analisis"].tolist() == ["Exercise 11.15", "Exercise 11.18", "Exercise 11.22"]
    assert (out["jumlah_case"] == 0).all()


# ------------------------------------------------------------ daftar case + evidence
@pytest.mark.parametrize("key", ["11.7", "11.15", "11.18", "11.22"])
def test_case_export_writes_three_files_matching_result(results, key, tmp_path) -> None:
    path = tmp_path / "case_list.csv"
    written = export_case_list_csv(key, results[key], str(path))

    assert [Path(p).name for p in written] == [
        "case_list.csv", "case_list_evidence.csv", "case_list_ringkasan.csv",
    ]
    cases, evidence, summary = (_read(p) for p in written)
    assert sorted(cases[COL_CASE_ID].unique()) == sorted(results[key]["case_ids"])
    assert len(evidence) == len(results[key]["evidence"])
    for frame in (cases, evidence):
        assert (frame["analisis"] == f"Exercise {key}").all()
    assert (summary["denominator"] == 6).all()
    assert summary["aturan_filter"].notna().all()


def test_117_case_list_marks_each_subquestion(results, tmp_path) -> None:
    path = tmp_path / "c.csv"
    export_case_list_csv("11.7", results["11.7"], str(path))
    out = _read(path).set_index(COL_CASE_ID)

    def passed(question: str) -> list[str]:
        return out.index[out[f"lolos_11.7_{question}"] == "Ya"].tolist()

    assert len(out) == 6
    assert passed("C") == ["C1", "C2", "C3"]
    assert passed("D") == ["C2"]
    assert passed("E") == ["C4"]


def test_1118_keeps_one_row_per_case_resource_pair(results, tmp_path) -> None:
    path = tmp_path / "c.csv"
    export_case_list_csv("11.18", results["11.18"], str(path))
    out = _read(path)
    assert out[COL_CASE_ID].tolist() == ["C5", "C5"]
    assert sorted(out[COL_RESOURCE]) == ["U1", "U2"]


def test_evidence_puts_main_columns_first_and_keeps_extra_attributes(results, tmp_path) -> None:
    path = tmp_path / "c.csv"
    written = export_case_list_csv("11.22", results["11.22"], str(path))
    columns = list(_read(written[1]).columns)
    assert columns[:6] == ["analisis", COL_CASE_ID, COL_TIMESTAMP, COL_ACTIVITY, COL_LIFECYCLE, COL_RESOURCE]
    assert "evidence_role" in columns and "OfferID" in columns


def test_evidence_timestamp_survives_round_trip(results, tmp_path) -> None:
    path = tmp_path / "c.csv"
    written = export_case_list_csv("11.15", results["11.15"], str(path))
    restored = pd.to_datetime(_read(written[1])[COL_TIMESTAMP], utc=True)
    assert restored.tolist() == results["11.15"]["evidence"][COL_TIMESTAMP].tolist()


@pytest.mark.parametrize("key", ["11.7", "11.15", "11.18", "11.22"])
def test_empty_result_still_writes_headers(key, tmp_path) -> None:
    path = tmp_path / "c.csv"
    written = export_case_list_csv(key, _analyze([])[key], str(path))
    for file_path in written[:2]:
        out = _read(file_path)
        assert out.empty
        assert {"analisis", COL_CASE_ID} <= set(out.columns)


def test_per_case_is_optional(results, tmp_path) -> None:
    result = {k: v for k, v in results["11.15"].items() if k not in ("per_case", "evidence")}
    path = tmp_path / "c.csv"
    export_case_list_csv("11.15", result, str(path))
    assert _read(path)[COL_CASE_ID].tolist() == ["C5", "C6"]


def test_export_does_not_modify_the_result(results, tmp_path) -> None:
    before = {k: results["11.7"][k].copy() for k in ("per_case", "evidence")}
    export_case_list_csv("11.7", results["11.7"], str(tmp_path / "c.csv"))
    for name, frame in before.items():
        pd.testing.assert_frame_equal(results["11.7"][name], frame)


# ------------------------------------------------------------------------- file
def test_files_start_with_utf8_bom_for_excel(results, tmp_path) -> None:
    path = tmp_path / "c.csv"
    for file_path in export_case_list_csv("11.7", results["11.7"], str(path)):
        assert Path(file_path).read_bytes().startswith(b"\xef\xbb\xbf")


def test_locked_file_gives_readable_message(results, tmp_path, monkeypatch) -> None:
    def locked(*_args, **_kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(pd.DataFrame, "to_csv", locked)
    with pytest.raises(PermissionError, match="Tutup file"):
        export_summary_csv(results, str(tmp_path / "x.csv"))


# ============================================================ Tahap 2 (general purpose)
CONTAINS_REVIEW = {"type": "contains", "activity": "Review"}
REPEATED_REVIEW = {"type": "repeated", "activity": "Review", "min_count": 2, "lifecycle": "complete"}
CHAIN = [CONTAINS_REVIEW, REPEATED_REVIEW]
CHAIN_NAME = "contains 'Review' AND repeated 'Review' >= 2x (lifecycle complete)"


@pytest.fixture
def chained(synthetic_df) -> dict:
    """contains Review (C01,C02,C05,C06,C07) lalu Review >= 2x (C05,C06,C07)."""
    first = apply_filter(synthetic_df, CONTAINS_REVIEW, original_case_count=14)
    return apply_filter(first["filtered_df"], REPEATED_REVIEW, original_case_count=14)


def _text(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8-sig")


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        (CONTAINS_REVIEW, "contains 'Review'"),
        ({"type": "ends_with", "activity": "Close"}, "ends with 'Close'"),
        (REPEATED_REVIEW, "repeated 'Review' >= 2x (lifecycle complete)"),
        (
            {"type": "same_resource", "activity": "Audit", "min_count": 3, "lifecycle": None},
            "same_resource 'Audit' >= 3x oleh resource yang sama (semua lifecycle)",
        ),
        (
            {"type": "eventually", "activity": "A", "second_activity": "B"},
            "eventually 'A' -> 'B'",
        ),
        # Tipe filter UAS (kontrak docs/uas_contract.md)
        ({"type": "starts_with", "activity": "A_SUBMITTED"}, "starts with 'A_SUBMITTED'"),
        (
            {"type": "contains", "activity": "O_ACCEPTED", "negate": True},
            "NOT contains 'O_ACCEPTED'",
        ),
        ({"type": "contains", "activity": "X", "negate": False}, "contains 'X'"),
        (
            {"type": "event_activity", "prefix": "A_"},
            "hanya event aktivitas berawalan 'A_'",
        ),
        (
            {"type": "event_activity", "activities": ["A_X", "A_Y"]},
            "hanya event aktivitas 'A_X', 'A_Y'",
        ),
        (
            {"type": "event_lifecycle", "values": ["complete"]},
            "hanya event lifecycle 'complete'",
        ),
        (
            {"type": "case_attribute", "attribute": "case:AMOUNT_REQ", "min": 10000.0, "max": 20000},
            "case:AMOUNT_REQ 10000..20000 (inklusif)",
        ),
        ({"type": "case_attribute", "attribute": "case:X", "min": 2.5}, "case:X >= 2.5"),
        ({"type": "case_attribute", "attribute": "case:X", "max": 7}, "case:X <= 7"),
        (
            {"type": "case_attribute", "attribute": "case:Kind", "values": ["a", "b"]},
            "case:Kind = 'a', 'b'",
        ),
        (
            {"type": "time_range", "mode": "starts_in", "start": "2011-11-01", "end": "2011-11-30"},
            "case dimulai 2011-11-01 s.d. 2011-11-30 (zona waktu asli)",
        ),
        (
            {"type": "time_range", "mode": "contained", "start": "2011-11-01", "end": "2011-11-30", "negate": True},
            "NOT case seluruhnya 2011-11-01 s.d. 2011-11-30 (zona waktu asli)",
        ),
        ({"type": "variant_top", "k": 5}, "top 5 variant"),
    ],
)
def test_describe_filter(spec, expected) -> None:
    assert describe_filter(spec) == expected


def test_describe_filters_joins_uas_chain() -> None:
    chain = [
        {"type": "contains", "activity": "A_APPROVED"},
        {"type": "contains", "activity": "O_ACCEPTED", "negate": True},
    ]
    assert describe_filters(chain) == "contains 'A_APPROVED' AND NOT contains 'O_ACCEPTED'"


def test_describe_filters_chain_and_no_filter() -> None:
    assert describe_filters(CHAIN) == CHAIN_NAME
    assert describe_filters([]) == NO_FILTER


# ------------------------------------------------------------- statistik log aktif
def test_statistics_export_of_original_log(synthetic_df, tmp_path) -> None:
    written = export_statistics_csv(
        compute_overview(synthetic_df), tmp_path / "stat.csv", dataset="Sintetis"
    )
    assert [Path(p).name for p in written] == [
        "stat.csv", "stat_aktivitas.csv", "stat_resource.csv", "stat_per_case.csv",
    ]
    metrics, activities, _resources, per_case = (_read(p) for p in written)
    assert list(metrics.columns) == STATISTICS_COLUMNS
    for frame in (metrics, activities, per_case):
        assert (frame["dataset"] == "Sintetis").all()
        assert (frame["filter"] == NO_FILTER).all()
    values = metrics.set_index("metrik")
    assert values.loc["Jumlah case", "nilai"] == "14"
    assert values.loc["Jumlah event", "nilai"] == "38"
    assert values.loc["Mean cycle time", "satuan"] == "hari"
    assert len(activities) == synthetic_df["concept:name"].nunique()
    assert sorted(per_case["case:concept:name"]) == [f"C{i:02d}" for i in range(1, 15)]


def test_statistics_export_of_filtered_log_names_the_filter(chained, tmp_path) -> None:
    stats = compute_overview(chained["filtered_df"])
    written = export_statistics_csv(stats, tmp_path / "s.csv", dataset="Sintetis", filters=CHAIN)
    metrics = _read(written[0])
    assert (metrics["filter"] == CHAIN_NAME).all()
    assert metrics.set_index("metrik").loc["Jumlah case", "nilai"] == "3"
    assert sorted(_read(written[3])["case:concept:name"]) == ["C05", "C06", "C07"]


def test_statistics_decimals_are_consistent(synthetic_df, tmp_path) -> None:
    written = export_statistics_csv(compute_overview(synthetic_df), tmp_path / "s.csv", dataset="X")
    metric_lines = [line for line in _text(written[0]).splitlines() if ",hari" in line]
    assert len(metric_lines) == 5  # mean, median, min, max, std
    for line in metric_lines:
        assert re.search(r",\d+\.\d{4},hari$", line), line
    cycle_times = [row.split(",")[6] for row in _text(written[3]).splitlines()[1:]]
    assert all(re.fullmatch(r"\d+\.\d{4}", value) for value in cycle_times)


def test_statistics_accepts_build_statistics_shape(tmp_path) -> None:
    stats = {
        "summary": {"total_cases": 2, "mean_cycle_time_days": 1.5, "unique_resources": None},
        "activities": pd.DataFrame({"concept:name": ["A"], "event_count": [3]}),
        "resources": pd.DataFrame({"org:resource": ["R1", "R2"], "event_count": [2, 1]}),
        "per_case": pd.DataFrame({"case:concept:name": ["K1", "K2"], "cycle_time_days": [1.0, 2.0]}),
    }
    written = export_statistics_csv(stats, tmp_path / "s.csv", dataset="X")
    assert _text(written[0]).splitlines()[1:] == [
        "X,Tanpa filter (log asli),Jumlah case,2,case",
        "X,Tanpa filter (log asli),Resource unik,,resource",  # log tanpa resource
        "X,Tanpa filter (log asli),Mean cycle time,1.5000,hari",
    ]
    assert _read(written[2])["org:resource"].tolist() == ["R1", "R2"]


def test_statistics_without_resource_column(synthetic_df, tmp_path) -> None:
    stats = compute_overview(synthetic_df.drop(columns=["org:resource"]))
    written = export_statistics_csv(stats, tmp_path / "s.csv", dataset="X")
    assert _read(written[0]).set_index("metrik").loc["Jumlah case", "nilai"] == "14"
    assert list(_read(written[2]).columns) == ["dataset", "filter"]


# ------------------------------------------------------------------- hasil filter
def test_filter_export_writes_summary_cases_evidence_and_events(chained, tmp_path) -> None:
    written = export_filter_result_csv(chained, tmp_path / "f.csv", dataset="Sintetis", filters=CHAIN)
    assert [Path(p).name for p in written] == [
        "f.csv", "f_case.csv", "f_evidence.csv", "f_event.csv",
    ]
    summary, cases, evidence, events = (_read(p) for p in written)
    assert list(summary.columns) == FILTER_SUMMARY_COLUMNS
    row = summary.iloc[0]
    assert row["dataset"] == "Sintetis" and row["filter"] == CHAIN_NAME
    assert (row["case_input"], row["case_lolos"], row["event_lolos"]) == (5, 3, 9)
    assert row["denominator_case"] == 14
    assert row["aturan_denominator"] == "matching_cases / original_case_count"
    assert row["persentase"] == pytest.approx(21.4286)
    assert row["persentase_dari_input"] == pytest.approx(60.0)
    assert row["satuan_durasi"] == "hari"
    assert cases["case:concept:name"].tolist() == chained["case_ids"]
    assert len(evidence) == len(chained["evidence"])
    assert list(evidence.columns[2:7]) == ["case:concept:name", "time:timestamp", "concept:name", "lifecycle:transition", "org:resource"]
    assert len(events) == len(chained["filtered_df"])
    for frame in (cases, evidence, events):
        assert (frame["filter"] == CHAIN_NAME).all()


def test_filter_export_decimals_are_consistent(chained, tmp_path) -> None:
    written = export_filter_result_csv(chained, tmp_path / "f.csv", dataset="X", filters=CHAIN)
    line = _text(written[0]).splitlines()[1]
    assert ",21.4286,60.0000,2.0000,hari," in line


def test_filter_name_falls_back_to_metadata(synthetic_df, tmp_path) -> None:
    result = apply_filter(synthetic_df, {"type": "eventually", "activity": "A", "second_activity": "B"})
    written = export_filter_result_csv(result, tmp_path / "f.csv", dataset="X")
    row = _read(written[0]).iloc[0]
    assert row["filter"] == "eventually 'A' -> 'B'"
    assert row["denominator_case"] == 14
    assert row["aturan_denominator"] == "matching_cases / input_cases"


def test_filter_export_drops_internal_columns_and_keeps_raw_attributes(synthetic_df, tmp_path) -> None:
    synthetic_df["Age"] = 85.0
    synthetic_df["_orig_pos"] = range(len(synthetic_df))
    result = apply_filter(synthetic_df, CONTAINS_REVIEW)
    written = export_filter_result_csv(result, tmp_path / "f.csv", dataset="X")
    header, first = _text(written[3]).splitlines()[:2]
    assert "_orig_pos" not in header
    assert first.endswith(",85.0")  # atribut event tidak dipaksa 4 desimal
    assert "_orig_pos" not in _text(written[2]).splitlines()[0]


def test_empty_filter_result_still_writes_headers(synthetic_df, tmp_path) -> None:
    result = apply_filter(synthetic_df, {"type": "ends_with", "activity": "Submit"})
    assert result["summary"]["matching_cases"] == 0
    written = export_filter_result_csv(result, tmp_path / "f.csv", dataset="X")
    row = _read(written[0]).iloc[0]
    assert row["case_lolos"] == 0 and pd.isna(row["mean_cycle_time_hari"])
    for file_path in written[1:]:
        out = _read(file_path)
        assert out.empty
        assert {"dataset", "filter", COL_CASE_ID} <= set(out.columns)


def test_filter_export_does_not_modify_the_result(chained, tmp_path) -> None:
    before = {k: chained[k].copy() for k in ("per_case", "evidence", "filtered_df")}
    export_filter_result_csv(chained, tmp_path / "f.csv", dataset="X", filters=CHAIN)
    for name, frame in before.items():
        pd.testing.assert_frame_equal(chained[name], frame)


def test_stage2_files_are_utf8_with_bom(chained, tmp_path) -> None:
    dataset = "Sepsis Cases – Event Log"  # en dash: bukan ASCII
    stats = compute_overview(chained["filtered_df"])
    written = export_filter_result_csv(
        chained, tmp_path / "f.csv", dataset=dataset, filters=CHAIN
    ) + export_statistics_csv(stats, tmp_path / "s.csv", dataset=dataset)
    for file_path in written:
        assert Path(file_path).read_bytes().startswith(b"\xef\xbb\xbf")
    assert _read(written[0])["dataset"].tolist() == [dataset]
    assert (_read(written[4])["dataset"] == dataset).all()


def test_stage2_locked_file_gives_readable_message(chained, tmp_path, monkeypatch) -> None:
    def locked(*_args, **_kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(pd.DataFrame, "to_csv", locked)
    with pytest.raises(PermissionError, match="Tutup file"):
        export_filter_result_csv(chained, tmp_path / "f.csv", dataset="X")


def test_filter_events_put_main_columns_first(synthetic_df, tmp_path) -> None:
    # Urutan kolom XES bisa acak (Sepsis: case id di tengah); file tetap rapi.
    shuffled = synthetic_df[["org:resource", "concept:name", "case:concept:name", "lifecycle:transition", "time:timestamp"]]
    shuffled = shuffled.assign(Age=85.0)
    written = export_filter_result_csv(apply_filter(shuffled, CONTAINS_REVIEW), tmp_path / "f.csv", dataset="X")
    assert list(_read(written[3]).columns) == [
        "dataset", "filter", COL_CASE_ID, COL_TIMESTAMP, COL_ACTIVITY, COL_LIFECYCLE, COL_RESOURCE, "Age",
    ]


def test_filter_export_can_skip_event_file(chained, tmp_path) -> None:
    written = export_filter_result_csv(
        chained, tmp_path / "f.csv", dataset="X", filters=CHAIN, include_events=False
    )
    assert [Path(p).name for p in written] == ["f.csv", "f_case.csv", "f_evidence.csv"]
    assert not (tmp_path / "f_event.csv").exists()


# --------------------------------------------------------- ekspor XES (UAS A.1)
AMOUNT = "case:AMOUNT_REQ"


@pytest.fixture
def xes_df() -> pd.DataFrame:
    """Dua case; case 10 punya dua event dengan timestamp sama (urutan file harus tetap)."""
    rows = [
        ("10", "A_SUBMITTED", "2011-10-31 23:30:00+00:00", "complete", "112", "15000", 1.5),
        ("10", "A_PARTLYSUBMITTED", "2011-10-31 23:30:00+00:00", "complete", None, "15000", None),
        ("10", "A_DECLINED", "2011-11-02 08:00:00+00:00", "complete", "10910", "15000", None),
        ("2", "A_SUBMITTED", "2011-03-27 00:30:00+00:00", "complete", "112", "9000", 2.0),
    ]
    df = pd.DataFrame(rows, columns=[*COLUMNS, AMOUNT, "score"])
    df[COL_TIMESTAMP] = pd.to_datetime(df[COL_TIMESTAMP], utc=True)
    return df


def _reload(path: str):
    from src.data_loader import load_xes

    return load_xes(path)


def _traces(df: pd.DataFrame) -> dict[str, list[str]]:
    return {str(case): list(group[COL_ACTIVITY]) for case, group in df.groupby(COL_CASE_ID, sort=False)}


def test_xes_round_trip_keeps_cases_events_and_attributes(xes_df, tmp_path) -> None:
    path = export_xes(xes_df, tmp_path / "BPIC2012_A.xes")
    loaded = _reload(path)
    back = loaded.dataframe
    assert (loaded.total_cases, loaded.total_events) == (2, 4)
    # Pemutus seri timestamp: A_SUBMITTED tetap sebelum A_PARTLYSUBMITTED.
    assert _traces(back) == _traces(xes_df)
    by_case = back.groupby(COL_CASE_ID)[AMOUNT].first()
    assert (str(by_case["10"]), str(by_case["2"])) == ("15000", "9000")
    assert back[COL_TIMESTAMP].tolist() == xes_df[COL_TIMESTAMP].tolist()
    assert back[COL_RESOURCE].isna().sum() == 1  # nilai kosong tidak berubah jadi teks "None"
    assert back["score"].tolist()[0] == pytest.approx(1.5)


def test_xes_gz_is_compressed_and_loadable(xes_df, tmp_path) -> None:
    path = export_xes(xes_df, tmp_path / "sub.xes.gz")
    assert Path(path).read_bytes()[:2] == b"\x1f\x8b"
    assert _reload(path).total_events == 4


def test_xes_drops_internal_columns(xes_df, tmp_path) -> None:
    path = export_xes(xes_df.assign(_orig_pos=range(4), _ts_parsed=xes_df[COL_TIMESTAMP]), tmp_path / "a.xes")
    text = Path(path).read_text(encoding="utf-8")
    assert "_orig_pos" not in text and "_ts_parsed" not in text


def test_xes_writes_timestamps_in_original_timezone(xes_df, tmp_path) -> None:
    # Belanda: +01:00 di musim dingin, +02:00 setelah 27 Maret 2011 01:00 UTC.
    with_offset = xes_df.assign(**{UTC_OFFSET_COLUMN: [60, 60, 60, 120]})
    path = export_xes(with_offset, tmp_path / "a.xes")
    text = Path(path).read_text(encoding="utf-8")
    stamps = re.findall(r'<date key="time:timestamp" value="([^"]+)"', text)
    assert "2011-11-01T00:30:00+01:00" in stamps  # 31 Okt 23:30 UTC = 1 Nov waktu asli
    assert "2011-03-27T02:30:00+02:00" in stamps
    assert UTC_OFFSET_COLUMN not in text  # offset tidak menjadi atribut event
    assert _reload(path).dataframe[COL_TIMESTAMP].tolist() == xes_df[COL_TIMESTAMP].tolist()


def test_xes_of_filtered_log_matches_filter_result(synthetic_df, tmp_path) -> None:
    result = apply_filter(synthetic_df, CONTAINS_REVIEW)
    loaded = _reload(export_xes(result["filtered_df"], tmp_path / "f.xes"))
    assert loaded.total_cases == result["summary"]["matching_cases"]
    assert loaded.total_events == result["summary"]["filtered_events"]


@pytest.mark.parametrize("name", ["hasil.csv", "hasil.xml", "hasil"])
def test_xes_rejects_other_extensions(xes_df, tmp_path, name) -> None:
    with pytest.raises(ValueError, match=r"\.xes"):
        export_xes(xes_df, tmp_path / name)
    assert not (tmp_path / name).exists()


def test_xes_rejects_empty_log(xes_df, tmp_path) -> None:
    with pytest.raises(ValueError, match="kosong"):
        export_xes(xes_df.iloc[0:0], tmp_path / "a.xes")
