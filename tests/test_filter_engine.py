"""Comprehensive unit tests for ``src/filter_engine.py`` (Stage 2)."""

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
