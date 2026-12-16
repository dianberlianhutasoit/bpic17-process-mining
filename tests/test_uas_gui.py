# File: C:\proyek\bpic17-process-mining\tests\test_uas_gui.py
"""Uji GUI UAS: panel filter untuk tipe filter baru dan persentase hasil filter.

Log sintetis ditulis sebagai file XES sungguhan lalu dimuat lewat MainWindow.
Nama aktivitas sengaja bukan nama BPIC 2012 (aplikasi harus general-purpose).
Nilai harapan dihitung manual dari CASES, bukan dari kode yang diuji.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest
import pandas as pd
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

import src.main_window as main_window
from src import app_state, evaluation, filter_panel as filter_panel_module
from src.constants import COL_CASE_ID
from src.contracts import AppState, COL_UTC_OFFSET_MINUTES
from src.evaluation_panel import EvaluationPanel
from src.main_window import MainWindow
from src.statistics_panel import StatisticsPanel

# case -> (atribut case, [(aktivitas, hari ke-, lifecycle)])
CASES: dict[str, tuple[dict[str, str], list[tuple[str, int, str]]]] = {
    "C1": (
        {"AMOUNT_REQ": "5000"},
        [
            ("Registration", 1, "COMPLETE"),
            ("Triage", 2, "COMPLETE"),
            ("Approve", 3, "START"),
            ("Approve", 3, "COMPLETE"),
            ("Discharge", 6, "COMPLETE"),
        ],
    ),
    "C2": (
        {"AMOUNT_REQ": "15000"},
        [("Registration", 1, "COMPLETE"), ("Approve", 3, "COMPLETE"), ("Discharge", 6, "COMPLETE")],
    ),
    "C3": (
        {"AMOUNT_REQ": "20000"},
        [("Registration", 1, "COMPLETE"), ("Triage", 2, "COMPLETE"), ("Discharge", 6, "COMPLETE")],
    ),
    "C4": (
        {"AMOUNT_REQ": "25000"},
        [("Triage", 1, "COMPLETE"), ("Decline", 2, "COMPLETE")],
    ),
}
TOTAL_CASES = 4
TOTAL_EVENTS = 13  # 5 + 3 + 3 + 2
ACTIVITIES = {"Registration", "Triage", "Approve", "Discharge", "Decline"}
FILE_NAME = "uas_sintetis.xes"
NEW_TYPES = {
    "starts_with",
    "event_activity",
    "event_lifecycle",
    "case_attribute",
    "time_range",
    "variant_top",
}


def write_xes(path: Path, cases: dict) -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<log xes.version="1.0">']
    for case_id, (attributes, events) in cases.items():
        lines.append(f'<trace><string key="concept:name" value={quoteattr(case_id)}/>')
        for key, value in attributes.items():
            lines.append(f"<string key={quoteattr(key)} value={quoteattr(value)}/>")
        for activity, day, lifecycle in events:
            lines.append("<event>")
            lines.append(f'<string key="concept:name" value={quoteattr(activity)}/>')
            lines.append(f'<date key="time:timestamp" value="2020-01-{day:02d}T10:00:00.000+00:00"/>')
            lines.append(f'<string key="lifecycle:transition" value={quoteattr(lifecycle)}/>')
            lines.append("</event>")
        lines.append("</trace>")
    lines.append("</log>")
    path.write_text("\n".join(lines), encoding="utf-8")
    return str(path)


# ------------------------------------------------------------------------ fixture
@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def dialogs(monkeypatch) -> list[tuple[str, str, str]]:
    shown: list[tuple[str, str, str]] = []
    for kind in ("critical", "warning", "information"):
        monkeypatch.setattr(
            QMessageBox,
            kind,
            staticmethod(lambda _parent, title, text, _k=kind: shown.append((_k, title, text))),
        )
    return shown


def wait_idle(win: MainWindow, timeout: float = 120.0) -> None:
    deadline = time.monotonic() + timeout
    while win._busy() or any(thread.isRunning() for thread in win._threads):
        assert time.monotonic() < deadline, "worker tidak selesai tepat waktu"
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()


@pytest.fixture
def window(app, dialogs):
    win = MainWindow()
    yield win
    wait_idle(win)
    win.close()


@pytest.fixture
def import_file(monkeypatch) -> Callable[[MainWindow, str], None]:
    def _import(win: MainWindow, path: str) -> None:
        monkeypatch.setattr(main_window, "open_xes_file_dialog", lambda *_a, **_k: path)
        win.on_import()
        wait_idle(win)

    return _import


@pytest.fixture
def loaded(window, tmp_path, import_file) -> MainWindow:
    import_file(window, write_xes(tmp_path / FILE_NAME, CASES))
    return window


def apply(win: MainWindow, spec: dict) -> None:
    win.on_apply_filter(spec)
    wait_idle(win)


def select_type(panel, key: str) -> None:
    panel.type_combo.setCurrentIndex(panel.type_combo.findData(key))
    assert panel.type_combo.currentData() == key


def list_values(widget) -> list[str]:
    return [widget.item(row).data(Qt.ItemDataRole.UserRole) for row in range(widget.count())]


def check_item(widget, value: str) -> None:
    for row in range(widget.count()):
        item = widget.item(row)
        if item.data(Qt.ItemDataRole.UserRole) == value:
            item.setCheckState(Qt.CheckState.Checked)
            return
    raise AssertionError(f"{value!r} tidak ada di daftar")


def case_ids_in_explorer(win: MainWindow) -> set[str]:
    return set(win.explorer.case_table.model().dataframe[COL_CASE_ID].astype(str))


def test_statistics_panel_renders_shared_variant_table(app) -> None:
    panel = StatisticsPanel()
    panel.set_variants(
        pd.DataFrame(
            {
                "rank": [1, 2],
                "variant": ["A -> B", "A -> C"],
                "case_count": [3, 1],
                "case_percentage": [75.0, 25.0],
            }
        )
    )

    shown = panel.variants_table.model().dataframe
    assert list(shown["peringkat"]) == [1, 2]
    assert list(shown["variant"]) == ["A -> B", "A -> C"]
    assert list(shown["jumlah_case"]) == [3, 1]
    assert "2 variant, 4 case" in panel.variants_label.text()
    panel.close()


def test_evaluation_panel_renders_three_algorithm_comparison(app) -> None:
    panel = EvaluationPanel()
    panel.set_comparison(
        {
            "algorithms": ["alpha", "heuristics", "inductive"],
            "table": {
                "soundness": {"alpha": False, "heuristics": True, "inductive": None},
                "fitness": {"alpha": 0.8, "heuristics": 0.9, "inductive": None},
            },
            "details": {
                "alpha": {"errors": ["precision: unavailable"]},
                "heuristics": {"errors": []},
                "inductive": {"errors": ["discovery failed"]},
            },
        }
    )

    table = panel.comparison_table
    assert not table.isHidden()
    assert table.columnCount() == 4
    assert table.item(0, 1).text() == "Not Sound"
    assert table.item(0, 2).text() == "Sound"
    assert table.item(0, 3).text() == "N/A"
    assert "discovery failed" in panel.details.toPlainText()
    panel.close()


def test_app_state_keeps_per_algorithm_evaluations_and_clears_on_log_change(
    synthetic_df,
) -> None:
    state = AppState()
    revision = app_state.set_log(state, synthetic_df)
    comparison = {
        "algorithms": ["alpha", "heuristics", "inductive"],
        "table": {},
        "details": {
            "alpha": {"fitness": 0.8},
            "heuristics": {"fitness": 0.9},
            "inductive": {"fitness": 1.0},
        },
    }

    assert app_state.set_evaluation_comparison(state, revision, comparison)
    assert set(state.evaluations_by_algorithm) == {"alpha", "heuristics", "inductive"}
    app_state.set_log(state, synthetic_df.copy())
    assert state.evaluation_comparison is None
    assert state.evaluations_by_algorithm == {}
    assert state.models_by_algorithm == {}


def test_heuristics_miner_is_available_in_discovery_choice(window) -> None:
    index = window.algorithm_combo.findData("heuristics")
    assert index >= 0
    assert window.algorithm_combo.itemText(index) == "Heuristics Miner"
    assert window.algorithm_combo.model().item(index).isEnabled()


def test_main_window_evaluates_comparison_in_worker(
    window, synthetic_df, monkeypatch
) -> None:
    comparison = {
        "algorithms": ["alpha", "heuristics", "inductive"],
        "table": {"fitness": {"alpha": 0.8, "heuristics": 0.9, "inductive": 1.0}},
        "details": {
            "alpha": {"fitness": 0.8, "errors": []},
            "heuristics": {"fitness": 0.9, "errors": []},
            "inductive": {"fitness": 1.0, "errors": []},
        },
    }
    captured_models = {}

    def compare(_df, models):
        captured_models.update(models)
        return comparison

    monkeypatch.setattr(evaluation, "compare_models", compare)
    app_state.set_log(window.state, synthetic_df)
    window._update_enabled_state()

    window.on_run_evaluation()
    wait_idle(window)

    assert window.state.evaluation_comparison == comparison
    assert set(captured_models) == {"alpha", "heuristics", "inductive"}
    assert set(window.state.evaluations_by_algorithm) == {"alpha", "heuristics", "inductive"}
    assert not window.eval_panel.comparison_table.isHidden()


def test_export_active_xes_calls_shakila_exporter(window, synthetic_df, monkeypatch) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        main_window.QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *_args, **_kwargs: ("active.xes", "XES (*.xes *.xes.gz)")),
    )

    def export_xes(frame, path):
        captured["frame"] = frame
        captured["path"] = path
        return path

    monkeypatch.setattr(main_window.exporter, "export_xes", export_xes, raising=False)
    window.state.active_df = synthetic_df

    window.on_export_xes()

    assert captured == {"frame": synthetic_df, "path": "active.xes"}
    assert "active.xes" in window.status_label.text()


# ------------------------------------------------------------ pilihan dari log
def test_all_filter_types_are_listed(loaded) -> None:
    combo = loaded.filter_panel.type_combo
    keys = {combo.itemData(i) for i in range(combo.count())}
    assert NEW_TYPES <= keys
    assert {"contains", "ends_with", "repeated", "same_resource", "eventually"} <= keys


def test_choices_come_from_the_loaded_log(loaded) -> None:
    panel = loaded.filter_panel
    assert [panel.attribute_combo.itemData(i) for i in range(panel.attribute_combo.count())] == [
        "case:AMOUNT_REQ"
    ]
    assert list_values(panel.event_lifecycle_list) == ["COMPLETE", "START"]
    assert set(list_values(panel.event_activities_list)) == ACTIVITIES
    assert set(list_values(panel.starts_list)) == {"Registration", "Triage"}


def test_types_with_missing_dependencies_follow_availability(loaded) -> None:
    panel = loaded.filter_panel
    model = panel.type_combo.model()
    variant = model.item(panel.type_combo.findData("variant_top")).isEnabled()
    assert variant == filter_panel_module.variants_available()
    time_range = model.item(panel.type_combo.findData("time_range")).isEnabled()
    assert time_range == ("time:utc_offset_minutes" in loaded.state.active_df.columns)


# ------------------------------------------------------------ build_spec per tipe
def test_spec_starts_with_and_negate(loaded) -> None:
    panel = loaded.filter_panel
    select_type(panel, "starts_with")
    panel.activity_combo.setCurrentText("Registration")
    assert panel.build_spec() == {"type": "starts_with", "activity": "Registration"}
    panel.negate_check.setChecked(True)
    assert panel.build_spec() == {"type": "starts_with", "activity": "Registration", "negate": True}


def test_event_level_types_never_carry_negate(loaded) -> None:
    panel = loaded.filter_panel
    select_type(panel, "contains")
    panel.negate_check.setChecked(True)
    select_type(panel, "event_activity")
    assert not panel.negate_check.isChecked()
    panel.prefix_edit.setText("A")
    assert panel.build_spec() == {"type": "event_activity", "prefix": "A"}


def test_spec_event_activity_from_list(loaded) -> None:
    panel = loaded.filter_panel
    select_type(panel, "event_activity")
    panel.event_mode_combo.setCurrentIndex(panel.event_mode_combo.findData("activities"))
    assert panel.build_spec() is None  # belum ada yang dicentang
    assert panel.hint_label.text()
    check_item(panel.event_activities_list, "Approve")
    check_item(panel.event_activities_list, "Triage")
    spec = panel.build_spec()
    assert spec["type"] == "event_activity"
    assert sorted(spec["activities"]) == ["Approve", "Triage"]


def test_spec_event_lifecycle(loaded) -> None:
    panel = loaded.filter_panel
    select_type(panel, "event_lifecycle")
    check_item(panel.event_lifecycle_list, "COMPLETE")
    assert panel.build_spec() == {"type": "event_lifecycle", "values": ["COMPLETE"]}


def test_spec_case_attribute_range_and_validation(loaded) -> None:
    panel = loaded.filter_panel
    select_type(panel, "case_attribute")
    panel.attr_min_edit.setText("10000")
    panel.attr_max_edit.setText("20000")
    assert panel.build_spec() == {
        "type": "case_attribute",
        "attribute": "case:AMOUNT_REQ",
        "min": 10000,
        "max": 20000,
    }
    panel.attr_min_edit.setText("abc")
    assert panel.build_spec() is None
    panel.attr_min_edit.setText("30000")
    assert panel.build_spec() is None  # min lebih besar dari max
    assert panel.hint_label.text()


def test_spec_case_attribute_values(loaded) -> None:
    panel = loaded.filter_panel
    select_type(panel, "case_attribute")
    panel.attr_mode_combo.setCurrentIndex(panel.attr_mode_combo.findData("values"))
    panel.attr_values_edit.setText("5000; 15000")
    spec = panel.build_spec()
    expected = (
        [5000, 15000]
        if pd.api.types.is_numeric_dtype(loaded.state.active_df["case:AMOUNT_REQ"])
        else ["5000", "15000"]
    )
    assert spec["values"] == expected


def test_spec_time_range(loaded) -> None:
    panel = loaded.filter_panel
    select_type(panel, "time_range")
    panel.time_mode_combo.setCurrentIndex(panel.time_mode_combo.findData("contained"))
    panel.start_date.setDate(QDate(2011, 11, 1))
    panel.end_date.setDate(QDate(2011, 11, 30))
    assert panel.build_spec() == {
        "type": "time_range",
        "mode": "contained",
        "start": "2011-11-01",
        "end": "2011-11-30",
    }
    panel.end_date.setDate(QDate(2011, 10, 1))
    assert panel.build_spec() is None


def test_spec_variant_top(loaded) -> None:
    panel = loaded.filter_panel
    select_type(panel, "variant_top")
    panel.k_spin.setValue(5)
    assert panel.build_spec() == {"type": "variant_top", "k": 5}


def test_local_time_filter_and_xes_round_trip(window, tmp_path, import_file, monkeypatch) -> None:
    path = Path(write_xes(tmp_path / "local.xes", {"C2": CASES["C2"]}))
    path.write_text(path.read_text(encoding="utf-8").replace(
        "2020-01-01T10:00:00.000+00:00", "2020-01-02T00:30:00.000+01:00"
    ), encoding="utf-8")
    import_file(window, str(path))
    panel = window.filter_panel
    select_type(panel, "time_range")
    assert panel.start_date.date() == QDate(2020, 1, 2)
    panel.end_date.setDate(QDate(2020, 1, 2))
    apply(window, panel.build_spec())
    assert window.last_filter_result["case_ids"] == ["C2"]
    target = tmp_path / "active.xes.gz"
    monkeypatch.setattr(main_window.QFileDialog, "getSaveFileName", staticmethod(
        lambda *_args, **_kwargs: (str(target), "XES (*.xes *.xes.gz)")
    ))
    snapshot = window.state.active_df.reset_index(drop=True)
    window.on_export_xes()
    assert target.exists()
    import_file(window, str(target))
    pd.testing.assert_frame_equal(window.state.active_df[snapshot.columns], snapshot)
    assert window.state.active_df[COL_UTC_OFFSET_MINUTES].tolist() == [60, 0, 0]
    assert case_ids_in_explorer(window) == {"C2"}
    assert window.state.filter_specs == []


def test_unknown_offset_disables_local_date_filter(window, tmp_path, import_file) -> None:
    path = Path(write_xes(tmp_path / "unknown.xes", {"C2": CASES["C2"]}))
    path.write_text(path.read_text(encoding="utf-8").replace("+00:00", "", 1), encoding="utf-8")
    import_file(window, str(path))
    assert window.state.active_df[COL_UTC_OFFSET_MINUTES].isna().any()
    panel = window.filter_panel
    assert not panel.type_combo.model().item(panel.type_combo.findData("time_range")).isEnabled()


def test_variant_top_uses_filtered_log_and_updates_case_explorer(loaded) -> None:
    apply(loaded, {"type": "event_activity", "prefix": "Registration"})
    apply(loaded, {"type": "variant_top", "k": 1})
    assert loaded.last_filter_result["summary"]["percentage_of_input"] == 100.0
    assert case_ids_in_explorer(loaded) == {"C1", "C2", "C3"}
    variants = loaded.stats_panel.variants_table.model().dataframe
    assert variants["jumlah_case"].tolist() == [3]


# ------------------------------------------------------------ lewat engine + GUI
def test_event_level_prefix_filter_removes_events(loaded) -> None:
    apply(loaded, {"type": "event_activity", "prefix": "A"})
    assert loaded.stats["summary"]["total_events"] == 3
    assert loaded.stats["summary"]["total_cases"] == 2
    assert loaded.last_filter_result["summary"]["removed_events"] == 10
    assert "10 event dibuang" in loaded.filter_panel.result_label.text()


def test_lifecycle_filter_is_case_insensitive(loaded) -> None:
    apply(loaded, {"type": "event_lifecycle", "values": ["complete"]})
    assert loaded.stats["summary"]["total_events"] == TOTAL_EVENTS - 1
    assert loaded.stats["summary"]["total_cases"] == TOTAL_CASES
    assert loaded.last_filter_result["summary"]["removed_events"] == 1


def test_case_attribute_then_contains_shows_both_percentages(loaded) -> None:
    apply(loaded, {"type": "case_attribute", "attribute": "case:AMOUNT_REQ", "min": 10000, "max": 20000})
    assert case_ids_in_explorer(loaded) == {"C2", "C3"}  # batas 20000 inklusif
    apply(loaded, {"type": "contains", "activity": "Approve"})
    assert case_ids_in_explorer(loaded) == {"C2"}
    summary = loaded.last_filter_result["summary"]
    assert summary["percentage_of_input"] == pytest.approx(50.0)
    assert summary["percentage_of_original"] == pytest.approx(25.0)
    label = loaded.filter_panel.result_label.text()
    assert "50.0000%" in label and "25.0000%" in label
    status = loaded.status_label.text()
    assert "case log asal (25.0000%)" in status and "50.0000%" in status


def test_negated_contains_chain(loaded) -> None:
    apply(loaded, {"type": "contains", "activity": "Approve"})
    apply(loaded, {"type": "contains", "activity": "Triage", "negate": True})
    assert case_ids_in_explorer(loaded) == {"C2"}


def test_starts_with_from_quick_list(loaded) -> None:
    panel = loaded.filter_panel
    item = next(
        panel.starts_list.item(row)
        for row in range(panel.starts_list.count())
        if panel.starts_list.item(row).data(Qt.ItemDataRole.UserRole) == "Registration"
    )
    panel._on_quick("starts_with", item)
    wait_idle(loaded)
    assert case_ids_in_explorer(loaded) == {"C1", "C2", "C3"}


def test_zero_match_keeps_log_and_reports_result(loaded, dialogs) -> None:
    apply(loaded, {"type": "contains", "activity": "Tidak Ada"})
    assert loaded.state.filter_specs == []
    assert loaded.stats["summary"]["total_cases"] == TOTAL_CASES
    assert dialogs[-1][0] == "information"
    assert "tidak diubah" in loaded.filter_panel.result_label.text()


def test_reset_clears_result_label(loaded) -> None:
    apply(loaded, {"type": "contains", "activity": "Approve"})
    assert loaded.filter_panel.result_label.text()
    loaded.on_reset_filters()
    wait_idle(loaded)
    assert loaded.filter_panel.result_label.text() == ""
    assert case_ids_in_explorer(loaded) == set(CASES)
