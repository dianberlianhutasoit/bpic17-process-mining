# File: C:\proyek\bpic17-process-mining\src\main_window.py
"""Jendela utama Tahap 2: aplikasi process mining general-purpose.

Alur: Import -> Statistics -> Filter -> Cases -> Reset -> Discovery -> Evaluation.
MainWindow hanya mengatur input, memanggil modul, dan menampilkan hasil; seluruh
perhitungan ada di modul anggota (filter_engine, overview, discovery, evaluation).

Aturan stale result (docs/stage2_contract.md aturan 6): setiap worker membawa
``revision_id``. Hasil dengan revisi yang sudah berbeda dari ``AppState.revision_id``
dibuang. Aksi yang saling bertabrakan dinonaktifkan selama ada worker berjalan.

GUI Tahap 1 (tab per exercise) dipertahankan di src/stage1_window.py untuk regresi.
"""

from __future__ import annotations

import platform
import shutil
from importlib import metadata
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThread, Qt
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src import app_state, exporter
from src.case_explorer import CaseExplorerWidget
from src.contracts import AppState
from src.data_loader import LoadedEventLog, get_event_local_timestamps, open_xes_file_dialog
from src.discovery import discover_model
from src.evaluation import evaluate_model
from src.evaluation_panel import EvaluationPanel
from src.filter_engine import apply_filter
from src.filter_panel import FilterPanel
from src.overview import build_statistics
from src.petri_net_viewer import PetriNetViewer, render_petri_net
from src.statistics_panel import StatisticsPanel
from src.workers import ImportWorker, TaskWorker

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

ALGORITHMS: tuple[tuple[str, str], ...] = (
    ("Alpha Miner", "alpha"),
    ("Heuristics Miner", "heuristics"),
    ("Inductive Miner", "inductive"),
)
# Di atas ambang ini, ekspor seluruh event case lolos ditanyakan dulu (file bisa ratusan MB).
LARGE_EVENT_EXPORT = 200_000

NO_MODEL_TEXT = "Belum ada model. Jalankan discovery pada log aktif."
NO_EVALUATION_TEXT = "Belum ada evaluasi. Jalankan discovery lalu evaluasi."


def format_dataset_info(loaded: LoadedEventLog) -> str:
    a = loaded.attributes or {}
    lifecycle_values = a.get("lifecycle_values") or []
    lifecycle = f"ada {lifecycle_values}" if loaded.has_lifecycle else "TIDAK ADA"
    resource = (
        f"ada ({a.get('unique_resources', 0)} unik, "
        f"{a.get('missing_resource_events', 0)} event kosong)"
        if loaded.has_resource
        else "TIDAK ADA"
    )
    case_attrs = a.get("case_attributes") or []
    event_attrs = a.get("event_attributes") or []
    lines = [
        f"Nama file     : {loaded.file_name}",
        f"Path aktif    : {loaded.file_path}",
        f"Ukuran        : {loaded.file_size_mb:,.2f} MB",
        f"Status impor  : {loaded.status}",
        f"Waktu muat    : {loaded.load_time_seconds:.2f} detik",
        f"Total case    : {loaded.total_cases:,}",
        f"Total event   : {loaded.total_events:,}",
        f"Lifecycle     : {lifecycle}",
        f"Resource      : {resource}",
        "",
        f"Atribut case  ({len(case_attrs)}): {', '.join(case_attrs)}",
        f"Atribut event ({len(event_attrs)}): {', '.join(event_attrs)}",
        "",
        "Peringatan    : " + ("(tidak ada)" if not loaded.warnings else ""),
    ]
    lines += [f"  - {w}" for w in loaded.warnings]
    return "\n".join(lines)


def build_about_text() -> str:
    lines = [
        "Process Mining Analyzer - Proyek Tahap 2 (Discovery dan Evaluasi Model)",
        "Menjalankan Alpha Miner dan Inductive Miner dengan PM4Py pada log XES apa pun.",
        "",
        f"Python : {platform.python_version()} ({platform.platform()})",
    ]
    for pkg in ("pm4py", "pandas", "numpy", "PySide6", "graphviz", "matplotlib", "lxml"):
        try:
            version = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            version = "tidak terpasang"
        lines.append(f"{pkg:<9}: {version}")
    dot = shutil.which("dot")
    lines.append(f"Graphviz 'dot': {dot if dot else 'tidak ditemukan (Petri net tidak bisa digambar)'}")
    return "\n".join(lines)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Process Mining Analyzer - Tahap 2")
        self.resize(1400, 860)

        self.state = AppState()
        self.loaded: LoadedEventLog | None = None
        self.stats: dict[str, Any] | None = None
        self.last_filter_result: dict[str, Any] | None = None
        self.last_filter_chain: list[dict[str, Any]] = []
        self._pending_spec: dict[str, Any] | None = None
        self._status_note = ""
        self._threads: list[QThread] = []
        self._tasks: set[str] = set()
        self._loading = False

        self._build_panels()
        self._build_toolbar()
        self._build_tabs()
        self._build_filter_dock()
        self._build_statusbar()
        self._update_enabled_state()

    # ------------------------------------------------------------------ UI
    def _build_panels(self) -> None:
        self.filter_panel = FilterPanel()
        self.stats_panel = StatisticsPanel()
        self.explorer = CaseExplorerWidget()
        self.viewer = PetriNetViewer()
        self.eval_panel = EvaluationPanel()

        self.filter_panel.apply_requested.connect(self.on_apply_filter)
        self.filter_panel.reset_requested.connect(self.on_reset_filters)
        self.stats_panel.open_case_requested.connect(self.open_case_in_explorer)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Utama")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self.act_import = QAction("Import", self)
        self.act_import.setShortcut("Ctrl+O")
        self.act_import.triggered.connect(self.on_import)

        self.act_reset = QAction("Reset filter", self)
        self.act_reset.triggered.connect(self.on_reset_filters)

        self.act_export_stats = QAction("Ekspor statistik log aktif (CSV)...", self)
        self.act_export_stats.triggered.connect(self.on_export_statistics)
        self.act_export_filter = QAction("Ekspor hasil filter terakhir (CSV)...", self)
        self.act_export_filter.triggered.connect(self.on_export_filter)
        self.act_export_xes = QAction("Ekspor log aktif (XES)...", self)
        self.act_export_xes.triggered.connect(self.on_export_xes)
        export_menu = QMenu(self)
        export_menu.addAction(self.act_export_stats)
        export_menu.addAction(self.act_export_filter)
        export_menu.addAction(self.act_export_xes)
        self.btn_export = QToolButton()
        self.btn_export.setText("Export")
        self.btn_export.setMenu(export_menu)
        self.btn_export.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)

        self.act_info = QAction("Info dataset && versi", self)
        self.act_info.triggered.connect(self.on_show_info)

        # Tombol "Filter" milik dock (tampil/sembunyikan panel filter) ditambahkan di _build_filter_dock.
        toolbar.addAction(self.act_import)
        self._toolbar = toolbar
        toolbar.addAction(self.act_reset)
        toolbar.addWidget(self.btn_export)
        toolbar.addAction(self.act_info)

    def _build_filter_dock(self) -> None:
        self.filter_dock = QDockWidget("Filter", self)
        self.filter_dock.setWidget(self.filter_panel)
        self.filter_dock.setMinimumWidth(320)
        self.filter_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.filter_dock)
        toggle = self.filter_dock.toggleViewAction()
        toggle.setText("Filter")
        self._toolbar.insertAction(self.act_reset, toggle)

    def _build_statusbar(self) -> None:
        self.status_label = QLabel("Siap. Impor file XES untuk memulai.")
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(280)
        self.progress.hide()
        self.statusBar().addWidget(self.status_label, 1)
        self.statusBar().addPermanentWidget(self.progress)

    def _build_tabs(self) -> None:
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self.tabs.addTab(self.stats_panel, "Statistics")
        self.tabs.addTab(self.explorer, "Cases")
        self.tabs.addTab(self._build_discovery_tab(), "Discovery")
        self.tabs.addTab(self._build_evaluation_tab(), "Evaluation")

    def _build_discovery_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.algorithm_combo = QComboBox()
        for label, key in ALGORITHMS:
            self.algorithm_combo.addItem(label, key)
        self.noise_spin = QDoubleSpinBox()
        self.noise_spin.setRange(0.0, 1.0)
        self.noise_spin.setSingleStep(0.05)
        self.noise_spin.setDecimals(2)
        self.noise_spin.setValue(0.0)
        self.noise_spin.setToolTip("Hanya untuk Inductive Miner. Baseline = 0.0.")
        self.btn_discover = QPushButton("Jalankan discovery")
        self.discovery_status = QLabel(NO_MODEL_TEXT)
        self.discovery_status.setWordWrap(True)
        self.discovery_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        row = QHBoxLayout()
        row.addWidget(QLabel("Algoritma:"))
        row.addWidget(self.algorithm_combo)
        row.addWidget(QLabel("noise_threshold:"))
        row.addWidget(self.noise_spin)
        row.addWidget(self.btn_discover)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(self.discovery_status)
        layout.addWidget(self.viewer, 1)

        self.btn_discover.clicked.connect(self.on_run_discovery)
        self.algorithm_combo.currentIndexChanged.connect(self._update_enabled_state)
        return tab

    def _build_evaluation_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.btn_evaluate = QPushButton("Evaluasi ketiga algoritma")
        self.eval_status = QLabel(NO_EVALUATION_TEXT)
        self.eval_status.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(self.btn_evaluate)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(self.eval_status)
        layout.addWidget(self.eval_panel, 1)
        self.btn_evaluate.clicked.connect(self.on_run_evaluation)
        return tab

    # ------------------------------------------------------------ enable/disable
    def _busy(self) -> bool:
        return self._loading or bool(self._tasks)

    def _update_enabled_state(self, *_args) -> None:
        busy = self._busy()
        has_log = self.state.active_df is not None
        self.act_import.setEnabled(not busy)
        self.act_reset.setEnabled(not busy and bool(self.state.filter_specs))
        self.act_export_stats.setEnabled(not busy and self.stats is not None)
        self.act_export_filter.setEnabled(not busy and self.last_filter_result is not None)
        self.act_export_xes.setEnabled(not busy and self.state.active_df is not None)
        self.filter_panel.set_busy(busy)
        self.btn_discover.setEnabled(not busy and has_log)
        self.algorithm_combo.setEnabled(not busy)
        inductive = self.algorithm_combo.currentData() == "inductive"
        self.noise_spin.setEnabled(not busy and inductive)
        from src import evaluation as evaluation_module
        can_compare = callable(getattr(evaluation_module, "compare_models", None))
        self.btn_evaluate.setEnabled(
            not busy and (has_log if can_compare else self.state.active_model is not None)
        )

    # ------------------------------------------------------------------ worker
    def _start_worker(self, worker: QThread) -> None:
        worker.finished.connect(self._on_thread_finished)
        self._threads.append(worker)
        worker.start()

    def _on_thread_finished(self) -> None:
        sender = self.sender()
        if sender in self._threads:
            self._threads.remove(sender)
        if sender is not None:
            sender.deleteLater()

    def _run_task(self, kind: str, func, status: str) -> None:
        worker = TaskWorker(kind, self.state.revision_id, func, self)
        worker.succeeded.connect(self._on_task_done)
        worker.failed.connect(self._on_task_failed)
        self._tasks.add(kind)
        self.progress.setRange(0, 0)  # indikator "sibuk"
        self.progress.show()
        self.status_label.setText(status)
        self._start_worker(worker)
        self._update_enabled_state()

    def _finish_if_idle(self) -> None:
        if not self._busy():
            self.progress.hide()
            self.progress.setRange(0, 100)
        self._update_enabled_state()

    def _on_task_done(self, kind: str, revision_id: int, result: Any) -> None:
        self._tasks.discard(kind)
        if not app_state.is_current(self.state, revision_id):
            self._finish_if_idle()  # hasil usang (log berubah saat worker berjalan): dibuang
            return
        handlers = {
            "statistics": self._handle_statistics,
            "filter": self._handle_filter,
            "discovery": self._handle_discovery,
            "render": self._handle_render,
            "evaluation": self._handle_evaluation,
        }
        handlers[kind](revision_id, result)
        self._finish_if_idle()

    def _on_task_failed(self, kind: str, revision_id: int, message: str) -> None:
        self._tasks.discard(kind)
        if not app_state.is_current(self.state, revision_id):
            self._finish_if_idle()
            return
        if kind == "statistics":
            self.status_label.setText("Gagal menghitung statistik log aktif.")
            QMessageBox.critical(self, "Statistik gagal", message)
        elif kind == "filter":
            self._pending_spec = None
            self.status_label.setText("Filter gagal. Log aktif tidak berubah.")
            QMessageBox.critical(self, "Filter gagal", message)
        elif kind == "discovery":
            self.discovery_status.setText(f"Discovery gagal. {message}")
            self.status_label.setText("Discovery gagal.")
            QMessageBox.critical(self, "Discovery gagal", message)
        elif kind == "render":
            self.viewer.show_error(message)
            self.status_label.setText("Petri net gagal digambar.")
        elif kind == "evaluation":
            self.eval_panel.clear()
            self.eval_status.setText(f"Evaluasi gagal. {message}")
            self.status_label.setText("Evaluasi gagal.")
            QMessageBox.critical(self, "Evaluasi gagal", message)
        self._finish_if_idle()

    # ------------------------------------------------------------------ impor
    def on_import(self) -> None:
        if self._busy():
            QMessageBox.information(self, "Sedang bekerja", "Tunggu proses yang berjalan selesai dulu.")
            return
        path = open_xes_file_dialog(self, initial_dir=DATA_DIR if DATA_DIR.exists() else None)
        if not path:
            return
        self._loading = True
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.show()
        self.status_label.setText(f"Memuat {Path(path).name}...")
        worker = ImportWorker(path, self)
        worker.progress.connect(self._on_load_progress)
        worker.succeeded.connect(self._on_imported)
        worker.failed.connect(self._on_import_failed)
        self._start_worker(worker)
        self._update_enabled_state()

    def _on_load_progress(self, message: str, percent: int) -> None:
        self.status_label.setText(message)
        self.progress.setValue(percent)

    def _on_imported(self, loaded: LoadedEventLog) -> None:
        self._loading = False
        self.loaded = loaded
        self.stats = None
        self.last_filter_result = None
        self.last_filter_chain = []
        self._pending_spec = None
        self._status_note = ""
        self._clear_all_views()
        app_state.set_log(self.state, loaded.dataframe)
        self.tabs.setCurrentWidget(self.stats_panel)
        self._start_statistics()
        if loaded.warnings:
            QMessageBox.warning(self, "Peringatan impor", "\n".join(loaded.warnings))

    def _on_import_failed(self, message: str) -> None:
        self._loading = False
        self.status_label.setText("Gagal memuat file XES. Log yang aktif sebelumnya tidak berubah.")
        self._finish_if_idle()
        QMessageBox.critical(self, "Gagal memuat XES", message)

    # --------------------------------------------------------------- tampilan
    def _clear_model_views(self) -> None:
        """Hapus model, evaluasi, dan gambarnya (log aktif berubah)."""
        self.state.active_model = None
        self.state.evaluation = None
        self.viewer.clear()
        self.eval_panel.clear()
        self.discovery_status.setText(NO_MODEL_TEXT)
        self.eval_status.setText(NO_EVALUATION_TEXT)

    def _clear_all_views(self) -> None:
        self._clear_model_views()
        self.stats_panel.clear()
        self.filter_panel.clear()
        self.explorer.clear()

    def _dataset_name(self) -> str:
        return self.loaded.file_name if self.loaded is not None else "-"

    # ------------------------------------------------------------- statistik
    def _start_statistics(self) -> None:
        df = self.state.active_df
        if df is None:
            return
        def compute():
            from src import overview

            stats_result = build_statistics(df)
            ranking = (stats_result.get("summary") or {}).get("variants")
            if ranking is None:
                variant_fn = getattr(overview, "compute_variants", None)
                ranking = variant_fn(df) if callable(variant_fn) else None
            local_date_bounds = None
            if stats_result["summary"].get("has_timezone_offset") and not df.empty:
                local = get_event_local_timestamps(df)
                local_date_bounds = (local.min(), local.max())
            return {"statistics": stats_result, "variants": ranking, "local_date_bounds": local_date_bounds}

        self._run_task("statistics", compute, "Menghitung statistik log aktif...")

    def _handle_statistics(self, revision_id: int, stats: dict[str, Any]) -> None:
        local_date_bounds = None
        if "statistics" in stats and "variants" in stats:
            ranking = stats["variants"]
            local_date_bounds = stats.get("local_date_bounds")
            stats = stats["statistics"]
        else:
            # Backward compatibility for direct handler calls and older worker results.
            from src import overview

            variant_fn = getattr(overview, "compute_variants", None)
            ranking = variant_fn(self.state.active_df) if callable(variant_fn) and self.state.active_df is not None else None
        self.stats = stats
        chain = self.state.filter_specs
        description = exporter.describe_filters(chain)
        self.stats_panel.set_statistics(
            stats,
            dataset_name=self._dataset_name(),
            filter_description=description if chain else None,
        )
        self.stats_panel.set_variants(ranking)
        self.filter_panel.set_log(stats, local_date_bounds=local_date_bounds)
        self.filter_panel.set_active_filter(description, len(chain))
        self.explorer.set_log(self.state.active_df, f"Filter: {description}" if chain else None)
        summary = stats["summary"]
        base = f"Log aktif: {summary['total_cases']:,} case, {summary['total_events']:,} event."
        self.status_label.setText(f"{self._status_note}  |  {base}" if self._status_note else base)

    # ---------------------------------------------------------------- filter
    def on_apply_filter(self, spec: dict[str, Any]) -> None:
        if self._busy() or self.state.active_df is None:
            return
        df = self.state.active_df
        original = app_state.original_case_count(self.state)
        self._pending_spec = dict(spec)
        self._run_task(
            "filter",
            lambda: apply_filter(df, spec, original_case_count=original),
            f"Menerapkan filter {exporter.describe_filter(spec)}...",
        )

    def _handle_filter(self, revision_id: int, result: dict[str, Any]) -> None:
        spec = self._pending_spec or {}
        self._pending_spec = None
        summary = result["summary"]
        if summary["matching_cases"] == 0:
            # Hasil kosong valid (bukan error), tetapi log kosong tidak bisa dianalisis lebih lanjut.
            text = f"Filter {exporter.describe_filter(spec)}: tidak ada case yang lolos."
            self.filter_panel.set_result_summary(summary, note="log aktif tidak diubah")
            self.status_label.setText(f"{text} Log aktif tidak diubah.")
            QMessageBox.information(self, "Tidak ada case", f"{text}\nLog aktif tidak diubah.")
            return
        if not app_state.apply_filter_result(self.state, revision_id, spec, result["filtered_df"]):
            return
        self.last_filter_result = result
        self.last_filter_chain = [dict(item) for item in self.state.filter_specs]
        self._clear_model_views()
        self.filter_panel.set_result_summary(summary)
        # Kalimat pertama tetap sama seperti sebelumnya; ditambah persentase terhadap input
        # filter (soal yang menanyakan persentase dalam kelompok hasil) dan event yang dibuang.
        self._status_note = (
            f"{summary['matching_cases']:,} case lolos dari {summary['denominator_cases']:,} "
            f"case log asal ({summary['percentage']:.4f}%)  |  "
            f"dari {summary['input_cases']:,} case input filter: {summary['percentage_of_input']:.4f}%"
        )
        removed = int(summary.get("removed_events", 0) or 0)
        if removed:
            self._status_note += f"  |  {removed:,} event dibuang"
        self._start_statistics()

    def on_reset_filters(self) -> None:
        if self._busy() or not self.state.filter_specs:
            return
        app_state.reset_filters(self.state)
        self.last_filter_result = None
        self.last_filter_chain = []
        self._clear_model_views()
        self.filter_panel.set_result_summary(None)
        self._status_note = "Filter direset ke log asli"
        self._start_statistics()

    # ------------------------------------------------------------- discovery
    def on_run_discovery(self) -> None:
        if self._busy() or self.state.active_df is None:
            return
        algorithm = self.algorithm_combo.currentData()
        label = self.algorithm_combo.currentText()
        noise = float(self.noise_spin.value())
        df = self.state.active_df
        self._clear_model_views()  # model lama tidak boleh tampak seperti hasil baru
        self._run_task(
            "discovery",
            lambda: discover_model(df, algorithm, noise),
            f"Discovery {label}... (log besar bisa butuh beberapa menit)",
        )

    def _handle_discovery(self, revision_id: int, model: dict[str, Any]) -> None:
        if not app_state.set_model(self.state, revision_id, model):
            return
        meta = model["metadata"]
        params = meta.get("parameter") or {}
        param_text = ", ".join(f"{k} = {v}" for k, v in params.items()) or "pengaturan default"
        self.discovery_status.setText(
            f"{self.algorithm_combo.currentText()} | parameter: {param_text} | "
            f"{meta['case_count']:,} case, {meta['event_count']:,} event | "
            f"waktu discovery: {meta['discovery_seconds']:.3f} detik | PM4Py {meta['pm4py_version']}"
        )
        self._run_task("render", lambda: render_petri_net(model, "svg"), "Menggambar Petri net...")

    def _handle_render(self, revision_id: int, svg: bytes) -> None:
        model = self.state.active_model
        if model is None:
            return
        self.viewer.set_rendered(model, svg)
        self.status_label.setText("Model siap. Petri net ditampilkan.")

    # ------------------------------------------------------------- evaluasi
    def on_run_evaluation(self) -> None:
        if self._busy() or self.state.active_df is None:
            return
        from src import evaluation as evaluation_module

        df = self.state.active_df
        compare_fn = getattr(evaluation_module, "compare_models", None)
        if callable(compare_fn):
            models = dict(self.state.models_by_algorithm)
            displayed = self.state.active_model
            if displayed is not None:
                models[displayed["metadata"]["algorithm"]] = displayed
            noise = float(self.noise_spin.value())

            def compare():
                for _, algorithm in ALGORITHMS:
                    if algorithm not in models:
                        models[algorithm] = discover_model(df, algorithm, noise)
                return compare_fn(df, models=models)

            self.state.evaluation = None
            self.state.evaluations_by_algorithm.clear()
            self.state.evaluation_comparison = None
            self.eval_panel.clear()
            self.eval_status.setText("Sedang mengevaluasi tiga algoritma...")
            self._run_task(
                "evaluation",
                compare,
                "Membandingkan evaluasi Alpha, Heuristics, dan Inductive...",
            )
            return
        if self.state.active_model is None:
            QMessageBox.information(
                self, "Evaluasi belum tersedia",
                "Fungsi perbandingan tiga algoritma dari modul Tio belum terintegrasi.",
            )
            return
        model = self.state.active_model
        self.state.evaluation = None
        self.eval_panel.clear()
        self.eval_status.setText("Sedang mengevaluasi...")
        self._run_task(
            "evaluation",
            lambda: evaluate_model(df, model),
            "Mengevaluasi model... (pemeriksaan soundness dibatasi 60 detik)",
        )

    def _handle_evaluation(self, revision_id: int, result: dict[str, Any]) -> None:
        if "algorithms" in result and "table" in result and "details" in result:
            if not app_state.set_evaluation_comparison(self.state, revision_id, result):
                return
            self.eval_panel.set_comparison(result)
            self.eval_status.setText("Evaluasi Alpha, Heuristics, dan Inductive selesai.")
            self.status_label.setText("Perbandingan evaluasi selesai.")
            return
        if not app_state.set_evaluation(self.state, revision_id, result):
            return
        self.eval_panel.set_evaluation(result)
        errors = result.get("errors") or []
        suffix = f" {len(errors)} pemeriksaan gagal (N/A)." if errors else ""
        self.eval_status.setText(f"Evaluasi {self.algorithm_combo.currentText()} selesai.{suffix}")
        self.status_label.setText("Evaluasi selesai.")

    # ---------------------------------------------------------- case explorer
    def open_case_in_explorer(self, case_id: str) -> None:
        self.tabs.setCurrentWidget(self.explorer)
        self.explorer.open_case(case_id)

    # ----------------------------------------------------------------- export
    def on_export_statistics(self) -> None:
        if self.stats is None:
            QMessageBox.information(self, "Belum ada statistik", "Impor file XES dulu.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Simpan statistik CSV", str(Path.home() / "statistik_log.csv"), "CSV (*.csv)"
        )
        if not path:
            return
        try:
            written = exporter.export_statistics_csv(
                self.stats,
                path,
                dataset=self._dataset_name(),
                filters=self.state.filter_specs,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Ekspor gagal", f"{type(exc).__name__}: {exc}")
            return
        self.status_label.setText("Diekspor: " + ", ".join(written))

    def on_export_xes(self) -> None:
        """Ekspor seluruh event pada log aktif melalui fungsi Shakila."""
        if self.state.active_df is None:
            QMessageBox.information(self, "Belum ada log", "Impor file XES terlebih dahulu.")
            return
        export_xes = getattr(exporter, "export_xes", None)
        if not callable(export_xes):
            QMessageBox.information(
                self, "Ekspor XES belum tersedia",
                "Fungsi export_xes dari modul Shakila belum terintegrasi.",
            )
            return
        default = Path.home() / f"{Path(self._dataset_name()).stem}_aktif.xes"
        path, _ = QFileDialog.getSaveFileName(
            self, "Ekspor log aktif sebagai XES", str(default), "XES (*.xes *.xes.gz)"
        )
        if not path:
            return
        try:
            written = export_xes(self.state.active_df, path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Ekspor XES gagal", f"{type(exc).__name__}: {exc}")
            return
        self.status_label.setText(f"Log aktif diekspor: {written}")

    def on_export_filter(self) -> None:
        result = self.last_filter_result
        if result is None:
            QMessageBox.information(self, "Belum ada hasil filter", "Terapkan filter dulu.")
            return
        include_events = True
        events = int(result["summary"]["filtered_events"])
        if events > LARGE_EVENT_EXPORT:
            answer = QMessageBox.question(
                self,
                "Ekspor seluruh event?",
                f"Hasil filter memuat {events:,} event. File event penuh bisa sangat besar "
                "(ratusan MB). Sertakan seluruh event dari case yang lolos?\n\n"
                "Pilih No untuk hanya menulis ringkasan, daftar case, dan evidence.",
            )
            include_events = answer == QMessageBox.StandardButton.Yes
        path, _ = QFileDialog.getSaveFileName(
            self, "Simpan hasil filter CSV", str(Path.home() / "hasil_filter.csv"), "CSV (*.csv)"
        )
        if not path:
            return
        try:
            written = exporter.export_filter_result_csv(
                result,
                path,
                dataset=self._dataset_name(),
                filters=self.last_filter_chain,
                include_events=include_events,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Ekspor gagal", f"{type(exc).__name__}: {exc}")
            return
        self.status_label.setText("Diekspor: " + ", ".join(written))

    # ------------------------------------------------------------------- info
    def on_show_info(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Info dataset dan versi")
        dialog.resize(860, 620)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setFont(QFont("Consolas", 10))
        body = (
            format_dataset_info(self.loaded)
            if self.loaded is not None
            else "Belum ada dataset yang diimpor."
        )
        text.setPlainText(body + "\n\n" + build_about_text())
        layout = QVBoxLayout(dialog)
        layout.addWidget(text)
        dialog.exec()

    # ------------------------------------------------------------------ close
    def closeEvent(self, event) -> None:  # noqa: N802 (nama Qt)
        if any(t.isRunning() for t in self._threads):
            QMessageBox.information(
                self, "Masih berjalan", "Tunggu proses yang berjalan selesai sebelum menutup aplikasi."
            )
            event.ignore()
            return
        event.accept()
