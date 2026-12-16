"""Uji alur GUI Tahap 2 dengan Sepsis asli (QA end-to-end).

MainWindow sungguhan dikendalikan lewat toolbar, panel filter, dan tombol: Import ->
Statistics -> Filter -> Cases -> Export -> Reset -> Discovery -> Evaluation.
Yang diganti hanya dialog pilih/simpan file dan kotak pesan.

- Jalan otomatis bila ``data/Sepsis Cases - Event Log.xes.gz`` ada (~30 detik).
- Evaluasi kedua model butuh ``RUN_STAGE2_FULL=1`` (~3 menit; soundness Inductive
  menunggu batas 60 detik).
- Jawaban Tahap 1 lewat panel filter pada BPIC17 butuh ``RUN_BPIC17_FULL=1``.

Expected sama dengan docs/stage2_test_report.md (dihitung ulang dengan pandas).
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shutil
import time
from pathlib import Path

import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

import src.main_window as main_window
from src import app_state
from src.constants import COL_CASE_ID
from src.main_window import MainWindow

SEPSIS = Path("data/Sepsis Cases - Event Log.xes.gz")
BPIC = Path("data/BPI Challenge 2017.xes.gz")
CHAIN_NAME = "contains 'Admission IC' AND ends with 'Release A'"

pytestmark = pytest.mark.skipif(not SEPSIS.exists(), reason=f"{SEPSIS} tidak ada")
needs_dot = pytest.mark.skipif(shutil.which("dot") is None, reason="Graphviz (dot) tidak terpasang")
needs_full = pytest.mark.skipif(
    os.environ.get("RUN_STAGE2_FULL") != "1",
    reason="Set RUN_STAGE2_FULL=1 untuk evaluasi model lewat GUI (~3 menit).",
)


# ------------------------------------------------------------------ helper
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
            staticmethod(lambda _p, title, text, _k=kind: shown.append((_k, title, text))),
        )
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    )
    return shown


def wait_idle(win: MainWindow, timeout: float = 600.0) -> int:
    """Tunggu semua worker; kembalikan jumlah putaran event loop selama menunggu."""
    deadline = time.monotonic() + timeout
    turns = 0
    while win._busy() or any(thread.isRunning() for thread in win._threads):
        assert time.monotonic() < deadline, "worker tidak selesai tepat waktu"
        QApplication.processEvents()
        turns += 1
        time.sleep(0.01)
    QApplication.processEvents()
    return turns


def import_file(win: MainWindow, path: Path | str, monkeypatch) -> None:
    monkeypatch.setattr(main_window, "open_xes_file_dialog", lambda *_a, **_k: str(path))
    win.act_import.trigger()
    wait_idle(win)


def apply_from_panel(win: MainWindow, kind: str, activity: str, **extra) -> None:
    """Isi panel filter seperti pengguna lalu klik 'Terapkan filter'."""
    panel = win.filter_panel
    panel.type_combo.setCurrentIndex(panel.type_combo.findData(kind))
    QApplication.processEvents()
    panel.activity_combo.setCurrentText(activity)
    if "second" in extra:
        panel.second_combo.setCurrentText(extra["second"])
    if "min_count" in extra:
        panel.min_spin.setValue(extra["min_count"])
    if "lifecycle" in extra:
        panel.lifecycle_combo.setCurrentIndex(panel.lifecycle_combo.findData(extra["lifecycle"]))
    panel.btn_apply.click()
    wait_idle(win)


def open_tab(win: MainWindow, title: str) -> None:
    titles = [win.tabs.tabText(i) for i in range(win.tabs.count())]
    win.tabs.setCurrentIndex(titles.index(title))
    QApplication.processEvents()


def discover(win: MainWindow, algorithm: str) -> None:
    # Buka tab Discovery seperti pengguna; tab tersembunyi tidak punya ukuran nyata.
    open_tab(win, "Discovery")
    win.algorithm_combo.setCurrentIndex(win.algorithm_combo.findData(algorithm))
    win.btn_discover.click()
    wait_idle(win)


def listed(win: MainWindow) -> list[str]:
    return win.explorer.case_table.model().dataframe[COL_CASE_ID].astype(str).tolist()


@pytest.fixture
def window(app, dialogs):
    win = MainWindow()
    # Ukuran layar nyata agar "Pas ke layar" tidak jatuh ke batas zoom minimum.
    win.resize(1500, 900)
    win.show()
    QApplication.processEvents()
    yield win
    wait_idle(win)
    win.close()


@pytest.fixture
def sepsis_window(window, monkeypatch) -> MainWindow:
    import_file(window, SEPSIS.resolve(), monkeypatch)
    return window


# ------------------------------------------------------------ impor & filter
def test_import_sepsis_shows_log_and_dynamic_filter_choices(sepsis_window, dialogs) -> None:
    win = sepsis_window
    summary = win.stats["summary"]
    assert (summary["total_cases"], summary["total_events"]) == (1050, 15214)
    assert any(kind == "warning" and "org:resource" in text for kind, _, text in dialogs)

    combo = win.filter_panel.activity_combo
    activities = {combo.itemText(i) for i in range(combo.count())}
    assert len(activities) == 16 and "Admission IC" in activities
    same_resource = win.filter_panel.type_combo.findData("same_resource")
    assert not win.filter_panel.type_combo.model().item(same_resource).isEnabled()
    assert len(listed(win)) == 1050


def test_chained_filter_cases_export_and_reset(sepsis_window, tmp_path, monkeypatch) -> None:
    win = sepsis_window
    apply_from_panel(win, "contains", "Admission IC")
    assert win.stats["summary"]["total_cases"] == 110
    apply_from_panel(win, "ends_with", "Release A")
    summary = win.last_filter_result["summary"]
    assert (summary["matching_cases"], summary["denominator_cases"]) == (43, 1050)
    assert summary["percentage"] == pytest.approx(4.0952)
    assert "4.0952%" in win.status_label.text()

    # Cases mengikuti log aktif; trace dibuka utuh, atribut opsional bisa ditampilkan.
    ids = listed(win)
    assert ids == win.last_filter_result["case_ids"]
    assert win.explorer.log_label.text().endswith(f"Filter: {CHAIN_NAME}")
    win.explorer.open_case(ids[0])
    win.explorer.all_attributes_check.setChecked(True)
    trace = win.explorer.trace_table.model().dataframe
    original = win.state.original_df
    assert len(trace) == int((original[COL_CASE_ID] == ids[0]).sum())
    assert "org:group" in trace.columns

    # Ekspor dari menu Export.
    target = {"path": ""}
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *_a, **_k: (target["path"], "")))
    target["path"] = str(tmp_path / "hasil_filter.csv")
    win.act_export_filter.trigger()
    row = pd.read_csv(tmp_path / "hasil_filter.csv", encoding="utf-8-sig").iloc[0]
    assert row["dataset"] == SEPSIS.name and row["filter"] == CHAIN_NAME
    assert (row["case_lolos"], row["denominator_case"]) == (43, 1050)
    target["path"] = str(tmp_path / "statistik.csv")
    win.act_export_stats.trigger()
    metrics = pd.read_csv(tmp_path / "statistik.csv", encoding="utf-8-sig")
    assert int(metrics.set_index("metrik").loc["Jumlah case", "nilai"]) == 43
    assert (metrics["filter"] == CHAIN_NAME).all()

    win.act_reset.trigger()
    wait_idle(win)
    assert win.stats["summary"]["total_cases"] == 1050 and len(listed(win)) == 1050
    assert win.last_filter_result is None


def test_failed_import_keeps_sepsis_active(sepsis_window, tmp_path, monkeypatch, dialogs) -> None:
    win = sepsis_window
    broken = tmp_path / "rusak.xes"
    broken.write_text("<log><trace><event>BROKEN", encoding="utf-8")
    before = len(dialogs)
    import_file(win, broken, monkeypatch)
    assert any(kind == "critical" and "rusak.xes" in text for kind, _, text in dialogs[before:])
    assert win.stats["summary"]["total_cases"] == 1050 and len(listed(win)) == 1050


# ---------------------------------------------------------------- discovery
@needs_dot
def test_discovery_both_algorithms_shows_net_time_and_parameters(sepsis_window, tmp_path) -> None:
    win = sepsis_window
    discover(win, "alpha")
    assert win.viewer.has_model()
    assert "6 place, 16 transisi (16 visible, 0 silent), 34 arc" in win.viewer.info_label.text()
    status = win.discovery_status.text()
    assert "pengaturan default" in status and "waktu discovery" in status and "PM4Py" in status

    discover(win, "inductive")
    assert "39 place, 50 transisi (16 visible, 34 silent), 116 arc" in win.viewer.info_label.text()
    assert "noise_threshold = 0.0" in win.discovery_status.text()
    fitted = win.viewer.zoom_factor()
    win.viewer.btn_zoom_in.click()
    assert win.viewer.zoom_factor() == pytest.approx(fitted * 1.25)
    win.viewer.btn_fit.click()
    assert win.viewer.zoom_factor() == pytest.approx(fitted)
    for suffix in ("png", "svg"):
        assert win.viewer.export_image(tmp_path / f"inductive.{suffix}").stat().st_size > 1000


@needs_dot
def test_new_filter_and_stale_discovery_leave_no_old_model(sepsis_window) -> None:
    win = sepsis_window
    discover(win, "alpha")
    apply_from_panel(win, "contains", "Admission IC")
    assert win.state.active_model is None and not win.viewer.has_model()

    # Log berubah saat discovery masih berjalan: hasilnya harus dibuang.
    win.algorithm_combo.setCurrentIndex(win.algorithm_combo.findData("inductive"))
    win.btn_discover.click()
    app_state.reset_filters(win.state)
    wait_idle(win)
    assert win.state.active_model is None and not win.viewer.has_model()


@needs_dot
@needs_full
def test_evaluation_both_models_through_gui(sepsis_window) -> None:
    win = sepsis_window
    discover(win, "inductive")
    win.btn_evaluate.click()
    turns = wait_idle(win)
    result = win.state.evaluation
    assert turns > 50  # event loop tetap berjalan: GUI tidak membeku selama evaluasi
    assert result["soundness"] is None
    assert any(error.startswith("soundness") for error in result["errors"])
    assert win.eval_panel.value_text("soundness") == "N/A"
    expected = {"fitness": 1.0, "precision": 0.2576, "generalization": 0.9025, "simplicity": 0.6224}
    for metric, value in expected.items():
        assert result[metric] == pytest.approx(value, abs=1e-4), metric

    discover(win, "alpha")
    assert win.state.evaluation is None and win.eval_panel.value_text("fitness") == "-"
    win.btn_evaluate.click()
    wait_idle(win)
    result = win.state.evaluation
    assert result["soundness"] is False and win.eval_panel.value_text("soundness") == "Not Sound"
    assert "not a worflow net" in win.eval_panel.details.toPlainText()  # ejaan asli PM4Py
    expected = {"fitness": 0.2659, "precision": 0.4426, "generalization": 0.9132, "simplicity": 0.4783}
    for metric, value in expected.items():
        assert result[metric] == pytest.approx(value, abs=1e-4), metric


# ------------------------------------------------------------- BPIC17 lewat GUI
FRAUD = "W_Assess potential fraud"
BPIC_PANEL = {
    "11.7 C": (("contains", "O_Accepted"), {}, 17228, 18.1343, None),
    "11.7 D": (("contains", "O_Refused"), {}, 3720, 16.8775, None),
    "11.7 E": (("ends_with", "O_Cancelled"), {}, 4436, 23.5104, None),
    "11.15": (("repeated", FRAUD), {"min_count": 2, "lifecycle": "complete"}, 13, None, None),
    "11.18": (("same_resource", FRAUD), {"min_count": 2, "lifecycle": "complete"}, 3, None, None),
    "11.22": (("eventually", "O_Cancelled"), {"second": "O_Accepted"}, 902, None, 2.8627),
}


@pytest.mark.skipif(
    os.environ.get("RUN_BPIC17_FULL") != "1" or not BPIC.exists(),
    reason="Set RUN_BPIC17_FULL=1 (dan sediakan BPIC17) untuk uji GUI BPIC17 (~5 menit).",
)
def test_bpic_stage1_answers_through_filter_panel(window, monkeypatch) -> None:
    win = window
    import_file(win, BPIC.resolve(), monkeypatch)
    summary = win.stats["summary"]
    assert (summary["total_cases"], summary["total_events"]) == (31509, 1202267)
    assert summary["mean_cycle_time_days"] == pytest.approx(21.8996, abs=1e-4)

    for name, ((kind, activity), extra, cases, mean_days, percentage) in BPIC_PANEL.items():
        if win.state.filter_specs:
            win.act_reset.trigger()
            wait_idle(win)
        apply_from_panel(win, kind, activity, **extra)
        result = win.last_filter_result["summary"]
        assert result["matching_cases"] == cases, name
        assert win.stats["summary"]["total_cases"] == cases, name
        if mean_days is not None:
            assert result["mean_cycle_time_days"] == pytest.approx(mean_days, abs=1e-4), name
        if percentage is not None:
            assert result["percentage"] == pytest.approx(percentage, abs=1e-4), name
