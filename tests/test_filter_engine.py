"""Unit and regression tests for the Stage 2 and UAS filter engine."""

from __future__ import annotations

import pandas as pd
import pytest

from src.constants import (
    COL_ACTIVITY,
    COL_CASE_ID,
    COL_LIFECYCLE,
    COL_RESOURCE,
    COL_TIMESTAMP,
)
from src.contracts import COL_UTC_OFFSET_MINUTES, RankedVariant, VariantRanking
from src.filter_engine import apply_filter
from tests.fixtures import build_empty_event_log, build_synthetic_event_log


# 1. Contains menemukan aktivitas di posisi mana pun
def test_contains_finds_activity_at_any_position(synthetic_df: pd.DataFrame) -> None:
    res = apply_filter(synthetic_df, {"type": "contains", "activity": "Review"})
    # C01 (middle), C02 (end), C05, C06, C07
    assert res["case_ids"] == ["C01", "C02", "C05", "C06", "C07"]
    assert res["summary"]["matching_cases"] == 5


# 2. Contains tidak menghitung case yang sama dua kali
def test_contains_counts_repeated_case_once(synthetic_df: pd.DataFrame) -> None:
    res = apply_filter(synthetic_df, {"type": "contains", "activity": "Audit"})
    # C03 has 4 Audit events, C04 has 3 Audit events -> only 2 unique cases
    assert res["case_ids"] == ["C03", "C04"]
    assert res["summary"]["matching_cases"] == 2


# 3. Ends With hanya menerima aktivitas terakhir
def test_ends_with_matches_only_final_activity(synthetic_df: pd.DataFrame) -> None:
    res = apply_filter(synthetic_df, {"type": "ends_with", "activity": "Review"})
    # Only C02 ends with Review (C01/C05/C06/C07 have Review, but only C02/C05/C06/C07? Wait: C05/C06/C07 also end with Review!)
    # Let's test Archive: only C01 ends with Archive
    res_archive = apply_filter(synthetic_df, {"type": "ends_with", "activity": "Archive"})
    assert res_archive["case_ids"] == ["C01"]
    assert res["case_ids"] == ["C02", "C05", "C06", "C07"]


# 4. Ends With menolak aktivitas target yang hanya berada di tengah
def test_ends_with_rejects_middle_activity(synthetic_df: pd.DataFrame) -> None:
    res = apply_filter(synthetic_df, {"type": "ends_with", "activity": "Submit"})
    # Submit appears at start/middle in C01, C02, C05, C06, never at end
    assert res["case_ids"] == []
    assert res["summary"]["matching_cases"] == 0


# 5. Repeated menghormati min_count
def test_repeated_respects_min_count(synthetic_df: pd.DataFrame) -> None:
    res2 = apply_filter(
        synthetic_df,
        {"type": "repeated", "activity": "Audit", "min_count": 2, "lifecycle": None},
    )
    assert res2["case_ids"] == ["C03", "C04"]

    res4 = apply_filter(
        synthetic_df,
        {"type": "repeated", "activity": "Audit", "min_count": 4, "lifecycle": None},
    )
    assert res4["case_ids"] == ["C03"]


# 6. Repeated membedakan start dan complete
def test_repeated_distinguishes_start_and_complete(synthetic_df: pd.DataFrame) -> None:
    res_complete = apply_filter(
        synthetic_df,
        {"type": "repeated", "activity": "Audit", "min_count": 2, "lifecycle": "complete"},
    )
    # C03 has 2 complete, C04 has 1 complete
    assert res_complete["case_ids"] == ["C03"]

    res_start = apply_filter(
        synthetic_df,
        {"type": "repeated", "activity": "Audit", "min_count": 2, "lifecycle": "start"},
    )
    # Both C03 and C04 have 2 start
    assert res_start["case_ids"] == ["C03", "C04"]


# 7. Repeated mendukung lifecycle None
def test_repeated_supports_lifecycle_none(synthetic_df: pd.DataFrame) -> None:
    res = apply_filter(
        synthetic_df,
        {"type": "repeated", "activity": "Audit", "min_count": 3, "lifecycle": None},
    )
    assert res["case_ids"] == ["C03", "C04"]


# 8. Same Resource menerima pengulangan resource yang sama
def test_same_resource_accepts_same_valid_resource(synthetic_df: pd.DataFrame) -> None:
    res = apply_filter(
        synthetic_df,
        {
            "type": "same_resource",
            "activity": "Review",
            "min_count": 2,
            "lifecycle": "complete",
        },
    )
    assert "C05" in res["case_ids"]


# 9. Same Resource menolak pengulangan lintas resource
def test_same_resource_rejects_cross_resource_repeats(synthetic_df: pd.DataFrame) -> None:
    res = apply_filter(
        synthetic_df,
        {
            "type": "same_resource",
            "activity": "Review",
            "min_count": 2,
            "lifecycle": "complete",
        },
    )
    assert "C06" not in res["case_ids"]


# 10. Same Resource mengabaikan resource kosong
def test_same_resource_ignores_missing_or_placeholder_resources(
    synthetic_df: pd.DataFrame,
) -> None:
    res = apply_filter(
        synthetic_df,
        {
            "type": "same_resource",
            "activity": "Review",
            "min_count": 2,
            "lifecycle": "complete",
        },
    )
    assert res["case_ids"] == ["C05"]
    assert "C07" not in res["case_ids"]


# 11. Eventually Follows menerima urutan yang benar
def test_eventually_follows_accepts_valid_order(synthetic_df: pd.DataFrame) -> None:
    res = apply_filter(
        synthetic_df,
        {"type": "eventually", "activity": "A", "second_activity": "B"},
    )
    # C08 (A..B) and C11 (same timestamp, A before B)
    assert res["case_ids"] == ["C08", "C11"]


# 12. Eventually Follows menolak urutan terbalik
def test_eventually_follows_rejects_reverse_order(synthetic_df: pd.DataFrame) -> None:
    res = apply_filter(
        synthetic_df,
        {"type": "eventually", "activity": "A", "second_activity": "B"},
    )
    assert "C09" not in res["case_ids"]
    assert "C10" not in res["case_ids"]


# 13. Eventually Follows mendukung aktivitas tidak bersebelahan
def test_eventually_follows_supports_non_adjacent_events(
    synthetic_df: pd.DataFrame,
) -> None:
    res = apply_filter(
        synthetic_df,
        {"type": "eventually", "activity": "A", "second_activity": "B"},
    )
    assert "C08" in res["case_ids"]


# 14. Eventually Follows tidak menggunakan satu event sebagai dua event
def test_eventually_follows_same_activity_requires_two_distinct_events(
    synthetic_df: pd.DataFrame,
) -> None:
    res = apply_filter(
        synthetic_df,
        {"type": "eventually", "activity": "A", "second_activity": "A"},
    )
    assert res["case_ids"] == ["C13"]
    assert "C12" not in res["case_ids"]


# 15. Timestamp identik diproses secara deterministik
def test_identical_timestamps_use_original_order_tie_breaker(
    synthetic_df: pd.DataFrame,
) -> None:
    # C10 has B then A at identical timestamp -> ends_with A (not B)
    res_end_a = apply_filter(synthetic_df, {"type": "ends_with", "activity": "A"})
    assert "C10" in res_end_a["case_ids"]
    res_end_b = apply_filter(synthetic_df, {"type": "ends_with", "activity": "B"})
    assert "C10" not in res_end_b["case_ids"]
    assert "C11" in res_end_b["case_ids"]


# 16. Seluruh event dari matching cases dipertahankan
def test_filtered_df_preserves_full_traces_of_matching_cases(
    synthetic_df: pd.DataFrame,
) -> None:
    res = apply_filter(synthetic_df, {"type": "ends_with", "activity": "Archive"})
    assert res["case_ids"] == ["C01"]
    # C01 has 3 events (Submit, Review, Archive), evidence only has Archive
    assert len(res["evidence"]) == 1
    assert len(res["filtered_df"]) == 3
    assert list(res["filtered_df"][COL_ACTIVITY]) == ["Submit", "Review", "Archive"]


# 17. Cycle time menggunakan trace utuh
def test_cycle_time_uses_full_trace_not_only_evidence(
    synthetic_df: pd.DataFrame,
) -> None:
    res = apply_filter(synthetic_df, {"type": "ends_with", "activity": "Archive"})
    # C01: 2025-01-01T08:00:00Z -> 2025-01-02T08:00:00Z = 1.0 day
    assert res["per_case"]["cycle_time_days"].iloc[0] == pytest.approx(1.0)
    assert res["summary"]["mean_cycle_time_days"] == pytest.approx(1.0)


# 18. Input DataFrame tidak berubah
def test_input_dataframe_is_not_mutated(synthetic_df: pd.DataFrame) -> None:
    snapshot = synthetic_df.copy(deep=True)
    _ = apply_filter(synthetic_df, {"type": "eventually", "activity": "A", "second_activity": "B"})
    pd.testing.assert_frame_equal(synthetic_df, snapshot)


# 19. Filter tanpa hasil
def test_no_matching_cases_returns_clean_empty_contract(
    synthetic_df: pd.DataFrame,
) -> None:
    res = apply_filter(synthetic_df, {"type": "contains", "activity": "NonExistent"})
    assert res["case_ids"] == []
    assert res["filtered_df"].empty
    assert list(res["filtered_df"].columns) == list(synthetic_df.columns)
    assert res["evidence"].empty
    assert res["per_case"].empty
    assert res["summary"]["matching_cases"] == 0
    assert res["summary"]["input_cases"] == 14
    assert res["summary"]["mean_cycle_time_days"] is None
    assert res["summary"]["percentage"] == 0.0


# 20. Empty DataFrame
def test_empty_dataframe_returns_valid_empty_contract(empty_df: pd.DataFrame) -> None:
    res = apply_filter(empty_df, {"type": "contains", "activity": "Review"})
    assert res["case_ids"] == []
    assert res["filtered_df"].empty
    assert res["summary"]["input_cases"] == 0
    assert res["summary"]["matching_cases"] == 0
    assert res["summary"]["mean_cycle_time_days"] is None
    assert res["summary"]["percentage"] == 0.0


# 21. Missing required columns
@pytest.mark.parametrize("missing_col", [COL_CASE_ID, COL_ACTIVITY, COL_TIMESTAMP])
def test_missing_required_column_raises_value_error(
    synthetic_df: pd.DataFrame, missing_col: str
) -> None:
    broken = synthetic_df.drop(columns=[missing_col])
    with pytest.raises(ValueError, match=missing_col):
        apply_filter(broken, {"type": "contains", "activity": "Review"})


# 22. Missing optional lifecycle/resource ketika dibutuhkan (dan tetap jalan bila tidak dibutuhkan)
def test_missing_optional_columns_behavior(synthetic_df: pd.DataFrame) -> None:
    no_opt = synthetic_df.drop(columns=[COL_LIFECYCLE, COL_RESOURCE])

    # Optional columns not required for contains / repeated(lifecycle=None)
    res_contains = apply_filter(no_opt, {"type": "contains", "activity": "Review"})
    assert res_contains["summary"]["matching_cases"] == 5

    res_rep_none = apply_filter(
        no_opt,
        {"type": "repeated", "activity": "Audit", "min_count": 3, "lifecycle": None},
    )
    assert res_rep_none["case_ids"] == ["C03", "C04"]

    # Required when lifecycle is specified
    with pytest.raises(ValueError, match=COL_LIFECYCLE):
        apply_filter(
            no_opt,
            {"type": "repeated", "activity": "Audit", "min_count": 2, "lifecycle": "complete"},
        )

    # Required when filter type is same_resource
    with pytest.raises(ValueError, match=COL_RESOURCE):
        apply_filter(
            no_opt,
            {"type": "same_resource", "activity": "Review", "min_count": 2, "lifecycle": None},
        )


# 23. Parameter filter tidak valid
@pytest.mark.parametrize(
    "bad_spec",
    [
        {"type": "unknown", "activity": "Review"},
        {"type": "contains", "activity": ""},
        {"type": "contains", "activity": None},
        {"type": "repeated", "activity": "Audit", "min_count": 0},
        {"type": "repeated", "activity": "Audit", "min_count": True},
        {"type": "eventually", "activity": "A", "second_activity": ""},
    ],
)
def test_invalid_filter_parameters_raise_value_error(
    synthetic_df: pd.DataFrame, bad_spec: dict
) -> None:
    with pytest.raises(ValueError):
        apply_filter(synthetic_df, bad_spec)


# 24. Nama aktivitas generik di luar BPIC
def test_generic_non_bpic_activity_names_work_dynamically() -> None:
    custom_df = pd.DataFrame(
        [
            {
                COL_CASE_ID: "ORDER-1",
                COL_ACTIVITY: "Pack Item",
                COL_TIMESTAMP: "2025-03-01T10:00:00Z",
            },
            {
                COL_CASE_ID: "ORDER-1",
                COL_ACTIVITY: "Ship Parcel",
                COL_TIMESTAMP: "2025-03-02T10:00:00Z",
            },
        ]
    )
    res = apply_filter(
        custom_df,
        {"type": "eventually", "activity": "Pack Item", "second_activity": "Ship Parcel"},
    )
    assert res["case_ids"] == ["ORDER-1"]


# 25. Filter berurutan sebagai AND
def test_chained_filters_compose_as_and(synthetic_df: pd.DataFrame) -> None:
    step1 = apply_filter(synthetic_df, {"type": "contains", "activity": "Submit"})
    assert step1["case_ids"] == ["C01", "C02", "C05", "C06"]

    step2 = apply_filter(
        step1["filtered_df"],
        {"type": "ends_with", "activity": "Review"},
        original_case_count=step1["summary"]["input_cases"],
    )
    assert step2["case_ids"] == ["C02", "C05", "C06"]
    assert "C01" not in step2["case_ids"]


# 26. Persentase menggunakan denominator yang benar
def test_percentage_uses_explicit_denominator(synthetic_df: pd.DataFrame) -> None:
    step1 = apply_filter(synthetic_df, {"type": "contains", "activity": "Submit"})
    original_total = step1["summary"]["input_cases"]  # 14

    step2_with_orig = apply_filter(
        step1["filtered_df"],
        {"type": "ends_with", "activity": "Review"},
        original_case_count=original_total,
    )
    # 3 / 4 = 75.0% of input, 3 / 14 = 21.4286% of original
    assert step2_with_orig["summary"]["denominator_cases"] == 14
    assert step2_with_orig["summary"]["percentage_of_input"] == pytest.approx(75.0)
    assert step2_with_orig["summary"]["percentage_of_original"] == pytest.approx(21.4286)
    assert step2_with_orig["summary"]["percentage"] == pytest.approx(21.4286)

    step2_without_orig = apply_filter(
        step1["filtered_df"],
        {"type": "ends_with", "activity": "Review"},
    )
    assert step2_without_orig["summary"]["denominator_cases"] == 4
    assert step2_without_orig["summary"]["percentage_of_original"] is None
    assert step2_without_orig["summary"]["percentage"] == pytest.approx(75.0)


def test_empty_schema_without_optional_columns() -> None:
    df_min = build_empty_event_log(include_optional=False)
    res = apply_filter(df_min, {"type": "contains", "activity": "Any"})
    assert res["summary"]["matching_cases"] == 0


# Index DataFrame tidak harus unik/urut (mis. hasil pd.concat); hasil harus sama.
@pytest.mark.parametrize(
    "spec",
    [
        {"type": "contains", "activity": "Review"},
        {"type": "ends_with", "activity": "A"},
        {"type": "repeated", "activity": "Audit", "min_count": 2, "lifecycle": "start"},
        {"type": "same_resource", "activity": "Review", "min_count": 2, "lifecycle": "complete"},
        {"type": "eventually", "activity": "A", "second_activity": "B"},
    ],
)
@pytest.mark.parametrize("index_kind", ["duplicate", "text_reversed"])
def test_non_unique_or_non_range_index_gives_same_result(
    synthetic_df: pd.DataFrame, spec: dict, index_kind: str
) -> None:
    expected = apply_filter(synthetic_df, spec)
    df = synthetic_df.copy()
    if index_kind == "duplicate":
        df.index = list(range(20)) + list(range(len(df) - 20))
    else:
        df.index = [f"e{i}" for i in reversed(range(len(df)))]

    res = apply_filter(df, spec)
    assert res["case_ids"] == expected["case_ids"]
    for key in ("evidence", "filtered_df"):
        pd.testing.assert_frame_equal(
            res[key].reset_index(drop=True), expected[key].reset_index(drop=True)
        )
    # Baris yang dikembalikan tetap membawa index asli df.
    kept = df[COL_CASE_ID].isin(expected["case_ids"]).to_numpy()
    assert list(res["filtered_df"].index) == list(df.index[kept])


@pytest.fixture
def uas_log() -> pd.DataFrame:
    return pd.DataFrame(
        [
            ("C1", "external", "2011-11-01T09:00:00Z", "start", 10000, "North"),
            ("C1", "A_SUBMITTED", "2011-11-02T09:00:00Z", "COMPLETE", "10000.00", "North"),
            ("C1", "A_PREACCEPTED", "2011-11-02T09:00:00Z", "Complete", None, None),
            ("C1", "A_DECLINED", "2011-11-03T09:00:00Z", "complete", 10000, "North"),
            ("C1", "external", "2011-11-04T09:00:00Z", None, 10000, "North"),
            ("C2", "A_SUBMITTED", "2011-11-01T09:00:00Z", "complete", "20000", "South"),
            ("C2", "A_APPROVED", "2011-11-01T09:00:00Z", "complete", 20000, "South"),
            ("C2", "O_ACCEPTED", "2011-11-03T09:00:00Z", "complete", 20000, "South"),
            ("C3", "external", "2011-11-01T09:00:00Z", None, None, None),
            ("C4", "A_APPROVED", "2011-11-01T09:00:00Z", "", 20001, "South"),
            ("C5", "A_APPROVED_EXTRA", "2011-11-01T09:00:00Z", "start", "bad", "East"),
        ],
        columns=[COL_CASE_ID, COL_ACTIVITY, COL_TIMESTAMP, COL_LIFECYCLE, "case:amount", "case:region"],
        index=[7, 50, 2, 30, 7, 45, 0, 12, 1, 11, 2],
    )


def test_starts_with_uses_utc_order_and_position_for_ties(uas_log: pd.DataFrame) -> None:
    df = uas_log.iloc[[9, 0, 1, 2, 3, 4, 7, 5, 6, 8, 10]]
    spec = {"type": "starts_with", "activity": "A_SUBMITTED"}
    result = apply_filter(df, spec)
    assert result["case_ids"] == ["C2"]
    assert result["filtered_df"].index.tolist() == [12, 45, 0]
    assert result["evidence"]["evidence_role"].tolist() == ["first_event:A_SUBMITTED"]
    assert result["summary"]["removed_events"] == 0
    assert apply_filter(df, {**spec, "negate": True})["case_ids"] == ["C1", "C3", "C4", "C5"]
    assert apply_filter(df, {**spec, "activity": "A_PREACCEPTED"})["filtered_df"].empty


def test_event_activity_prefix_updates_trace_and_preserves_input(uas_log: pd.DataFrame) -> None:
    snapshot = uas_log.copy(deep=True)
    result = apply_filter(uas_log, {"type": "event_activity", "prefix": "A_"})
    assert set(result) == {"metadata", "summary", "case_ids", "evidence", "per_case", "filtered_df"}
    assert result["case_ids"] == ["C1", "C2", "C4", "C5"]
    pd.testing.assert_frame_equal(result["filtered_df"], uas_log.iloc[[1, 2, 3, 5, 6, 9, 10]])
    pd.testing.assert_frame_equal(snapshot, uas_log)
    assert result["summary"]["removed_events"] == 4
    assert result["summary"]["percentage_of_input"] == 80.0
    trace = result["per_case"].set_index(COL_CASE_ID)
    assert trace.loc["C1", ["first_activity", "last_activity", "event_count", "cycle_time_days"]].tolist() == [
        "A_SUBMITTED", "A_DECLINED", 3, 1.0,
    ]
    assert trace.loc["C2", "last_activity"] == "A_APPROVED"
    assert trace.loc["C2", "cycle_time_days"] == 0.0
    assert result["evidence"].empty
    assert list(result["evidence"].columns) == [*uas_log.columns, "evidence_role"]
    pd.testing.assert_series_equal(result["evidence"].dtypes.iloc[:-1], uas_log.dtypes)


def test_event_activity_exact_and_empty_result(uas_log: pd.DataFrame) -> None:
    spec = {"type": "event_activity", "activities": ["A_APPROVED", "A_DECLINED"]}
    result = apply_filter(uas_log, spec)
    pd.testing.assert_frame_equal(result["filtered_df"], uas_log.iloc[[3, 6, 9]])
    literal = apply_filter(uas_log, {**spec, "activities": [" A_APPROVED", "a_approved"]})
    assert literal["case_ids"] == []
    assert literal["summary"]["removed_events"] == len(uas_log)
    assert literal["summary"]["mean_cycle_time_days"] is None
    pd.testing.assert_frame_equal(literal["filtered_df"], uas_log.iloc[:0])
    assert list(literal["per_case"].columns) == list(result["per_case"].columns)
    assert apply_filter(literal["filtered_df"], spec)["summary"]["removed_events"] == 0
    renamed = uas_log.copy()
    renamed.iloc[6, renamed.columns.get_loc(COL_ACTIVITY)] = " A_APPROVED"
    literal = apply_filter(renamed, {**spec, "activities": [" A_APPROVED"]})
    assert literal["per_case"]["first_activity"].tolist() == [" A_APPROVED"]


def test_event_lifecycle_keeps_original_values_and_rejects_missing_column(uas_log: pd.DataFrame) -> None:
    spec = {"type": "event_lifecycle", "values": ["cOmPlEtE"]}
    result = apply_filter(uas_log, spec)
    assert result["case_ids"] == ["C1", "C2"]
    assert result["summary"]["removed_events"] == 5
    pd.testing.assert_frame_equal(result["filtered_df"], uas_log.iloc[[1, 2, 3, 5, 6, 7]])
    with pytest.raises(ValueError, match=COL_LIFECYCLE):
        apply_filter(uas_log.drop(columns=COL_LIFECYCLE), spec)


@pytest.mark.parametrize(
    "spec",
    [{"type": "event_activity", "prefix": "A_"}, {"type": "event_lifecycle", "values": ["complete"]}],
)
def test_event_filter_rejects_rows_without_case_ids(uas_log: pd.DataFrame, spec: dict) -> None:
    uas_log.iloc[1, uas_log.columns.get_loc(COL_CASE_ID)] = None
    with pytest.raises(ValueError, match="missing Case IDs"):
        apply_filter(uas_log, spec)


@pytest.mark.parametrize(
    "spec",
    [
        {"type": "event_activity", "prefix": "A_", "activities": ["A_APPROVED"]},
        {"type": "event_activity"},
        {"type": "event_activity", "prefix": " "},
        {"type": "event_activity", "prefix": 123},
        {"type": "event_activity", "activities": "A_APPROVED"},
        {"type": "event_activity", "activities": []},
        {"type": "event_activity", "activities": [None]},
        {"type": "event_activity", "prefix": "A_", "negate": True},
        {"type": "event_activity", "prefix": "A_", "negate": False},
        {"type": "event_lifecycle", "values": ["complete"], "negate": True},
        {"type": "event_lifecycle", "values": [""]},
        {"type": "contains", "activity": "A_APPROVED", "negate": 1},
        {"type": "starts_with", "activity": "A_APPROVED", "negate": "true"},
    ],
)
def test_invalid_uas_specs(uas_log: pd.DataFrame, spec: dict) -> None:
    with pytest.raises(ValueError):
        apply_filter(uas_log, spec)


AMOUNT_RANGE = {"type": "case_attribute", "attribute": "case:amount", "min": 10000, "max": 20000}


def test_case_attribute_range_values_and_negation(uas_log: pd.DataFrame) -> None:
    result = apply_filter(uas_log, AMOUNT_RANGE)
    assert result["case_ids"] == ["C1", "C2"]
    assert result["summary"]["removed_events"] == 0
    pd.testing.assert_frame_equal(result["filtered_df"], uas_log.iloc[:8])
    assert apply_filter(uas_log, {**AMOUNT_RANGE, "negate": True})["case_ids"] == ["C3", "C4", "C5"]
    values = {"type": "case_attribute", "attribute": "case:region", "values": ["North", "East"]}
    assert apply_filter(uas_log, values)["case_ids"] == ["C1", "C5"]
    assert apply_filter(uas_log, {**values, "negate": True})["case_ids"] == ["C2", "C3", "C4"]


@pytest.mark.parametrize(
    "changes",
    [
        {"min": 20001}, {"min": float("inf")}, {"min": True}, {"max": None},
        {"values": [10000]}, {"attribute": "case:missing"},
    ],
)
def test_case_attribute_rejects_invalid_bounds_or_attribute(uas_log: pd.DataFrame, changes: dict) -> None:
    with pytest.raises(ValueError):
        apply_filter(uas_log, {**AMOUNT_RANGE, **changes})


@pytest.mark.parametrize("value", [10001, "not numeric"])
def test_case_attribute_rejects_conflicting_values(uas_log: pd.DataFrame, value: object) -> None:
    uas_log.iloc[1, uas_log.columns.get_loc("case:amount")] = value
    with pytest.raises(ValueError, match="Conflicting values.*C1"):
        apply_filter(uas_log, {**AMOUNT_RANGE, "negate": True})


@pytest.fixture
def local_dates_log() -> pd.DataFrame:
    return pd.DataFrame(
        [
            ("within", "2011-11-01T04:00:00Z", -240),    # Nov 1 00:00
            ("within", "2011-12-01T03:59:59Z", -240),    # Nov 30 23:59:59
            ("ends_after", "2011-10-31T23:00:00Z", 60),  # Nov 1 00:00
            ("ends_after", "2011-11-30T23:00:00Z", 60),  # Dec 1 00:00
            ("ends_in", "2011-10-31T03:00:00Z", 60),     # Oct 31 04:00
            ("ends_in", "2011-12-01T00:00:00Z", -60),     # Nov 30 23:00
            ("spans", "2011-10-31T01:00:00Z", 0),        # Oct 31
            ("spans", "2011-12-01T01:00:00Z", 0),        # Dec 1
            ("changes", "2011-10-31T23:45:00Z", 60),     # Nov 1 00:45
            ("changes", "2011-11-01T00:00:00Z", -60),    # Oct 31 23:00
            ("changes", "2011-11-02T00:00:00Z", 0),      # Nov 2
            ("outside", "2011-10-31T23:00:00Z", 0),      # Oct 31
        ],
        columns=[COL_CASE_ID, COL_TIMESTAMP, COL_UTC_OFFSET_MINUTES],
        index=[8, 2, 1, 7, 1, 3, 2, 6, 90, 4, 0, 2],
    ).assign(**{COL_ACTIVITY: "Review"})


NOVEMBER_RANGE = {"type": "time_range", "mode": "starts_in", "start": "2011-11-01", "end": "2011-11-30"}


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("starts_in", ["changes", "ends_after", "within"]),
        ("ends_in", ["changes", "ends_in", "within"]),
        ("contained", ["within"]),
        ("intersecting", ["changes", "ends_after", "ends_in", "spans", "within"]),
    ],
)
def test_time_range_modes(local_dates_log: pd.DataFrame, mode: str, expected: list[str]) -> None:
    result = apply_filter(local_dates_log, {**NOVEMBER_RANGE, "mode": mode})
    assert result["case_ids"] == expected
    assert result["summary"]["removed_events"] == 0
    pd.testing.assert_frame_equal(
        result["filtered_df"], local_dates_log[local_dates_log[COL_CASE_ID].isin(expected)]
    )


def test_time_range_negation_with_offset_change(local_dates_log: pd.DataFrame) -> None:
    started = apply_filter(local_dates_log, NOVEMBER_RANGE)
    result = apply_filter(started["filtered_df"], {**NOVEMBER_RANGE, "mode": "contained", "negate": True})
    # 'changes' has an earlier local date despite its UTC timestamp being later.
    assert result["case_ids"] == ["changes", "ends_after"]
    assert result["summary"]["percentage_of_input"] == pytest.approx(66.6667)


@pytest.mark.parametrize("changes", [{"start": "2011-12-01"}, {"end": "2011-11-31"}, {"start": "20111101"}, {"mode": "overlaps"}])
def test_time_range_rejects_invalid_dates_or_mode(local_dates_log: pd.DataFrame, changes: dict) -> None:
    with pytest.raises(ValueError):
        apply_filter(local_dates_log, {**NOVEMBER_RANGE, **changes})


@pytest.mark.parametrize("offset", [None, "bad", True, 60.5, 1440])
def test_time_range_rejects_invalid_event_offset(local_dates_log: pd.DataFrame, offset: object) -> None:
    local_dates_log[COL_UTC_OFFSET_MINUTES] = local_dates_log[COL_UTC_OFFSET_MINUTES].astype(object)
    local_dates_log.iloc[0, local_dates_log.columns.get_loc(COL_UTC_OFFSET_MINUTES)] = offset
    with pytest.raises(ValueError, match=COL_UTC_OFFSET_MINUTES):
        apply_filter(local_dates_log, NOVEMBER_RANGE)


def test_time_range_requires_explicit_original_offset(local_dates_log: pd.DataFrame) -> None:
    with pytest.raises(ValueError, match=COL_UTC_OFFSET_MINUTES):
        apply_filter(local_dates_log.drop(columns=COL_UTC_OFFSET_MINUTES), NOVEMBER_RANGE)
    empty = local_dates_log.iloc[:0]
    for mode in ("starts_in", "ends_in", "contained", "intersecting"):
        assert apply_filter(empty, {**NOVEMBER_RANGE, "mode": mode})["case_ids"] == []


def test_time_range_accepts_categorical_offset_at_nanosecond_boundary() -> None:
    df = pd.DataFrame({
        COL_CASE_ID: ["late"],
        COL_ACTIVITY: ["Review"],
        COL_TIMESTAMP: pd.array([pd.Timestamp.max.tz_localize("UTC")], dtype="datetime64[ns, UTC]"),
        COL_UTC_OFFSET_MINUTES: pd.Categorical([60]),
    })
    result = apply_filter(df, {**NOVEMBER_RANGE, "start": "2262-04-12", "end": "2262-04-12"})
    assert result["case_ids"] == ["late"]
    pd.testing.assert_frame_equal(result["filtered_df"], df)


@pytest.fixture
def variant_log(monkeypatch: pytest.MonkeyPatch) -> pd.DataFrame:
    from src import overview

    df = pd.DataFrame(
        [
            ("D1", "B"), ("D1", "A"),
            ("D2", "B"), ("D2", "A"),
            ("D3", "A"), ("D3", "B"),
            ("D4", "A"), ("D4", "A"), ("D4", "A_DECLINED"),
        ],
        columns=[COL_CASE_ID, COL_ACTIVITY],
        index=[3, 4, 1, 9, 1, 0, 5, 2, 8],
    ).assign(**{COL_TIMESTAMP: "2011-11-01T00:00:00Z"})

    def compute_variants(active: pd.DataFrame) -> VariantRanking:
        # Hand-ranked fixture. The active log changes the winner after filtering B away.
        if (active[COL_ACTIVITY] == "B").any():
            pd.testing.assert_frame_equal(active, df)
            variants: list[RankedVariant] = [
                {"variant": ("B", "A"), "case_ids": ["D1", "D2"]},
                {"variant": ("A", "A", "A_DECLINED"), "case_ids": ["D4"]},
                {"variant": ("A", "B"), "case_ids": ["D3"]},
            ]
        else:
            pd.testing.assert_frame_equal(active, df.iloc[[1, 3, 4, 6, 7]])
            variants = [
                {"variant": ("A",), "case_ids": ["D1", "D2", "D3"]},
                {"variant": ("A", "A"), "case_ids": ["D4"]},
            ]
        return {"variants": variants, "tie_breaker": "case count DESC, activity tuple ASC"}

    monkeypatch.setattr(overview, "compute_variants", compute_variants, raising=False)
    return df


def test_variant_top_respects_shared_rank_and_tie_breaker(variant_log: pd.DataFrame) -> None:
    spec = {"type": "variant_top", "k": 2}
    assert apply_filter(variant_log, {**spec, "k": 1})["case_ids"] == ["D1", "D2"]
    result = apply_filter(variant_log, spec)
    assert result["case_ids"] == ["D1", "D2", "D4"]
    assert result["metadata"]["variant_tie_breaker"] == "case count DESC, activity tuple ASC"
    pd.testing.assert_frame_equal(result["filtered_df"], variant_log.iloc[[0, 1, 2, 3, 6, 7, 8]])
    assert apply_filter(variant_log, {**spec, "k": 5})["case_ids"] == ["D1", "D2", "D3", "D4"]
    assert apply_filter(variant_log, {**spec, "negate": True})["case_ids"] == ["D3"]
    active = apply_filter(variant_log, {"type": "event_activity", "activities": ["A"]})["filtered_df"]
    assert apply_filter(active, {**spec, "k": 1})["case_ids"] == ["D1", "D2", "D3"]
    declined = apply_filter(result["filtered_df"], {"type": "contains", "activity": "A_DECLINED"})
    assert declined["case_ids"] == ["D4"]
    assert declined["summary"]["percentage_of_input"] == pytest.approx(33.3333)


@pytest.mark.parametrize("k", [0, -1, True, 1.5, "5", None])
def test_variant_top_validates_k(variant_log: pd.DataFrame, k: object) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        apply_filter(variant_log, {"type": "variant_top", "k": k})


def test_variant_top_reports_missing_dependency(uas_log: pd.DataFrame, monkeypatch: pytest.MonkeyPatch) -> None:
    from src import overview

    monkeypatch.delattr(overview, "compute_variants", raising=False)
    with pytest.raises(ValueError, match=r"src\.overview\.compute_variants"):
        apply_filter(uas_log, {"type": "variant_top", "k": 5})


@pytest.mark.parametrize(
    "spec",
    [
        {"type": "contains", "activity": "Review"},
        {"type": "ends_with", "activity": "Review"},
        {"type": "repeated", "activity": "Audit"},
        {"type": "same_resource", "activity": "Review", "lifecycle": "complete"},
        {"type": "eventually", "activity": "A", "second_activity": "B"},
    ],
)
def test_negate_inverts_legacy_case_filters(synthetic_df: pd.DataFrame, spec: dict) -> None:
    included = apply_filter(synthetic_df, spec)
    excluded = apply_filter(synthetic_df, {**spec, "negate": True})
    expected = sorted(set(synthetic_df[COL_CASE_ID]) - set(included["case_ids"]))
    assert excluded["case_ids"] == expected
    assert excluded["summary"]["removed_events"] == 0
    assert excluded["evidence"].empty
    pd.testing.assert_frame_equal(
        excluded["filtered_df"], synthetic_df[synthetic_df[COL_CASE_ID].isin(expected)]
    )
    absent = apply_filter(synthetic_df, {**spec, "activity": "unknown", "negate": True})
    pd.testing.assert_frame_equal(absent["filtered_df"], synthetic_df)


def test_legacy_empty_per_case_retains_stage2_column_dtypes(synthetic_df: pd.DataFrame) -> None:
    stats = apply_filter(synthetic_df, {"type": "contains", "activity": "unknown"})["per_case"]
    old_columns = [COL_CASE_ID, "event_count", "first_event", "last_event", "cycle_time_days"]
    pd.testing.assert_frame_equal(stats[old_columns], pd.DataFrame(columns=old_columns))


def test_uas_chains_use_current_log_and_denominator(uas_log: pd.DataFrame) -> None:
    start_spec = {"type": "starts_with", "activity": "A_SUBMITTED"}
    activity_spec = {"type": "event_activity", "prefix": "A_"}
    events = apply_filter(uas_log, activity_spec)
    started = apply_filter(events["filtered_df"], start_spec)
    assert started["case_ids"] == ["C1", "C2"]
    assert started["summary"]["percentage_of_input"] == 50.0
    ended = apply_filter(started["filtered_df"], {"type": "ends_with", "activity": "A_DECLINED"})
    assert apply_filter(ended["filtered_df"], {"type": "contains", "activity": "A_PREACCEPTED"})["case_ids"] == ["C1"]

    started_first = apply_filter(uas_log, start_spec)
    events_second = apply_filter(started_first["filtered_df"], activity_spec)
    assert events_second["case_ids"] == ["C2"]
    assert events_second["summary"]["removed_events"] == 1
    assert events_second["summary"]["percentage_of_input"] == 100.0

    by_amount = apply_filter(uas_log, AMOUNT_RANGE)
    approved_spec = {"type": "contains", "activity": "A_APPROVED"}
    approved_by_amount = apply_filter(by_amount["filtered_df"], approved_spec, original_case_count=5)
    assert approved_by_amount["case_ids"] == ["C2"]
    assert approved_by_amount["summary"]["percentage_of_input"] == 50.0
    assert approved_by_amount["summary"]["percentage_of_original"] == 20.0

    approved = apply_filter(uas_log, approved_spec)
    without_accepted = apply_filter(approved["filtered_df"], {"type": "contains", "activity": "O_ACCEPTED", "negate": True})
    assert without_accepted["case_ids"] == ["C4"]
