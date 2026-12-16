"""Panel Statistics (Tahap 2 — F08 & Statistik Dinamis General-Purpose).

Menampilkan ringkasan log aktif, statistik per aktivitas, statistik per resource
(bila ``org:resource`` tersedia), serta tabel durasi per case dengan pencarian.

Panel ini TIDAK melakukan perhitungan domain. Seluruh angka diambil dari hasil
``build_statistics(active_df)``.

Kontrak publik untuk MainWindow (Kak Nata):
    panel = StatisticsPanel()
    panel.set_statistics(stats_result)   # atau dengan konteks opsional dataset/filter
    panel.clear()                        # saat belum ada log atau sebelum reload
    panel.open_case_requested.connect(on_open_case)  # opsional: klik 2x baris case
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pandas as pd
from PySide6.QtCore import QModelIndex, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from src.constants import COL_CASE_ID
from src.overview import (
    ACTIVITY_STATS_COLUMNS,
    RESOURCE_STATS_COLUMNS,
    STAGE2_PER_CASE_COLUMNS,
    filter_case_durations,
)
from src.table_model import make_table, show_dataframe

NOT_AVAILABLE: str = "N/A"
PLACEHOLDER_STATUS: str = (
    "Belum ada data statistik. Impor berkas XES terlebih dahulu."
)

SUMMARY_METRIC_ROWS: tuple[tuple[str, str, str], ...] = (
    ("total_cases", "Jumlah case", "case"),
    ("total_events", "Jumlah event", "event"),
    ("unique_activities", "Aktivitas unik", "aktivitas"),
    ("unique_resources", "Resource unik", "resource"),
    ("start_timestamp", "Event pertama (UTC)", "timestamp"),
    ("end_timestamp", "Event terakhir (UTC)", "timestamp"),
    ("log_span_days", "Rentang waktu log", "hari"),
    ("mean_cycle_time_days", "Mean cycle time", "hari"),
    ("median_cycle_time_days", "Median cycle time", "hari"),
    ("min_cycle_time_days", "Min cycle time", "hari"),
    ("max_cycle_time_days", "Max cycle time", "hari"),
    ("std_cycle_time_days", "Std dev cycle time", "hari"),
    ("mean_events_per_case", "Rata-rata event per case", "event/case"),
)


def _format_summary_metric(value: Any) -> str:
    """Format scalar summary values consistently; ``None`` always becomes ``N/A``."""
    if value is None:
        return NOT_AVAILABLE
    try:
        if not isinstance(value, str) and pd.isna(value):
            return NOT_AVAILABLE
    except (TypeError, ValueError):
        pass
    if isinstance(value, bool):
        return "Ya" if value else "Tidak"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def _build_summary_display_df(summary: Mapping[str, Any]) -> pd.DataFrame:
    """Build the 3-column metrics table shown in the left pane of StatisticsPanel."""
    rows: list[dict[str, str]] = []
    for key, label, unit in SUMMARY_METRIC_ROWS:
        if key not in summary:
            continue
        rows.append(
            {
                "metrik": label,
                "nilai": _format_summary_metric(summary.get(key)),
                "satuan": unit,
            }
        )

    if "has_lifecycle" in summary:
        transitions = summary.get("lifecycle_transitions") or []
        lc_value = (
            f"Ada ({', '.join(str(t) for t in transitions)})"
            if summary.get("has_lifecycle") and transitions
            else ("Ada (kosong)" if summary.get("has_lifecycle") else "Tidak tersedia")
        )
        rows.append({"metrik": "Atribut lifecycle", "nilai": lc_value, "satuan": "-"})

    if "has_resource" in summary:
        if summary.get("has_resource"):
            missing_res = int(summary.get("missing_resource_events") or 0)
            res_status = (
                f"Ada ({missing_res:,} kosong)" if missing_res > 0 else "Ada"
            )
        else:
            res_status = "Tidak tersedia"
        rows.append({"metrik": "Atribut resource", "nilai": res_status, "satuan": "-"})

    return pd.DataFrame(rows, columns=["metrik", "nilai", "satuan"])


class StatisticsPanel(QWidget):
    """Widget tab Statistics general-purpose untuk log XES apa pun."""

    open_case_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._per_case_df: pd.DataFrame = pd.DataFrame(columns=STAGE2_PER_CASE_COLUMNS)

        self.title_label = QLabel("<h2>Statistics</h2>")
        self.status_label = QLabel(PLACEHOLDER_STATUS)
        self.status_label.setWordWrap(True)

        self.metrics_label = QLabel("<b>Ringkasan Log</b>")
        self.activities_label = QLabel("<b>Statistik Aktivitas</b>")
        self.resources_label = QLabel("<b>Statistik Resource</b>")
        self.per_case_label = QLabel("<b>Durasi per Case</b>")
        self.variants_label = QLabel("<b>Variant</b>")

        self.metrics_table = make_table()
        self.activities_table = make_table()
        self.resources_table = make_table()
        self.per_case_table = make_table()
        self.variants_table = make_table()

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(
            "Cari Case ID pada log aktif (klik dua kali baris untuk buka di Cases)..."
        )
        self.search_edit.setClearButtonEnabled(True)

        self._build_layout()
        self.search_edit.textChanged.connect(self._refresh_per_case_table)
        self.per_case_table.doubleClicked.connect(self._on_per_case_double_clicked)
        self.clear()

    def _build_layout(self) -> None:
        top_splitter = QSplitter(Qt.Orientation.Horizontal)
        for idx, (header_label, table, stretch) in enumerate(
            (
                (self.metrics_label, self.metrics_table, 3),
                (self.activities_label, self.activities_table, 4),
                (self.resources_label, self.resources_table, 3),
                (self.variants_label, self.variants_table, 3),
            )
        ):
            pane = QWidget()
            pane_layout = QVBoxLayout(pane)
            pane_layout.setContentsMargins(0, 0, 0, 0)
            pane_layout.addWidget(header_label)
            pane_layout.addWidget(table, 1)
            top_splitter.addWidget(pane)
            top_splitter.setStretchFactor(idx, stretch)
        top_splitter.setSizes([350, 450, 350, 350])

        bottom_pane = QWidget()
        bottom_layout = QVBoxLayout(bottom_pane)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        search_row = QHBoxLayout()
        search_row.addWidget(self.per_case_label)
        search_row.addWidget(self.search_edit, 1)
        bottom_layout.addLayout(search_row)
        bottom_layout.addWidget(self.per_case_table, 1)

        main_splitter = QSplitter(Qt.Orientation.Vertical)
        main_splitter.addWidget(top_splitter)
        main_splitter.addWidget(bottom_pane)
        main_splitter.setSizes([380, 360])

        root = QVBoxLayout(self)
        root.addWidget(self.title_label)
        root.addWidget(self.status_label)
        root.addWidget(main_splitter, 1)

    def clear(self) -> None:
        """Bersihkan seluruh tampilan statistik agar tidak menyisakan hasil lama."""
        self._per_case_df = pd.DataFrame(columns=STAGE2_PER_CASE_COLUMNS)
        self.status_label.setText(PLACEHOLDER_STATUS)
        self.metrics_label.setText("<b>Ringkasan Log</b>")
        self.activities_label.setText("<b>Statistik Aktivitas</b>")
        self.resources_label.setText("<b>Statistik Resource</b>")
        self.per_case_label.setText("<b>Durasi per Case</b>")
        self.variants_label.setText("<b>Variant</b> (belum dihitung)")

        with QSignalBlocker(self.search_edit):
            self.search_edit.clear()

        show_dataframe(
            self.metrics_table,
            pd.DataFrame(columns=["metrik", "nilai", "satuan"]),
        )
        show_dataframe(
            self.activities_table,
            pd.DataFrame(columns=ACTIVITY_STATS_COLUMNS),
        )
        show_dataframe(
            self.resources_table,
            pd.DataFrame(columns=RESOURCE_STATS_COLUMNS),
        )
        show_dataframe(
            self.per_case_table,
            pd.DataFrame(columns=STAGE2_PER_CASE_COLUMNS),
        )
        show_dataframe(
            self.variants_table,
            pd.DataFrame(columns=["peringkat", "variant", "jumlah_case", "persentase", "case_ids"]),
        )

    def set_variants(self, ranking: Mapping[str, Any] | pd.DataFrame | None) -> None:
        """Tampilkan ranking variant dari fungsi statistik bersama Husein."""
        if ranking is None:
            self.variants_label.setText("<b>Variant</b> (fungsi bersama belum tersedia)")
            return
        if isinstance(ranking, pd.DataFrame):
            frame = ranking.copy()
            rename = {
                "rank": "peringkat",
                "variant_label": "variant",
                "case_count": "jumlah_case",
                "case_percentage": "persentase",
                "case_ids": "case_ids",
            }
            frame = frame.rename(columns=rename)
            if "variant" not in frame.columns and "variant_tuple" in frame.columns:
                frame["variant"] = frame["variant_tuple"].map(
                    lambda value: " → ".join(map(str, value))
                )
            if "peringkat" not in frame.columns:
                frame.insert(0, "peringkat", range(1, len(frame) + 1))
            if "case_ids" not in frame.columns:
                frame["case_ids"] = ""
            columns = ["peringkat", "variant", "jumlah_case", "persentase", "case_ids"]
            for column in columns:
                if column not in frame.columns:
                    frame[column] = None
            frame = frame[columns]
            show_dataframe(self.variants_table, frame)
            total = int(frame["jumlah_case"].fillna(0).sum())
            self.variants_label.setText(
                f"<b>Variant</b> ({len(frame):,} variant, {total:,} case)"
            )
            return
        variants = list(ranking.get("variants") or [])
        total = sum(len(item.get("case_ids") or []) for item in variants)
        rows = []
        for rank, item in enumerate(variants, 1):
            case_ids = [str(case_id) for case_id in item.get("case_ids", [])]
            count = len(case_ids)
            rows.append({
                "peringkat": rank,
                "variant": " → ".join(str(activity) for activity in item.get("variant", ())),
                "jumlah_case": count,
                "persentase": round(count / total * 100, 4) if total else 0.0,
                "case_ids": ", ".join(case_ids),
            })
        show_dataframe(self.variants_table, pd.DataFrame(
            rows, columns=["peringkat", "variant", "jumlah_case", "persentase", "case_ids"]
        ))
        self.variants_label.setText(f"<b>Variant</b> ({len(rows):,} variant, {total:,} case)")

    def set_statistics(
        self,
        result: Mapping[str, Any] | None,
        *,
        dataset_name: str | None = None,
        filter_description: str | None = None,
    ) -> None:
        """Tampilkan hasil ``build_statistics(active_df)`` pada panel.

        Parameters
        ----------
        result : Mapping[str, Any] | None
            Dictionary keluaran ``build_statistics`` (atau ``None`` untuk mengosongkan).
        dataset_name : str | None, optional
            Nama berkas dataset aktif bila ingin ditampilkan pada baris status.
        filter_description : str | None, optional
            Deskripsi filter aktif (mis. hasil ``exporter.describe_filters``).
        """
        self.clear()
        if result is None:
            return

        summary = result.get("summary")
        if not isinstance(summary, Mapping):
            raise ValueError("Hasil statistik harus memuat dictionary 'summary'.")

        activities = result.get("activities")
        if activities is None:
            activities = summary.get("activity_frequencies")
        activities_df = (
            activities.copy()
            if isinstance(activities, pd.DataFrame)
            else pd.DataFrame(columns=ACTIVITY_STATS_COLUMNS)
        )

        resources = result.get("resources")
        resources_df = (
            resources.copy()
            if isinstance(resources, pd.DataFrame)
            else pd.DataFrame(columns=RESOURCE_STATS_COLUMNS)
        )

        per_case = result.get("per_case")
        self._per_case_df = (
            per_case.copy()
            if isinstance(per_case, pd.DataFrame)
            else pd.DataFrame(columns=STAGE2_PER_CASE_COLUMNS)
        )

        # 1. Populate tables
        show_dataframe(self.metrics_table, _build_summary_display_df(summary))
        show_dataframe(self.activities_table, activities_df)
        show_dataframe(self.resources_table, resources_df)

        # 2. Update section headers dynamically
        total_cases = int(summary.get("total_cases") or 0)
        total_events = int(summary.get("total_events") or 0)
        unique_acts = int(summary.get("unique_activities") or len(activities_df))
        has_resource = bool(
            summary.get("has_resource", summary.get("unique_resources") is not None)
        )
        unique_res = summary.get("unique_resources")

        self.activities_label.setText(
            f"<b>Statistik Aktivitas</b> ({unique_acts:,} aktivitas)"
        )
        if has_resource:
            res_count = int(unique_res or 0)
            self.resources_label.setText(
                f"<b>Statistik Resource</b> ({res_count:,} resource valid)"
            )
        else:
            self.resources_label.setText(
                "<b>Statistik Resource</b> (atribut org:resource tidak tersedia)"
            )

        # 3. Build headline status banner
        active_file = dataset_name or summary.get("file_name")
        context_parts: list[str] = []
        if active_file:
            context_parts.append(f"Dataset: {active_file}")
        if filter_description:
            context_parts.append(f"Filter: {filter_description}")

        mean_text = _format_summary_metric(summary.get("mean_cycle_time_days"))
        mean_display = f"{mean_text} hari" if mean_text != NOT_AVAILABLE else NOT_AVAILABLE
        res_summary = (
            f"{int(unique_res or 0):,} unik"
            if has_resource
            else "tidak tersedia"
        )

        if total_cases == 0:
            stats_line = (
                f"Log aktif kosong: 0 case, 0 event | Mean cycle time: {NOT_AVAILABLE}."
            )
        else:
            stats_line = (
                f"Log aktif: {total_cases:,} case | {total_events:,} event | "
                f"{unique_acts:,} aktivitas | Resource: {res_summary} | "
                f"Mean cycle time: {mean_display}"
            )

        self.status_label.setText(
            "  •  ".join([*context_parts, stats_line]) if context_parts else stats_line
        )
        self._refresh_per_case_table()

    def metric_value(self, metric_label: str) -> str:
        """Ambil teks nilai untuk satu baris metrik pada tabel Ringkasan Log."""
        df = self.metrics_table.model().dataframe
        matches = df.loc[df["metrik"] == metric_label, "nilai"]
        if matches.empty:
            raise KeyError(f"Metrik '{metric_label}' tidak ditemukan pada panel.")
        return str(matches.iloc[0])

    def _refresh_per_case_table(self, *_args: Any) -> None:
        if self._per_case_df.empty:
            show_dataframe(self.per_case_table, self._per_case_df)
            self.per_case_label.setText("<b>Durasi per Case</b> (0 case, satuan hari)")
            return

        filtered = filter_case_durations(
            self._per_case_df,
            search_query=self.search_edit.text(),
        )
        show_dataframe(self.per_case_table, filtered)
        self.per_case_label.setText(
            f"<b>Durasi per Case</b> ({len(filtered):,} dari {len(self._per_case_df):,} case, satuan hari)"
        )

    def _on_per_case_double_clicked(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        df = self.per_case_table.model().dataframe
        if COL_CASE_ID in df.columns and 0 <= index.row() < len(df):
            self.open_case_requested.emit(str(df[COL_CASE_ID].iat[index.row()]))
