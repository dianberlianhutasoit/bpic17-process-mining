"""Uji GUI Tahap 2: Import -> Statistics -> Filter -> Cases -> Reset -> Discovery -> Evaluation.

Log sintetis ditulis sebagai file XES sungguhan lalu dimuat lewat MainWindow, sehingga
loader, worker, panel, filter engine, discovery, dan exporter ikut teruji.
Nama aktivitas sengaja bukan nama BPIC17 (aplikasi harus general-purpose).
Nilai harapan dihitung manual dari CASES, bukan dari kode yang diuji.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shutil
import time
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

import src.main_window as main_window
from src import app_state, evaluation
from src.constants import COL_CASE_ID
from src.discovery import DiscoveryError
from src.main_window import MainWindow

# case -> [(aktivitas, hari ke-, resource)]
CASES: dict[str, list[tuple[str, int, str]]] = {
    "S1": [("Registration", 1, "N1"), ("Triage", 2, "N1"), ("Antibiotics", 3, "N2"), ("Discharge", 6, "N1")],
    "S2": [("Registration", 1, "N1"), ("Triage", 2, "N1"), ("Surgery", 3, "N3"), ("Discharge", 6, "N1")],
    "S3": [
        ("Registration", 1, "N1"),
        ("Triage", 2, "N1"),
        ("Antibiotics", 3, "N2"),
        ("Surgery", 4, "N3"),
        ("Discharge", 6, "N1"),
    ],
    "S4": [("Registration", 1, "N1"), ("Triage", 2, "N1"), ("Discharge", 6, "N1")],
    "S5": [
        ("Registration", 1, "N1"),
        ("Triage", 2, "N1"),
        ("Antibiotics", 3, "N2"),
        ("Antibiotics", 4, "N2"),
        ("Discharge", 6, "N1"),
    ],
}
TOTAL_CASES = 5
TOTAL_EVENTS = 21
ACTIVITIES = {"Registration", "Triage", "Antibiotics", "Surgery", "Discharge"}
CONTAINS_SURGERY = {"S2", "S3"}
CONTAINS_ANTIBIOTICS = {"S1", "S3", "S5"}
FILE_NAME = "sintetis.xes"


def write_xes(
    path: Path,
    cases: dict,
    *,
    with_resource: bool = True,
    with_lifecycle: bool = True,
) -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<log xes.version="1.0">']
    for case_id, events in cases.items():
        lines.append(f'<trace><string key="concept:name" value={quoteattr(case_id)}/>')
        for activity, day, resource in events:
            lines.append("<event>")
            lines.append(f'<string key="concept:name" value={quoteattr(activity)}/>')
            lines.append(f'<date key="time:timestamp" value="2020-01-{day:02d}T10:00:00.000+00:00"/>')
            if with_lifecycle:
                lines.append('<string key="lifecycle:transition" value="complete"/>')
            if with_resource:
                lines.append(f'<string key="org:resource" value={quoteattr(resource)}/>')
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
    """Catat QMessageBox alih-alih menampilkannya (dialog modal akan menggantung test)."""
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
def xes(tmp_path) -> str:
    return write_xes(tmp_path / FILE_NAME, CASES)


@pytest.fixture
def import_file(monkeypatch) -> Callable[[MainWindow, str], None]:
    def _import(win: MainWindow, path: str) -> None:
        monkeypatch.setattr(main_window, "open_xes_file_dialog", lambda *_a, **_k: path)
        win.on_import()
        wait_idle(win)

    return _import


@pytest.fixture
def loaded(window, xes, import_file) -> MainWindow:
    import_file(window, xes)
    return window


def apply(win: MainWindow, spec: dict) -> None:
    win.on_apply_filter(spec)
    wait_idle(win)


def combo_items(combo) -> list[str]:
    return [combo.itemText(i) for i in range(combo.count())]


def case_ids_in_explorer(win: MainWindow) -> set[str]:
    return set(win.explorer.case_table.model().dataframe[COL_CASE_ID].astype(str))


def choose_algorithm(win: MainWindow, key: str) -> None:
    win.algorithm_combo.setCurrentIndex(win.algorithm_combo.findData(key))


# ------------------------------------------------------------------ struktur GUI
def test_four_main_tabs_and_no_exercise_tabs(window) -> None:
    titles = [window.tabs.tabText(i) for i in range(window.tabs.count())]
    assert titles == ["Statistics", "Cases", "Discovery", "Evaluation"]
    assert not any("Exercise" in title or "11." in title for title in titles)


def test_actions_are_disabled_before_import(window) -> None:
    assert not window.act_reset.isEnabled()
    assert not window.btn_discover.isEnabled()
    assert not window.btn_evaluate.isEnabled()
    assert not window.filter_panel.btn_apply.isEnabled()
    assert not window.act_export_stats.isEnabled()
    assert window.state.active_df is None


# ------------------------------------------------------------ impor + statistik
def test_import_fills_statistics_cases_and_filter_choices(loaded) -> None:
    summary = loaded.stats["summary"]
    assert summary["total_cases"] == TOTAL_CASES
    assert summary["total_events"] == TOTAL_EVENTS
    assert loaded.stats_panel.metric_value("Jumlah case") == "5"
    assert FILE_NAME in loaded.stats_panel.status_label.text()
    assert case_ids_in_explorer(loaded) == set(CASES)
    # pilihan filter berasal dari log, bukan dari kode
    assert set(combo_items(loaded.filter_panel.activity_combo)) == ACTIVITIES
    assert loaded.filter_panel.contains_list.count() == len(ACTIVITIES)
    assert loaded.state.revision_id > 0


def test_import_failure_keeps_active_log(loaded, tmp_path, import_file, dialogs) -> None:
    before_df = loaded.state.active_df
    broken = tmp_path / "rusak.xes"
    broken.write_text("<log><trace>", encoding="utf-8")
    import_file(loaded, str(broken))
    assert dialogs[-1][0] == "critical"
    assert loaded.state.active_df is before_df
    assert loaded.loaded.file_name == FILE_NAME


def test_new_file_clears_everything_and_choices_follow_new_log(loaded, tmp_path, import_file) -> None:
    apply(loaded, {"type": "contains", "activity": "Surgery"})
    other = write_xes(
        tmp_path / "lain.xes",
        {"X1": [("Alpha", 1, "U1"), ("Beta", 2, "U1")]},
    )
    import_file(loaded, other)
    assert loaded.state.filter_specs == []
    assert loaded.state.active_model is None
    assert loaded.stats["summary"]["total_cases"] == 1
    assert combo_items(loaded.filter_panel.activity_combo) == ["Alpha", "Beta"]
    assert case_ids_in_explorer(loaded) == {"X1"}


def test_missing_optional_columns_disable_matching_filters(window, tmp_path, import_file) -> None:
    path = write_xes(tmp_path / "polos.xes", CASES, with_resource=False, with_lifecycle=False)
    import_file(window, path)
    panel = window.filter_panel
    index = panel.type_combo.findData("same_resource")
    assert not panel.type_combo.model().item(index).isEnabled()
    assert not panel.lifecycle_combo.isEnabled()


def test_resource_filter_enabled_when_log_has_resource(loaded) -> None:
    panel = loaded.filter_panel
    index = panel.type_combo.findData("same_resource")
    assert panel.type_combo.model().item(index).isEnabled()
    assert panel.lifecycle_combo.isEnabled()


def test_eventually_with_same_activity_is_rejected_by_panel(loaded) -> None:
    panel = loaded.filter_panel
    panel.type_combo.setCurrentIndex(panel.type_combo.findData("eventually"))
    panel.activity_combo.setCurrentIndex(0)
    panel.second_combo.setCurrentIndex(0)
    assert panel.build_spec() is None


# ------------------------------------------------------------------------ filter
def test_filter_updates_statistics_cases_and_status(loaded) -> None:
    apply(loaded, {"type": "contains", "activity": "Surgery"})
    assert loaded.state.filter_specs == [{"type": "contains", "activity": "Surgery"}]
    assert loaded.stats["summary"]["total_cases"] == len(CONTAINS_SURGERY)
    assert case_ids_in_explorer(loaded) == CONTAINS_SURGERY
    text = loaded.status_label.text()
    assert "2 case lolos dari 5" in text and "40.0000%" in text
    assert "Surgery" in loaded.filter_panel.active_label.text()


def test_quick_list_click_applies_contains_filter(loaded) -> None:
    panel = loaded.filter_panel
    row = next(
        i
        for i in range(panel.contains_list.count())
        if panel.contains_list.item(i).data(0x0100) == "Surgery"  # Qt.UserRole
    )
    panel._on_quick("contains", panel.contains_list.item(row))
    wait_idle(loaded)
    assert case_ids_in_explorer(loaded) == CONTAINS_SURGERY


def test_chained_filters_use_original_log_as_denominator(loaded) -> None:
    apply(loaded, {"type": "contains", "activity": "Antibiotics"})
    assert case_ids_in_explorer(loaded) == CONTAINS_ANTIBIOTICS
    apply(loaded, {"type": "contains", "activity": "Surgery"})
    assert case_ids_in_explorer(loaded) == CONTAINS_ANTIBIOTICS & CONTAINS_SURGERY
    summary = loaded.last_filter_result["summary"]
    assert summary["matching_cases"] == 1
    assert summary["denominator_cases"] == TOTAL_CASES
    assert summary["percentage"] == pytest.approx(20.0)
    assert len(loaded.state.filter_specs) == 2


def test_filter_keeps_complete_traces(loaded) -> None:
    apply(loaded, {"type": "contains", "activity": "Surgery"})
    expected_events = sum(len(CASES[case]) for case in CONTAINS_SURGERY)
    assert loaded.stats["summary"]["total_events"] == expected_events
    assert len(loaded.state.active_df) == expected_events


def test_reset_restores_original_log(loaded) -> None:
    original = loaded.state.original_df
    apply(loaded, {"type": "contains", "activity": "Surgery"})
    loaded.on_reset_filters()
    wait_idle(loaded)
    assert loaded.state.filter_specs == []
    assert loaded.state.active_df is original
    assert loaded.stats["summary"]["total_cases"] == TOTAL_CASES
    assert case_ids_in_explorer(loaded) == set(CASES)
    assert not loaded.act_reset.isEnabled()


def test_filter_with_no_match_is_not_an_error_and_keeps_log(loaded, dialogs) -> None:
    apply(loaded, {"type": "contains", "activity": "Tidak Ada"})
    assert loaded.state.filter_specs == []
    assert loaded.stats["summary"]["total_cases"] == TOTAL_CASES
    assert dialogs[-1][0] == "information"
    assert [d for d in dialogs if d[0] == "critical"] == []


def test_invalid_filter_shows_error_and_keeps_log(loaded, dialogs) -> None:
    apply(loaded, {"type": "bogus", "activity": "Surgery"})
    assert dialogs[-1][0] == "critical"
    assert dialogs[-1][1] == "Filter gagal"
    assert loaded.state.filter_specs == []
    assert loaded.stats["summary"]["total_cases"] == TOTAL_CASES


def test_stale_task_result_is_discarded(loaded) -> None:
    before = list(loaded.state.filter_specs)
    loaded._tasks.add("filter")
    # {} akan memicu KeyError bila handler filter sampai dipanggil; revisi usang harus dibuang.
    loaded._on_task_done("filter", loaded.state.revision_id - 1, {})
    assert loaded.state.filter_specs == before
    assert "filter" not in loaded._tasks


def test_app_state_rejects_stale_revision(loaded) -> None:
    state = loaded.state
    stale = state.revision_id - 1
    assert not app_state.apply_filter_result(state, stale, {"type": "contains", "activity": "X"}, state.active_df)
    assert not app_state.set_model(state, stale, {"net": None})
    assert state.filter_specs == []


# ---------------------------------------------------------------------- discovery
@pytest.mark.parametrize("key", ["alpha", "heuristics", "inductive"])
def test_discovery_runs_for_each_algorithm(loaded, key) -> None:
    choose_algorithm(loaded, key)
    assert loaded.btn_discover.isEnabled()
    loaded.btn_discover.click()
    wait_idle(loaded)
    model = loaded.state.active_model
    assert model is not None
    meta = model["metadata"]
    assert meta["algorithm"] == key
    assert meta["case_count"] == TOTAL_CASES
    assert meta["event_count"] == TOTAL_EVENTS
    assert meta["parameter"] == ({"noise_threshold": 0.0} if key == "inductive" else {})
    assert "waktu discovery" in loaded.discovery_status.text()
    if shutil.which("dot") is not None:
        assert loaded.viewer.has_model()


def test_discovery_failure_shows_message_and_no_model(loaded, dialogs, monkeypatch) -> None:
    def broken(*_args, **_kwargs):
        raise DiscoveryError("simulasi kegagalan")

    monkeypatch.setattr(main_window, "discover_model", broken)
    loaded.btn_discover.click()
    wait_idle(loaded)
    assert loaded.state.active_model is None
    assert "Discovery gagal" in loaded.discovery_status.text()
    assert dialogs[-1][0] == "critical"
    assert not loaded.viewer.has_model()


def test_changing_filter_clears_model_and_evaluation(loaded) -> None:
    loaded.btn_discover.click()
    wait_idle(loaded)
    assert loaded.state.active_model is not None
    apply(loaded, {"type": "contains", "activity": "Surgery"})
    assert loaded.state.active_model is None
    assert loaded.state.evaluation is None
    assert not loaded.viewer.has_model()
    assert loaded.discovery_status.text().startswith("Belum ada model")
    assert loaded.eval_panel.value_text("fitness") == "-"
    # UAS comparison evaluates all algorithms without requiring prior discovery.
    assert loaded.btn_evaluate.isEnabled() == callable(
        getattr(evaluation, "compare_models", None)
    )


def test_reset_clears_model(loaded) -> None:
    apply(loaded, {"type": "contains", "activity": "Surgery"})
    loaded.btn_discover.click()
    wait_idle(loaded)
    assert loaded.state.active_model is not None
    loaded.on_reset_filters()
    wait_idle(loaded)
    assert loaded.state.active_model is None


# ---------------------------------------------------------------------- evaluasi
def test_evaluation_shows_metrics_for_active_model(loaded, monkeypatch) -> None:
    choose_algorithm(loaded, "inductive")
    loaded.noise_spin.setValue(0.4)
    loaded.btn_discover.click()
    wait_idle(loaded)
    displayed = loaded.state.active_model
    assert displayed["metadata"]["parameter"] == {"noise_threshold": 0.4}
    loaded.noise_spin.setValue(0.7)
    compare = evaluation.compare_models
    compared = {}

    def capture_comparison(frame, models):
        compared.update(models)
        return compare(frame, models=models)

    monkeypatch.setattr(evaluation, "compare_models", capture_comparison)
    assert loaded.btn_evaluate.isEnabled()
    loaded.btn_evaluate.click()
    wait_idle(loaded)
    assert compared["inductive"] is displayed is loaded.state.active_model
    if callable(getattr(evaluation, "compare_models", None)):
        comparison = loaded.state.evaluation_comparison
        assert comparison is not None
        assert comparison["algorithms"] == ["alpha", "heuristics", "inductive"]
        assert not loaded.eval_panel.comparison_table.isHidden()
        assert loaded.eval_panel.comparison_table.rowCount() == 5
    else:
        result = loaded.state.evaluation
        assert result is not None
        assert set(result) >= {"soundness", "fitness", "precision", "generalization", "simplicity", "errors"}
        assert loaded.eval_panel.value_text("fitness") != "-"
        assert loaded.eval_panel.value_text("simplicity") != "-"
    assert "selesai" in loaded.eval_status.text()
    apply(loaded, {"type": "contains", "activity": "Surgery"})
    assert loaded.state.active_model is None
    assert loaded.state.models_by_algorithm == {}
    assert loaded.state.evaluations_by_algorithm == {}
    assert loaded.state.evaluation_comparison is None


# ------------------------------------------------------------------------ ekspor
def _save_to(monkeypatch, target: Path) -> None:
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *_a, **_k: (str(target), ""))
    )


def test_export_statistics_writes_four_files_with_dataset(loaded, tmp_path, monkeypatch) -> None:
    target = tmp_path / "stat.csv"
    _save_to(monkeypatch, target)
    loaded.on_export_statistics()
    for suffix in ("", "_aktivitas", "_resource", "_per_case"):
        assert (tmp_path / f"stat{suffix}.csv").exists(), suffix
    metrics = pd.read_csv(target, encoding="utf-8-sig")
    assert (metrics["dataset"] == FILE_NAME).all()
    cases = metrics.loc[metrics["metrik"] == "Jumlah case", "nilai"].iat[0]
    assert str(cases) == "5"


def test_export_filter_result_has_counts_and_filter_name(loaded, tmp_path, monkeypatch) -> None:
    apply(loaded, {"type": "contains", "activity": "Surgery"})
    target = tmp_path / "hasil.csv"
    _save_to(monkeypatch, target)
    loaded.on_export_filter()
    summary = pd.read_csv(target, encoding="utf-8-sig")
    assert int(summary["case_lolos"].iat[0]) == len(CONTAINS_SURGERY)
    assert int(summary["denominator_case"].iat[0]) == TOTAL_CASES
    assert "Surgery" in summary["filter"].iat[0]
    for suffix in ("_case", "_evidence", "_event"):
        assert (tmp_path / f"hasil{suffix}.csv").exists(), suffix
