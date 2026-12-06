"""Panel filter Tahap 2 (sisi kiri, selalu terlihat), terinspirasi alur kerja Disco.

Panel ini TIDAK menjalankan filter. Ia hanya menyusun ``spec`` sesuai
docs/stage2_contract.md lalu memancarkannya lewat sinyal ``apply_requested``;
MainWindow yang memanggil ``apply_filter`` di worker.

Semua pilihan (aktivitas, lifecycle, ketersediaan resource) diambil dari hasil
``build_statistics(active_df)``, jadi tidak ada nama aktivitas atau dataset di kode.

Kontrak publik untuk MainWindow:
    panel = FilterPanel()
    panel.set_log(stats_result)            # isi pilihan dari statistik log aktif (None = kosongkan)
    panel.set_active_filter(teks, jumlah)  # tampilkan rantai filter aktif
    panel.set_busy(True/False)             # nonaktifkan saat worker berjalan
    panel.clear()
    panel.apply_requested.connect(fn)      # fn(spec: dict)
    panel.reset_requested.connect(fn)
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pandas as pd
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.constants import COL_ACTIVITY

FILTER_TYPES: tuple[tuple[str, str], ...] = (
    ("contains", "Mengandung aktivitas"),
    ("ends_with", "Berakhir pada aktivitas"),
    ("repeated", "Aktivitas berulang"),
    ("same_resource", "Berulang oleh resource yang sama"),
    ("eventually", "Eventually follows"),
)

ALL_LIFECYCLES = "Semua lifecycle"
NO_FILTER_TEXT = "Tanpa filter (log asli)"
HINT_NO_LOG = "Impor file XES untuk mengaktifkan filter."
HINT_PICK_ACTIVITY = "Pilih aktivitas dari daftar yang tersedia pada log aktif."
HINT_SAME_ACTIVITY = "Aktivitas pertama dan kedua harus berbeda."
HINT_NO_RESOURCE = "Log ini tidak punya atribut org:resource, filter resource dinonaktifkan."
HINT_NO_LIFECYCLE = "Log ini tidak punya lifecycle:transition, filter lifecycle dinonaktifkan."


# ------------------------------------------------------------------ fungsi murni
def activity_case_counts(stats: Mapping[str, Any] | None) -> list[tuple[str, int]]:
    """(aktivitas, jumlah case yang memuatnya), terbanyak lebih dulu."""
    if not stats:
        return []
    activities = stats.get("activities")
    if not isinstance(activities, pd.DataFrame) or activities.empty:
        return []
    if COL_ACTIVITY not in activities.columns or "case_count" not in activities.columns:
        return []
    pairs = [
        (str(name), int(count))
        for name, count in zip(activities[COL_ACTIVITY], activities["case_count"])
    ]
    return sorted(pairs, key=lambda item: (-item[1], item[0]))


def last_activity_counts(stats: Mapping[str, Any] | None) -> list[tuple[str, int]]:
    """(aktivitas terakhir, jumlah case yang berakhir di sana), terbanyak lebih dulu."""
    if not stats:
        return []
    per_case = stats.get("per_case")
    if not isinstance(per_case, pd.DataFrame) or per_case.empty:
        return []
    if "last_activity" not in per_case.columns:
        return []
    counts = per_case["last_activity"].astype(str).value_counts()
    pairs = [(str(name), int(count)) for name, count in counts.items()]
    return sorted(pairs, key=lambda item: (-item[1], item[0]))


def log_capabilities(stats: Mapping[str, Any] | None) -> tuple[bool, bool, list[str]]:
    """(punya lifecycle, punya resource, daftar nilai lifecycle) dari summary statistik."""
    summary = (stats or {}).get("summary") or {}
    has_lifecycle = bool(summary.get("has_lifecycle", False))
    has_resource = bool(
        summary.get("has_resource", summary.get("unique_resources") is not None)
    )
    transitions = [str(item) for item in (summary.get("lifecycle_transitions") or [])]
    return has_lifecycle, has_resource, transitions


# ---------------------------------------------------------------------- panel
class FilterPanel(QWidget):
    apply_requested = Signal(dict)
    reset_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._has_log = False
        self._busy = False
        self._has_lifecycle = False
        self._has_resource = False
        self._chain_length = 0

        self.type_combo = QComboBox()
        for key, label in FILTER_TYPES:
            self.type_combo.addItem(label, key)
        self.activity_combo = self._make_activity_combo()
        self.second_combo = self._make_activity_combo()
        self.min_spin = QSpinBox()
        self.min_spin.setRange(1, 100000)
        self.min_spin.setValue(2)
        self.lifecycle_combo = QComboBox()
        self.lifecycle_combo.addItem(ALL_LIFECYCLES, None)

        self.form = QFormLayout()
        self.form.addRow("Tipe filter", self.type_combo)
        self.form.addRow("Aktivitas", self.activity_combo)
        self.form.addRow("Aktivitas kedua", self.second_combo)
        self.form.addRow("Minimal kemunculan", self.min_spin)
        self.form.addRow("Lifecycle", self.lifecycle_combo)

        self.btn_apply = QPushButton("Terapkan filter")
        self.btn_reset = QPushButton("Reset filter")
        self.hint_label = QLabel(HINT_NO_LOG)
        self.hint_label.setWordWrap(True)
        self.active_label = QLabel(f"<b>Filter aktif:</b> {NO_FILTER_TEXT}")
        self.active_label.setWordWrap(True)

        self.contains_list = QListWidget()
        self.ends_list = QListWidget()
        self.quick_tabs = QTabWidget()
        self.quick_tabs.addTab(self.contains_list, "Mengandung")
        self.quick_tabs.addTab(self.ends_list, "Berakhir pada")

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h3>Filter</h3>"))
        layout.addWidget(self.active_label)
        layout.addLayout(self.form)
        layout.addWidget(self.btn_apply)
        layout.addWidget(self.btn_reset)
        layout.addWidget(self.hint_label)
        layout.addWidget(QLabel("<b>Daftar cepat</b> (klik untuk memfilter)"))
        layout.addWidget(self.quick_tabs, 1)

        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        self.btn_apply.clicked.connect(self._on_apply)
        self.btn_reset.clicked.connect(lambda: self.reset_requested.emit())
        self.contains_list.itemClicked.connect(lambda item: self._on_quick("contains", item))
        self.ends_list.itemClicked.connect(lambda item: self._on_quick("ends_with", item))

        self._on_type_changed()
        self._refresh_enabled()

    @staticmethod
    def _make_activity_combo() -> QComboBox:
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.setMinimumContentsLength(18)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        return combo

    # ------------------------------------------------------------- kontrak publik
    def set_log(self, stats: Mapping[str, Any] | None) -> None:
        """Isi seluruh pilihan dari ``build_statistics`` log aktif; ``None`` mengosongkan."""
        if stats is None:
            self.clear()
            return
        activities = activity_case_counts(stats)
        has_lifecycle, has_resource, transitions = log_capabilities(stats)
        self._has_log = bool(activities)
        self._has_lifecycle = has_lifecycle
        self._has_resource = has_resource

        names = [name for name, _ in activities]
        for combo in (self.activity_combo, self.second_combo):
            combo.clear()
            combo.addItems(names)
            combo.setCurrentIndex(0 if names else -1)
        if len(names) > 1:
            self.second_combo.setCurrentIndex(1)

        self.lifecycle_combo.clear()
        self.lifecycle_combo.addItem(ALL_LIFECYCLES, None)
        for value in transitions:
            self.lifecycle_combo.addItem(value, value)
        # Nilai standar XES; dipilih hanya bila ada pada log, bukan ditanam sebagai syarat.
        preferred = self.lifecycle_combo.findData("complete")
        if preferred >= 0:
            self.lifecycle_combo.setCurrentIndex(preferred)

        self._fill_quick(self.contains_list, activities)
        self._fill_quick(self.ends_list, last_activity_counts(stats))

        # Tipe yang tidak tersedia pada log ini dinonaktifkan (hindari ValueError engine).
        self._set_type_enabled("same_resource", has_resource)
        if self.type_combo.currentData() == "same_resource" and not has_resource:
            self.type_combo.setCurrentIndex(self.type_combo.findData("contains"))

        notes = []
        if not has_resource:
            notes.append(HINT_NO_RESOURCE)
        if not has_lifecycle:
            notes.append(HINT_NO_LIFECYCLE)
        self.hint_label.setText(" ".join(notes) if notes else "")
        self._on_type_changed()
        self._refresh_enabled()

    def set_active_filter(self, description: str, chain_length: int) -> None:
        """Tampilkan rantai filter aktif (mis. hasil ``describe_filters``)."""
        self._chain_length = max(0, int(chain_length))
        self.active_label.setText(f"<b>Filter aktif:</b> {description or NO_FILTER_TEXT}")
        self._refresh_enabled()

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._refresh_enabled()

    def clear(self) -> None:
        self._has_log = False
        self._has_lifecycle = False
        self._has_resource = False
        self._chain_length = 0
        for combo in (self.activity_combo, self.second_combo):
            combo.clear()
        self.lifecycle_combo.clear()
        self.lifecycle_combo.addItem(ALL_LIFECYCLES, None)
        self.contains_list.clear()
        self.ends_list.clear()
        self._set_type_enabled("same_resource", True)
        self.active_label.setText(f"<b>Filter aktif:</b> {NO_FILTER_TEXT}")
        self.hint_label.setText(HINT_NO_LOG)
        self._refresh_enabled()

    def build_spec(self) -> dict[str, Any] | None:
        """Susun ``spec`` dari pilihan saat ini; ``None`` bila belum valid (hint diisi)."""
        kind = self.type_combo.currentData()
        activity = self._selected_activity(self.activity_combo)
        if activity is None:
            self.hint_label.setText(HINT_PICK_ACTIVITY)
            return None
        spec: dict[str, Any] = {"type": kind, "activity": activity}
        if kind in ("repeated", "same_resource"):
            spec["min_count"] = int(self.min_spin.value())
            spec["lifecycle"] = self.lifecycle_combo.currentData() if self._has_lifecycle else None
        elif kind == "eventually":
            second = self._selected_activity(self.second_combo)
            if second is None:
                self.hint_label.setText(HINT_PICK_ACTIVITY)
                return None
            if second == activity:
                self.hint_label.setText(HINT_SAME_ACTIVITY)
                return None
            spec["second_activity"] = second
        self.hint_label.setText("")
        return spec

    # ------------------------------------------------------------------ internal
    @staticmethod
    def _selected_activity(combo: QComboBox) -> str | None:
        text = combo.currentText().strip()
        index = combo.findText(text, Qt.MatchFlag.MatchExactly)
        return combo.itemText(index) if index >= 0 else None

    def _set_type_enabled(self, key: str, enabled: bool) -> None:
        index = self.type_combo.findData(key)
        item = self.type_combo.model().item(index)
        if item is not None:
            flags = item.flags()
            item.setFlags(
                flags | Qt.ItemFlag.ItemIsEnabled if enabled else flags & ~Qt.ItemFlag.ItemIsEnabled
            )

    @staticmethod
    def _fill_quick(widget: QListWidget, pairs: list[tuple[str, int]]) -> None:
        widget.clear()
        for name, count in pairs:
            item = QListWidgetItem(f"{name}  ({count:,} case)")
            item.setData(Qt.ItemDataRole.UserRole, name)
            widget.addItem(item)

    def _on_type_changed(self, *_args) -> None:
        kind = self.type_combo.currentData()
        self.form.setRowVisible(self.second_combo, kind == "eventually")
        repeating = kind in ("repeated", "same_resource")
        self.form.setRowVisible(self.min_spin, repeating)
        self.form.setRowVisible(self.lifecycle_combo, repeating)
        label = self.form.labelForField(self.activity_combo)
        if label is not None:
            label.setText("Aktivitas pertama" if kind == "eventually" else "Aktivitas")
        self._refresh_enabled()

    def _on_apply(self) -> None:
        spec = self.build_spec()
        if spec is not None:
            self.apply_requested.emit(spec)

    def _on_quick(self, kind: str, item: QListWidgetItem) -> None:
        if self._busy or not self._has_log:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        if name:
            self.hint_label.setText("")
            self.apply_requested.emit({"type": kind, "activity": str(name)})

    def _refresh_enabled(self) -> None:
        active = self._has_log and not self._busy
        for widget in (
            self.type_combo,
            self.activity_combo,
            self.second_combo,
            self.min_spin,
            self.contains_list,
            self.ends_list,
        ):
            widget.setEnabled(active)
        self.lifecycle_combo.setEnabled(active and self._has_lifecycle)
        self.btn_apply.setEnabled(active)
        self.btn_reset.setEnabled(not self._busy and self._chain_length > 0)