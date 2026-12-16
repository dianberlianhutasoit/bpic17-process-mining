"""Case Explorer: daftar case pada log aktif, pencarian, dan trace lengkap.

Kontrak:

    CaseExplorerWidget(QWidget)
        set_log(df, description=None)  DataFrame log aktif (hasil filter bila ada)
        clear()                        bersihkan semua saat file baru dimuat
        show_cases(title, case_ids)    tampilkan daftar case hasil analisis
        remove_cases(title)            hapus satu daftar (reset per panel)
        open_case(case_id)             buka trace satu case
        show_all_events()              buka tab "Semua event" (seluruh event log aktif)

Widget ini hanya menampilkan data. Penyaringan dilakukan filter engine; trace yang
tampil adalah event case itu pada log aktif. Filter tingkat case mempertahankan
trace utuh, filter tingkat event (mis. hanya aktivitas A_) bisa memangkasnya.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.constants import (
    COL_ACTIVITY,
    COL_CASE_ID,
    COL_LIFECYCLE,
    COL_RESOURCE,
    COL_TIMESTAMP,
)
from src.table_model import make_table, show_dataframe

ALL_CASES = "Semua case"
TRACE_COLUMNS = (COL_TIMESTAMP, COL_ACTIVITY, COL_LIFECYCLE, COL_RESOURCE)
OPTIONAL_COLUMNS = (COL_LIFECYCLE, COL_RESOURCE)
CASE_COLUMNS = (COL_CASE_ID, "jumlah_event", "mulai", "selesai", "durasi_hari")
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
HINT_NO_LOG = "Belum ada log aktif. Impor file XES terlebih dahulu."
HINT_SELECT = "Pilih case di daftar sebelah kiri untuk melihat trace-nya."
TAB_PER_CASE = "Per case"
TAB_ALL_EVENTS = "Semua event"
ORDER_NOTE = "diurutkan menurut waktu (UTC); jika waktunya sama, mengikuti urutan XES."


def _extra_columns(frame: pd.DataFrame, shown: list[str]) -> list[str]:
    """Atribut lain yang terisi; kolom internal (awalan "_") dan Case ID dilewati."""
    return [
        col
        for col in frame.columns
        if col not in shown
        and col != COL_CASE_ID
        and not str(col).startswith("_")
        and frame[col].notna().any()
    ]


def _case_table(df: pd.DataFrame, codes: np.ndarray, case_ids: pd.Index) -> pd.DataFrame:
    """Jumlah event, waktu mulai/selesai (UTC), dan durasi per case dari trace utuh."""
    timestamps = pd.to_datetime(df[COL_TIMESTAMP], utc=True).reset_index(drop=True)
    grouped = timestamps.groupby(codes)
    positions = pd.RangeIndex(len(case_ids))
    first = grouped.min().reindex(positions)
    last = grouped.max().reindex(positions)
    # Teks waktu dibuat sekali di sini agar pencarian tidak memformat ulang setiap ketikan.
    table = pd.DataFrame(
        {
            "jumlah_event": np.bincount(codes, minlength=len(case_ids)),
            "mulai": first.dt.strftime(TIME_FORMAT),
            "selesai": last.dt.strftime(TIME_FORMAT),
            "durasi_hari": (last - first).dt.total_seconds() / 86400.0,
        },
        index=positions,
    )
    table.index = pd.Index([str(cid) for cid in case_ids], name=COL_CASE_ID)
    return table


class CaseExplorerWidget(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._df: pd.DataFrame | None = None
        self._row_order = np.empty(0, dtype=np.intp)
        self._case_bounds: dict[str, tuple[int, int]] = {}
        self._case_info = pd.DataFrame(columns=CASE_COLUMNS[1:])
        self._sources: dict[str, list[str]] = {}
        self._current_case: str | None = None

        self.log_label = QLabel()
        self.log_label.setWordWrap(True)
        self.source_combo = QComboBox()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Cari Case ID")
        self.search_edit.setClearButtonEnabled(True)
        self.count_label = QLabel()
        self.all_attributes_check = QCheckBox("Tampilkan atribut lain")
        self.all_attributes_check.setToolTip(
            "Tambahkan semua atribut event lain yang terisi pada trace ini, "
            "misalnya org:group atau nilai lab."
        )
        self.all_attributes_check.toggled.connect(self._refresh_trace)
        self.case_table = make_table()
        self.trace_label = QLabel()
        self.trace_label.setWordWrap(True)
        self.trace_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.trace_table = make_table()
        self.trace_table.verticalHeader().hide()  # sudah ada kolom "no"

        # Tab "Semua event": seluruh event log aktif (data event hasil filter).
        self.events_label = QLabel()
        self.events_label.setWordWrap(True)
        self.events_attributes_check = QCheckBox("Tampilkan atribut lain")
        self.events_attributes_check.toggled.connect(self._mark_events_dirty)
        self.events_table = make_table()
        self.events_table.verticalHeader().hide()
        self._events_dirty = True
        self.view_tabs = QTabWidget()

        self._build_layout()
        self.source_combo.currentIndexChanged.connect(self._refresh_list)
        self.search_edit.textChanged.connect(self._refresh_list)
        self.case_table.selectionModel().selectionChanged.connect(self._on_case_selected)
        self.view_tabs.currentChanged.connect(self._refresh_events_if_visible)
        self.clear()

    def _build_layout(self) -> None:
        top = QHBoxLayout()
        top.addWidget(QLabel("Sumber daftar:"))
        top.addWidget(self.source_combo, 1)
        top.addWidget(self.search_edit, 2)
        top.addWidget(self.count_label)

        trace_top = QHBoxLayout()
        trace_top.addWidget(self.trace_label, 1)
        trace_top.addWidget(self.all_attributes_check)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addLayout(trace_top)
        right_layout.addWidget(self.trace_table, 1)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.case_table)
        splitter.addWidget(right)
        # Daftar case butuh ~680 px agar kelima kolom terlihat tanpa digeser.
        splitter.setSizes([680, 620])

        per_case = QWidget()
        per_case_layout = QVBoxLayout(per_case)
        per_case_layout.setContentsMargins(0, 4, 0, 0)
        per_case_layout.addLayout(top)
        per_case_layout.addWidget(splitter, 1)

        events_top = QHBoxLayout()
        events_top.addWidget(self.events_label, 1)
        events_top.addWidget(self.events_attributes_check)
        all_events = QWidget()
        events_layout = QVBoxLayout(all_events)
        events_layout.setContentsMargins(0, 4, 0, 0)
        events_layout.addLayout(events_top)
        events_layout.addWidget(self.events_table, 1)

        self.view_tabs.addTab(per_case, TAB_PER_CASE)
        self.view_tabs.addTab(all_events, TAB_ALL_EVENTS)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>Case Explorer</h2>"))
        layout.addWidget(self.log_label)
        layout.addWidget(self.view_tabs, 1)

    # ------------------------------------------------------------ kontrak publik
    def set_log(self, df: pd.DataFrame, description: str | None = None) -> None:
        """Pasang log aktif; daftar hasil dan trace dari log lama dibuang.

        ``description`` menjelaskan asal log, misalnya filter yang sedang aktif.
        """
        self._df = df
        # Indeks posisi baris per case supaya membuka trace tidak memindai seluruh log.
        codes, case_ids = pd.factorize(df[COL_CASE_ID].astype(str))
        self._row_order = np.argsort(codes, kind="stable")
        ends = np.cumsum(np.bincount(codes, minlength=len(case_ids)))
        starts = np.concatenate(([0], ends[:-1])) if len(ends) else ends
        self._case_bounds = {
            str(cid): (int(start), int(end))
            for cid, start, end in zip(case_ids, starts, ends)
        }
        self._case_info = _case_table(df, codes, case_ids)
        summary = f"Log aktif: {len(case_ids):,} case, {len(df):,} event."
        self.log_label.setText(f"{summary} {description}" if description else summary)
        self._sources = {ALL_CASES: sorted(self._case_bounds)}
        self._clear_trace(HINT_SELECT)
        self._select_source(ALL_CASES)
        self._mark_events_dirty()

    def clear(self) -> None:
        """Kosongkan log, semua daftar, pencarian, dan trace."""
        self._df = None
        self._row_order = np.empty(0, dtype=np.intp)
        self._case_bounds = {}
        self._case_info = pd.DataFrame(columns=CASE_COLUMNS[1:])
        self._sources = {}
        self.log_label.setText(HINT_NO_LOG)
        self._clear_trace(HINT_NO_LOG)
        self._select_source(None)
        self._mark_events_dirty()

    def show_all_events(self) -> None:
        """Buka tab "Semua event"; tabel dibangun saat itu bila log berubah."""
        self.view_tabs.setCurrentIndex(1)
        self._refresh_events_if_visible()

    def show_cases(self, title: str, case_ids: Iterable[str]) -> None:
        """Tampilkan daftar case hasil analisis (boleh kosong bila hasilnya 0 case)."""
        self._sources[title] = list(dict.fromkeys(str(cid) for cid in case_ids))
        self._select_source(title)

    def remove_cases(self, title: str) -> None:
        """Hapus satu daftar hasil. Daftar "Semua case" tidak bisa dihapus."""
        if title == ALL_CASES or title not in self._sources:
            return
        active = self.source_combo.currentText()
        del self._sources[title]
        if active == title:
            self._select_source(ALL_CASES)
        else:
            self._reload_combo(active)

    def open_case(self, case_id: str) -> None:
        """Buka trace satu case dan pilih case itu di daftar."""
        case_id = str(case_id)
        self.view_tabs.setCurrentIndex(0)
        if case_id not in self._case_bounds:
            self.case_table.clearSelection()
            self._clear_trace(
                HINT_NO_LOG
                if self._df is None
                else f"Case {case_id} tidak ditemukan pada log aktif."
            )
            return
        active = self.source_combo.currentText()
        if case_id not in self._sources.get(active, []):
            active = ALL_CASES
        # Daftar hanya dimuat ulang bila sumber berganti atau pencarian menyembunyikan case.
        if active != self.source_combo.currentText() or self.search_edit.text():
            self._select_source(active)
        self._select_row(case_id)
        self._show_trace(case_id)

    # ------------------------------------------------------------------- daftar
    def _reload_combo(self, title: str | None) -> None:
        with QSignalBlocker(self.source_combo):
            self.source_combo.clear()
            self.source_combo.addItems(list(self._sources))
            self.source_combo.setCurrentIndex(
                self.source_combo.findText(title) if title is not None else -1
            )

    def _select_source(self, title: str | None) -> None:
        # Pencarian dikosongkan agar sisa kata kunci tidak menyembunyikan isi daftar.
        with QSignalBlocker(self.search_edit):
            self.search_edit.clear()
        self._reload_combo(title)
        self._refresh_list()

    def _refresh_list(self, *_args) -> None:
        all_ids = self._sources.get(self.source_combo.currentText(), [])
        query = self.search_edit.text().strip().lower()
        ids = [cid for cid in all_ids if query in cid.lower()] if query else all_ids
        listing = self._case_info.reindex(ids).rename_axis(COL_CASE_ID).reset_index()
        listing["jumlah_event"] = listing["jumlah_event"].fillna(0).astype(int)
        self.case_table.model().set_dataframe(listing[list(CASE_COLUMNS)])
        header = self.case_table.horizontalHeader()
        # Semua kolom selebar isinya (judul Case ID tidak terpotong); kolom terakhir
        # mengisi sisa ruang. Bila panel sempit, tabel bisa digeser horizontal.
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self.count_label.setText(
            f"{len(ids):,} dari {len(all_ids):,} case" if query else f"{len(ids):,} case"
        )

    def _select_row(self, case_id: str) -> None:
        row = self.case_table.model().dataframe[COL_CASE_ID].tolist().index(case_id)
        self.case_table.selectRow(row)
        self.case_table.scrollTo(self.case_table.model().index(row, 0))

    def _on_case_selected(self, *_args) -> None:
        rows = self.case_table.selectionModel().selectedRows()
        if rows:
            ids = self.case_table.model().dataframe[COL_CASE_ID]
            self._show_trace(str(ids.iat[rows[0].row()]))

    # -------------------------------------------------------------------- trace
    def _clear_trace(self, message: str) -> None:
        self._current_case = None
        self.trace_label.setText(message)
        show_dataframe(self.trace_table, pd.DataFrame())

    def _refresh_trace(self, *_args) -> None:
        if self._current_case is not None:
            self._show_trace(self._current_case)

    def _trace_columns(self, trace: pd.DataFrame) -> list[str]:
        columns = [col for col in TRACE_COLUMNS if col in trace.columns]
        if self.all_attributes_check.isChecked():
            columns += _extra_columns(trace, columns)
        return columns

    def _show_trace(self, case_id: str) -> None:
        if self._df is None or case_id not in self._case_bounds:
            self._clear_trace(f"Case {case_id} tidak ditemukan pada log aktif.")
            return
        start, end = self._case_bounds[case_id]
        trace = self._df.iloc[self._row_order[start:end]]
        # Aturan urutan sama dengan modul analisis: timestamp, lalu urutan asli XES.
        timestamps = pd.to_datetime(trace[COL_TIMESTAMP], utc=True)
        order = np.argsort(timestamps.to_numpy(), kind="stable")
        view = trace.iloc[order][self._trace_columns(trace)].reset_index(drop=True)
        view.insert(0, "no", range(1, len(view) + 1))
        self._current_case = case_id

        text = f"Trace {case_id}: {len(view):,} event pada log aktif, {ORDER_NOTE}"
        missing = [col for col in OPTIONAL_COLUMNS if col not in trace.columns]
        if missing:
            text += f" Atribut tidak ada di log: {', '.join(missing)}."
        self.trace_label.setText(text)
        show_dataframe(self.trace_table, view)
        self.trace_table.scrollToTop()

    # -------------------------------------------------------------- semua event
    def _mark_events_dirty(self, *_args) -> None:
        self._events_dirty = True
        self._refresh_events_if_visible()

    def _refresh_events_if_visible(self, *_args) -> None:
        # Dibangun hanya saat tab terlihat: log besar tidak memperlambat filter.
        if self.view_tabs.currentIndex() == 1 and self._events_dirty:
            self._show_all_events_table()

    def _show_all_events_table(self) -> None:
        self._events_dirty = False
        df = self._df
        if df is None:
            self.events_label.setText(HINT_NO_LOG)
            show_dataframe(self.events_table, pd.DataFrame())
            return
        # Per Case ID (urutan sama dengan daftar "Semua case"), lalu waktu; seri tetap urutan XES.
        codes, case_ids = pd.factorize(df[COL_CASE_ID].astype(str), sort=True)
        timestamps = pd.to_datetime(df[COL_TIMESTAMP], utc=True).to_numpy()
        order = np.lexsort((timestamps, codes))
        columns = [COL_CASE_ID, *[col for col in TRACE_COLUMNS if col in df.columns]]
        if self.events_attributes_check.isChecked():
            columns += _extra_columns(df, columns)
        view = df.iloc[order][columns].reset_index(drop=True)
        view.insert(0, "no", range(1, len(view) + 1))
        self.events_label.setText(
            f"Semua event log aktif: {len(view):,} event dari {len(case_ids):,} case, "
            f"per Case ID lalu {ORDER_NOTE}"
        )
        show_dataframe(self.events_table, view)
        self.events_table.scrollToTop()
