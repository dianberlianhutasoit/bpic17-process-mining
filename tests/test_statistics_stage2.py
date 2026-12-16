"""Stage 2 unit, filter-integration, and GUI tests for `build_statistics` and `StatisticsPanel`."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pandas as pd
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from src.constants import (
    COL_ACTIVITY,
    COL_CASE_ID,
    COL_LIFECYCLE,
    COL_RESOURCE,
    COL_TIMESTAMP,
)
from src.data_loader import EventLogValidationError, load_xes
from src.exporter import export_statistics_csv
from src.filter_engine import apply_filter
from src.overview import (
    ACTIVITY_STATS_COLUMNS,
    RESOURCE_STATS_COLUMNS,
    STAGE2_PER_CASE_COLUMNS,
    build_statistics,
)
from src.statistics_panel import NOT_AVAILABLE, PLACEHOLDER_STATUS, StatisticsPanel


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class TestBuildStatisticsContract:
    """Verify `build_statistics(df)` contract, dynamic tables, and immutability."""

    def test_contract_keys_and_no_input_mutation(self, synthetic_df: pd.DataFrame) -> None:
        snapshot = synthetic_df.copy(deep=True)
        result = build_statistics(synthetic_df)

        pd.testing.assert_frame_equal(synthetic_df, snapshot)
        assert set(result.keys()) == {
            "summary",
            "activities",
            "resources",
            "variants",
            "per_case",
        }
        assert list(result["activities"].columns) == ACTIVITY_STATS_COLUMNS
        assert list(result["resources"].columns) == RESOURCE_STATS_COLUMNS
        assert list(result["per_case"].columns) == STAGE2_PER_CASE_COLUMNS

        summary = result["summary"]
        for key in (
            "total_cases",
            "total_events",
            "unique_activities",
            "unique_resources",
            "start_timestamp",
            "end_timestamp",
            "mean_cycle_time_days",
            "median_cycle_time_days",
            "min_cycle_time_days",
            "max_cycle_time_days",
        ):
            assert key in summary

        assert summary["total_cases"] == 14
        assert summary["total_events"] == 38
        assert summary["unique_activities"] == 10
        assert summary["unique_resources"] == 4  # R1, R2, R3, R4 (excludes "", UNKNOWN, None)
        assert summary["missing_resource_events"] == 3

    def test_per_activity_counts_and_related_case_mean_cycle_time(
        self, synthetic_df: pd.DataFrame
    ) -> None:
        result = build_statistics(synthetic_df)
        act_df = result["activities"].set_index(COL_ACTIVITY)

        # In `synthetic_df`:
        # `Review` occurs 9 times across 5 distinct cases:
        # C01 (1d), C02 (2d), C05 (2d), C06 (2d), C07 (2d) -> mean = 9 / 5 = 1.8 days
        review = act_df.loc["Review"]
        assert int(review["event_count"]) == 9
        assert int(review["case_count"]) == 5
        assert float(review["mean_cycle_time_days"]) == pytest.approx(1.8, abs=1e-4)

        # `Audit` occurs 7 times across 2 distinct cases: C03 (3d) and C04 (1d) -> mean = 2.0 days
        audit = act_df.loc["Audit"]
        assert int(audit["event_count"]) == 7
        assert int(audit["case_count"]) == 2
        assert float(audit["mean_cycle_time_days"]) == pytest.approx(2.0, abs=1e-4)

        # `Init` occurs once in C14 (1d)
        init_row = act_df.loc["Init"]
        assert int(init_row["event_count"]) == 1
        assert int(init_row["case_count"]) == 1
        assert float(init_row["mean_cycle_time_days"]) == pytest.approx(1.0, abs=1e-4)

    def test_per_resource_statistics_excludes_missing_tokens(
        self, synthetic_df: pd.DataFrame
    ) -> None:
        result = build_statistics(synthetic_df)
        res_df = result["resources"]

        assert set(res_df[COL_RESOURCE].tolist()) == {"R1", "R2", "R3", "R4"}
        r4 = res_df.set_index(COL_RESOURCE).loc["R4"]
        assert int(r4["event_count"]) == 2
        assert int(r4["case_count"]) == 1
        assert float(r4["mean_cycle_time_days"]) == pytest.approx(1.0, abs=1e-4)

    def test_log_without_resource_or_lifecycle_columns(
        self, synthetic_df: pd.DataFrame
    ) -> None:
        minimal_df = synthetic_df.drop(columns=[COL_RESOURCE, COL_LIFECYCLE])
        result = build_statistics(minimal_df)
        summary = result["summary"]

        assert summary["has_resource"] is False
        assert summary["unique_resources"] is None
        assert summary["has_lifecycle"] is False
        assert summary["lifecycle_transitions"] == []
        assert result["resources"].empty
        assert list(result["resources"].columns) == RESOURCE_STATS_COLUMNS

    def test_empty_schema_valid_dataframe_returns_na_metrics_not_error(
        self, empty_df: pd.DataFrame
    ) -> None:
        result = build_statistics(empty_df)
        summary = result["summary"]

        assert summary["total_cases"] == 0
        assert summary["total_events"] == 0
        assert summary["unique_activities"] == 0
        assert summary["unique_resources"] == 0
        assert summary["start_timestamp"] is None
        assert summary["end_timestamp"] is None
        assert summary["mean_cycle_time_days"] is None
        assert summary["median_cycle_time_days"] is None
        assert result["activities"].empty
        assert result["resources"].empty
        assert result["per_case"].empty

    @pytest.mark.parametrize(
        "bad_df",
        [
            pd.DataFrame({"foo": [1]}),
            pd.DataFrame(
                [{COL_CASE_ID: "", COL_ACTIVITY: "Act", COL_TIMESTAMP: "2025-01-01T00:00:00Z"}]
            ),
            pd.DataFrame(
                [{COL_CASE_ID: "C1", COL_ACTIVITY: None, COL_TIMESTAMP: "2025-01-01T00:00:00Z"}]
            ),
            pd.DataFrame(
                [{COL_CASE_ID: "C1", COL_ACTIVITY: "Act", COL_TIMESTAMP: "invalid-ts"}]
            ),
        ],
    )
    def test_invalid_schema_or_values_raise_validation_error(
        self, bad_df: pd.DataFrame
    ) -> None:
        with pytest.raises(EventLogValidationError):
            build_statistics(bad_df)


class TestFilterResetAndExporterIntegration:
    """Verify dynamic statistics after filter chains, reset, and Stage 2 CSV export."""

    def test_statistics_follow_filtered_df_and_reset_to_original(
        self, synthetic_df: pd.DataFrame
    ) -> None:
        base_stats = build_statistics(synthetic_df)

        # Filter 1: contains 'Review' -> 5 cases (C01, C02, C05, C06, C07), full traces preserved
        f1 = apply_filter(
            synthetic_df,
            {"type": "contains", "activity": "Review"},
            original_case_count=base_stats["summary"]["total_cases"],
        )
        stats_f1 = build_statistics(f1["filtered_df"])
        assert stats_f1["summary"]["total_cases"] == 5
        assert stats_f1["summary"]["total_events"] == 14
        # Full trace duration of C01 (Submit 08:00 -> Review 14:00 -> Archive +1d 08:00) = 1.0 day
        c01_dur = stats_f1["per_case"].set_index(COL_CASE_ID).loc["C01", "cycle_time_days"]
        assert float(c01_dur) == pytest.approx(1.0, abs=1e-6)
        assert stats_f1["summary"]["mean_cycle_time_days"] == pytest.approx(
            f1["summary"]["mean_cycle_time_days"], abs=1e-4
        )

        # Filter 2 (AND): ends_with 'Archive' -> only C01 survives
        f2 = apply_filter(
            f1["filtered_df"],
            {"type": "ends_with", "activity": "Archive"},
            original_case_count=base_stats["summary"]["total_cases"],
        )
        stats_f2 = build_statistics(f2["filtered_df"])
        assert stats_f2["summary"]["total_cases"] == 1
        assert stats_f2["summary"]["total_events"] == 3
        assert stats_f2["summary"]["mean_cycle_time_days"] == pytest.approx(1.0, abs=1e-4)

        # Filter 3: 0 matching cases -> empty valid statistics
        f_empty = apply_filter(
            synthetic_df,
            {"type": "contains", "activity": "TidakAdaAktivitasIni"},
        )
        stats_empty = build_statistics(f_empty["filtered_df"])
        assert stats_empty["summary"]["total_cases"] == 0
        assert stats_empty["summary"]["mean_cycle_time_days"] is None

        # Reset to original_df -> exact baseline restored
        reset_stats = build_statistics(synthetic_df)
        assert reset_stats["summary"]["total_cases"] == base_stats["summary"]["total_cases"]
        assert reset_stats["summary"]["total_events"] == base_stats["summary"]["total_events"]
        assert (
            reset_stats["summary"]["mean_cycle_time_days"]
            == base_stats["summary"]["mean_cycle_time_days"]
        )

    def test_export_statistics_csv_accepts_build_statistics_output(
        self, synthetic_df: pd.DataFrame, tmp_path: Path
    ) -> None:
        stats = build_statistics(synthetic_df)
        written = export_statistics_csv(stats, tmp_path / "out.csv", dataset="Sintetis")
        assert len(written) == 4
        res_exported = pd.read_csv(written[2], encoding="utf-8-sig")
        assert set(res_exported[COL_RESOURCE].tolist()) == {"R1", "R2", "R3", "R4"}
        assert "mean_cycle_time_days" in res_exported.columns


class TestStatisticsPanelWidget:
    """Headless PySide6 tests for `StatisticsPanel`."""

    def test_initial_and_populated_panel_states(
        self, qapp: QApplication, synthetic_df: pd.DataFrame
    ) -> None:
        panel = StatisticsPanel()
        assert panel.status_label.text() == PLACEHOLDER_STATUS
        assert panel.metrics_table.model().rowCount() == 0

        stats = build_statistics(synthetic_df)
        panel.set_statistics(
            stats,
            dataset_name="synthetic_sample.xes",
            filter_description="Tanpa filter (log asli)",
        )

        assert "synthetic_sample.xes" in panel.status_label.text()
        assert panel.metric_value("Jumlah case") == "14"
        assert panel.metric_value("Jumlah event") == "38"
        assert panel.metric_value("Aktivitas unik") == "10"
        assert panel.metric_value("Resource unik") == "4"
        assert panel.activities_table.model().rowCount() == 10
        assert panel.resources_table.model().rowCount() == 4
        assert panel.per_case_table.model().rowCount() == 14

        # Search filters per-case table dynamically
        panel.search_edit.setText("C05")
        assert panel.per_case_table.model().rowCount() == 1

        # Double-clicking emits Case ID
        emitted: list[str] = []
        panel.open_case_requested.connect(emitted.append)
        idx = panel.per_case_table.model().index(0, 0)
        panel._on_per_case_double_clicked(idx)
        assert emitted == ["C05"]

        # `clear()` wipes everything cleanly without stale rows
        panel.clear()
        assert panel.status_label.text() == PLACEHOLDER_STATUS
        assert panel.search_edit.text() == ""
        assert panel.activities_table.model().rowCount() == 0
        assert panel.resources_table.model().rowCount() == 0
        assert panel.per_case_table.model().rowCount() == 0

    def test_panel_handles_missing_resource_and_empty_filtered_log(
        self, qapp: QApplication, synthetic_df: pd.DataFrame, empty_df: pd.DataFrame
    ) -> None:
        panel = StatisticsPanel()

        # Log without `org:resource` (such as Sepsis)
        no_res_stats = build_statistics(synthetic_df.drop(columns=[COL_RESOURCE]))
        panel.set_statistics(no_res_stats, dataset_name="Sepsis")
        assert panel.metric_value("Resource unik") == NOT_AVAILABLE
        assert "tidak tersedia" in panel.resources_label.text().lower()
        assert panel.resources_table.model().rowCount() == 0

        # Empty filtered log -> Mean cycle time shows N/A (never 0)
        empty_stats = build_statistics(empty_df)
        panel.set_statistics(empty_stats, filter_description="contains 'X'")
        assert panel.metric_value("Jumlah case") == "0"
        assert panel.metric_value("Mean cycle time") == NOT_AVAILABLE
        assert NOT_AVAILABLE in panel.status_label.text()

    def test_panel_with_real_sepsis_dataset_if_present(
        self, qapp: QApplication
    ) -> None:
        sepsis_path = Path("data/Sepsis Cases - Event Log.xes")
        if not sepsis_path.exists():
            sepsis_path = Path("data/Sepsis Cases - Event Log.xes.gz")
        if not sepsis_path.exists():
            pytest.skip("Sepsis dataset not present in data/ directory.")

        loaded = load_xes(sepsis_path)
        stats = build_statistics(loaded)
        panel = StatisticsPanel()
        panel.set_statistics(stats, dataset_name=loaded.file_name)

        assert panel.metric_value("Jumlah case") == "1,050"
        assert panel.metric_value("Jumlah event") == "15,214"
        assert panel.metric_value("Aktivitas unik") == "16"
        assert panel.metric_value("Resource unik") == NOT_AVAILABLE
        assert panel.activities_table.model().rowCount() == 16
        assert panel.resources_table.model().rowCount() == 0
        assert panel.per_case_table.model().rowCount() == 1050
