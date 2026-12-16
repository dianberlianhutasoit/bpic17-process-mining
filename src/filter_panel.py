# File: C:\proyek\bpic17-process-mining\src\filter_panel.py
"""Panel filter (sisi kiri, selalu terlihat), terinspirasi alur kerja Disco.

Panel ini TIDAK menjalankan filter. Ia hanya menyusun ``spec`` sesuai
docs/uas_contract.md (memperluas docs/stage2_contract.md) lalu memancarkannya
lewat sinyal ``apply_requested``; MainWindow yang memanggil ``apply_filter`` di worker.

Semua pilihan (aktivitas, lifecycle, atribut case, rentang tanggal, ketersediaan
resource) diambil dari hasil ``build_statistics(active_df)``, jadi tidak ada nama
aktivitas, atribut, atau dataset di kode.

Kontrak publik untuk MainWindow:
    panel = FilterPanel()
    panel.set_log(stats_result)               # isi pilihan dari statistik log aktif (None = kosongkan)
    panel.set_active_filter(teks, jumlah)     # tampilkan rantai filter aktif
    panel.set_result_summary(summary, note)   # persentase terhadap input dan log asal (None = hapus)
    panel.set_busy(True/False)                # nonaktifkan saat worker berjalan
    panel.clear()
    panel.apply_requested.connect(fn)         # fn(spec: dict)
    panel.reset_requested.connect(fn)
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd
from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.constants import COL_ACTIVITY, COL_CASE_ID
from src.contracts import COL_UTC_OFFSET_MINUTES

# Lima tipe pertama tetap di urutan semula (tes dan kode lama bergantung padanya).
FILTER_TYPES: tuple[tuple[str, str], ...] = (
    ("contains", "Mengandung aktivitas"),
    ("ends_with", "Berakhir pada aktivitas"),
    ("repeated", "Aktivitas berulang"),
    ("same_resource", "Berulang oleh resource yang sama"),
    ("eventually", "Eventually follows"),
    ("starts_with", "Dimulai dengan aktivitas"),
    ("event_activity", "Event: hanya aktivitas tertentu"),
    ("event_lifecycle", "Event: hanya lifecycle tertentu"),
    ("case_attribute", "Atribut case"),
    ("time_range", "Rentang waktu"),
    ("variant_top", "Variant teratas (top-k)"),
)
EVENT_LEVEL_TYPES = frozenset({"event_activity", "event_lifecycle"})
ACTIVITY_TYPES = frozenset(
    {"contains", "ends_with", "starts_with", "repeated", "same_resource", "eventually"}
)
EVENT_MODES: tuple[tuple[str, str], ...] = (
    ("prefix", "Awalan nama aktivitas"),
    ("activities", "Pilih dari daftar aktivitas"),
)
ATTRIBUTE_MODES: tuple[tuple[str, str], ...] = (
    ("range", "Rentang angka (inklusif)"),
    ("values", "Nilai tertentu"),
)
TIME_MODES: tuple[tuple[str, str], ...] = (
    ("starts_in", "Case dimulai dalam rentang"),
    ("ends_in", "Case berakhir dalam rentang"),
    ("contained", "Seluruh event dalam rentang"),
    ("intersecting", "Case beririsan dengan rentang"),
)

ALL_LIFECYCLES = "Semua lifecycle"
NO_FILTER_TEXT = "Tanpa filter (log asli)"
DATE_FORMAT = "yyyy-MM-dd"
HINT_NO_LOG = "Impor file XES untuk mengaktifkan filter."
HINT_PICK_ACTIVITY = "Pilih aktivitas dari daftar yang tersedia pada log aktif."
HINT_SAME_ACTIVITY = "Aktivitas pertama dan kedua harus berbeda."
HINT_NO_PREFIX = "Isi awalan nama aktivitas."
HINT_NO_ACTIVITIES = "Centang minimal satu aktivitas."
HINT_NO_LIFECYCLE_VALUE = "Centang minimal satu nilai lifecycle."
HINT_PICK_ATTRIBUTE = "Pilih atribut case."
HINT_BAD_NUMBER = "Isi angka yang valid (gunakan titik untuk desimal, tanpa pemisah ribuan)."
HINT_MIN_MAX = "Nilai minimum tidak boleh lebih besar dari maksimum."
HINT_NO_VALUES = "Isi minimal satu nilai (pisahkan dengan titik koma)."
HINT_DATE_ORDER = "Tanggal mulai tidak boleh setelah tanggal akhir."
HINT_NO_RESOURCE = "Log ini tidak punya atribut org:resource, filter resource dinonaktifkan."
HINT_NO_LIFECYCLE = "Log ini tidak punya lifecycle:transition, filter lifecycle dinonaktifkan."
HINT_NO_CASE_ATTRIBUTE = "Log ini tidak punya atribut case selain Case ID, filter atribut case dinonaktifkan."
HINT_NO_OFFSET = (
    f"Log ini belum menyimpan zona waktu asli ({COL_UTC_OFFSET_MINUTES}), "
    "filter rentang waktu dinonaktifkan."
)
HINT_NO_VARIANT = "Fungsi variant bersama belum tersedia, filter variant dinonaktifkan."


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


def _endpoint_counts(stats: Mapping[str, Any] | None, column: str) -> list[tuple[str, int]]:
    if not stats:
        return []
    per_case = stats.get("per_case")
    if not isinstance(per_case, pd.DataFrame) or per_case.empty:
        return []
    if column not in per_case.columns:
        return []
    counts = per_case[column].astype(str).value_counts()
    pairs = [(str(name), int(count)) for name, count in counts.items()]
    return sorted(pairs, key=lambda item: (-item[1], item[0]))


def last_activity_counts(stats: Mapping[str, Any] | None) -> list[tuple[str, int]]:
    """(aktivitas terakhir, jumlah case yang berakhir di sana), terbanyak lebih dulu."""
    return _endpoint_counts(stats, "last_activity")


def first_activity_counts(stats: Mapping[str, Any] | None) -> list[tuple[str, int]]:
    """(aktivitas pertama, jumlah case yang dimulai dari sana), terbanyak lebih dulu."""
    return _endpoint_counts(stats, "first_activity")


def log_capabilities(stats: Mapping[str, Any] | None) -> tuple[bool, bool, list[str]]:
    """(punya lifecycle, punya resource, daftar nilai lifecycle) dari summary statistik."""
    summary = (stats or {}).get("summary") or {}
    has_lifecycle = bool(summary.get("has_lifecycle", False))
    has_resource = bool(
        summary.get("has_resource", summary.get("unique_resources") is not None)
    )
    transitions = [str(item) for item in (summary.get("lifecycle_transitions") or [])]
    return has_lifecycle, has_resource, transitions


def _attribute_table(stats: Mapping[str, Any] | None) -> pd.DataFrame | None:
    summary = (stats or {}).get("summary") or {}
    table = summary.get("attribute_summary")
    if not isinstance(table, pd.DataFrame) or table.empty:
        return None
    if not {"attribute", "scope", "dtype"}.issubset(table.columns):
        return None
    return table


def _is_numeric_dtype(text: str) -> bool:
    try:
        return bool(pd.api.types.is_numeric_dtype(pd.api.types.pandas_dtype(text)))
    except (TypeError, ValueError):
        return False


def case_attribute_info(stats: Mapping[str, Any] | None) -> list[tuple[str, bool]]:
    """(nama kolom atribut case, apakah bertipe angka), selain Case ID, urut abjad."""
    table = _attribute_table(stats)
    if table is None:
        return []
    result = [
        (str(name), _is_numeric_dtype(str(dtype)))
        for name, scope, dtype in zip(table["attribute"], table["scope"], table["dtype"])
        if scope == "case" and name != COL_CASE_ID
    ]
    return sorted(result)


def log_columns(stats: Mapping[str, Any] | None) -> set[str]:
    """Semua nama kolom pada log aktif (dari ringkasan atribut statistik)."""
    table = _attribute_table(stats)
    return set() if table is None else {str(name) for name in table["attribute"]}


def variants_available() -> bool:
    """True bila fungsi variant bersama (src.overview.compute_variants) sudah tersedia."""
    from src import overview

    return callable(getattr(overview, "compute_variants", None))


def parse_number(text: str) -> int | float | None:
    """Angka dari teks (titik sebagai desimal); ``None`` bila bukan angka hingga."""
    try:
        number = Decimal(text.strip())
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    return int(number) if number == number.to_integral_value() else float(number)


def _qdate(value: Any) -> QDate | None:
    try:
        stamp = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(stamp):
        return None
    return QDate(stamp.year, stamp.month, stamp.day)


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
        self._attribute_numeric: dict[str, bool] = {}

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

        self.event_mode_combo = QComboBox()
        for key, label in EVENT_MODES:
            self.event_mode_combo.addItem(label, key)
        self.prefix_edit = QLineEdit()
        self.prefix_edit.setPlaceholderText("Awalan nama aktivitas")
        self.event_activities_list = self._make_check_list()
        self.event_lifecycle_list = self._make_check_list()

        self.attribute_combo = QComboBox()
        self.attr_mode_combo = QComboBox()
        for key, label in ATTRIBUTE_MODES:
            self.attr_mode_combo.addItem(label, key)
        self.attr_min_edit = QLineEdit()
        self.attr_min_edit.setPlaceholderText("contoh: 10000")
        self.attr_max_edit = QLineEdit()
        self.attr_max_edit.setPlaceholderText("contoh: 20000")
        self.attr_values_edit = QLineEdit()
        self.attr_values_edit.setPlaceholderText("pisahkan dengan titik koma (;)")

        self.time_mode_combo = QComboBox()
        for key, label in TIME_MODES:
            self.time_mode_combo.addItem(label, key)
        self.start_date = self._make_date_edit()
        self.end_date = self._make_date_edit()
        self.k_spin = QSpinBox()
        self.k_spin.setRange(1, 1_000_000)
        self.k_spin.setValue(5)

        self.negate_check = QCheckBox("Kecualikan (negasi)")
        self.negate_check.setToolTip(
            "Ambil case yang TIDAK memenuhi kondisi. Daftar cepat tidak memakai pilihan ini."
        )

        self.form = QFormLayout()
        self.form.addRow("Tipe filter", self.type_combo)
        self.form.addRow("Aktivitas", self.activity_combo)
        self.form.addRow("Aktivitas kedua", self.second_combo)
        self.form.addRow("Minimal kemunculan", self.min_spin)
        self.form.addRow("Lifecycle", self.lifecycle_combo)
        self.form.addRow("Cara memilih", self.event_mode_combo)
        self.form.addRow("Awalan aktivitas", self.prefix_edit)
        self.form.addRow("Pilih aktivitas", self.event_activities_list)
        self.form.addRow("Nilai lifecycle", self.event_lifecycle_list)
        self.form.addRow("Atribut case", self.attribute_combo)
        self.form.addRow("Jenis kondisi", self.attr_mode_combo)
        self.form.addRow("Minimum", self.attr_min_edit)
        self.form.addRow("Maksimum", self.attr_max_edit)
        self.form.addRow("Nilai", self.attr_values_edit)
        self.form.addRow("Mode waktu", self.time_mode_combo)
        self.form.addRow("Tanggal mulai", self.start_date)
        self.form.addRow("Tanggal akhir", self.end_date)
        self.form.addRow("Jumlah variant (k)", self.k_spin)
        self.form.addRow(self.negate_check)

        self.btn_apply = QPushButton("Terapkan filter")
        self.btn_reset = QPushButton("Reset filter")
        self.hint_label = QLabel(HINT_NO_LOG)
        self.hint_label.setWordWrap(True)
        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        self.result_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.active_label = QLabel(f"<b>Filter aktif:</b> {NO_FILTER_TEXT}")
        self.active_label.setWordWrap(True)

        self.contains_list = QListWidget()
        self.ends_list = QListWidget()
        self.starts_list = QListWidget()
        self.quick_tabs = QTabWidget()
        self.quick_tabs.addTab(self.contains_list, "Mengandung")
        self.quick_tabs.addTab(self.ends_list, "Berakhir pada")
        self.quick_tabs.addTab(self.starts_list, "Dimulai dengan")

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h3>Filter</h3>"))
        layout.addWidget(self.active_label)
        layout.addLayout(self.form)
        layout.addWidget(self.btn_apply)
        layout.addWidget(self.btn_reset)
        layout.addWidget(self.hint_label)
        layout.addWidget(self.result_label)
        layout.addWidget(QLabel("<b>Daftar cepat</b> (klik untuk memfilter)"))
        layout.addWidget(self.quick_tabs, 1)

        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        self.event_mode_combo.currentIndexChanged.connect(self._on_submode_changed)
        self.attr_mode_combo.currentIndexChanged.connect(self._on_submode_changed)
        self.btn_apply.clicked.connect(self._on_apply)
        self.btn_reset.clicked.connect(lambda: self.reset_requested.emit())
        self.contains_list.itemClicked.connect(lambda item: self._on_quick("contains", item))
        self.ends_list.itemClicked.connect(lambda item: self._on_quick("ends_with", item))
        self.starts_list.itemClicked.connect(lambda item: self._on_quick("starts_with", item))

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

    @staticmethod
    def _make_check_list() -> QListWidget:
        widget = QListWidget()
        widget.setMaximumHeight(150)
        return widget

    @staticmethod
    def _make_date_edit() -> QDateEdit:
        edit = QDateEdit()
        edit.setCalendarPopup(True)
        edit.setDisplayFormat(DATE_FORMAT)
        return edit

    # ------------------------------------------------------------- kontrak publik
    def set_log(
        self, stats: Mapping[str, Any] | None, *, local_date_bounds: tuple[Any, Any] | None = None
    ) -> None:
        """Isi seluruh pilihan dari ``build_statistics`` log aktif; ``None`` mengosongkan."""
        if stats is None:
            self.clear()
            return
        activities = activity_case_counts(stats)
        has_lifecycle, has_resource, transitions = log_capabilities(stats)
        attributes = case_attribute_info(stats)
        columns = log_columns(stats)
        self._has_log = bool(activities)
        self._has_lifecycle = has_lifecycle
        self._has_resource = has_resource
        self._attribute_numeric = dict(attributes)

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
        # Nilai standar XES, dipilih bila ada pada log (huruf besar/kecil diabaikan).
        for index in range(self.lifecycle_combo.count()):
            value = self.lifecycle_combo.itemData(index)
            if isinstance(value, str) and value.casefold() == "complete":
                self.lifecycle_combo.setCurrentIndex(index)
                break

        self._fill_check_list(
            self.event_activities_list, [(name, f"{name}  ({count:,} case)") for name, count in activities]
        )
        self._fill_check_list(self.event_lifecycle_list, [(value, value) for value in transitions])

        self.attribute_combo.clear()
        for name, _numeric in attributes:
            self.attribute_combo.addItem(name, name)
        summary = stats.get("summary") or {}
        self._set_date_defaults(local_date_bounds or (summary.get("start_timestamp"), summary.get("end_timestamp")))

        self._fill_quick(self.contains_list, activities)
        self._fill_quick(self.ends_list, last_activity_counts(stats))
        self._fill_quick(self.starts_list, first_activity_counts(stats))

        # Tipe yang tidak bisa dipakai pada log ini dinonaktifkan (hindari ValueError engine).
        offset_ok = COL_UTC_OFFSET_MINUTES in columns and bool(summary.get("has_timezone_offset", True))
        variant_ok = variants_available()
        self._set_type_enabled("same_resource", has_resource)
        self._set_type_enabled("event_lifecycle", has_lifecycle and bool(transitions))
        self._set_type_enabled("case_attribute", bool(attributes))
        self._set_type_enabled("time_range", offset_ok)
        self._set_type_enabled("variant_top", variant_ok)
        self._ensure_valid_type()

        notes = []
        if not has_resource:
            notes.append(HINT_NO_RESOURCE)
        if not has_lifecycle:
            notes.append(HINT_NO_LIFECYCLE)
        if not attributes:
            notes.append(HINT_NO_CASE_ATTRIBUTE)
        if not offset_ok:
            notes.append(HINT_NO_OFFSET)
        if not variant_ok:
            notes.append(HINT_NO_VARIANT)
        self.hint_label.setText(" ".join(notes))
        self._on_type_changed()
        self._refresh_enabled()

    def set_active_filter(self, description: str, chain_length: int) -> None:
        """Tampilkan rantai filter aktif (mis. hasil ``describe_filters``)."""
        self._chain_length = max(0, int(chain_length))
        self.active_label.setText(f"<b>Filter aktif:</b> {description or NO_FILTER_TEXT}")
        self._refresh_enabled()

    def set_result_summary(self, summary: Mapping[str, Any] | None, note: str = "") -> None:
        """Tampilkan hasil filter terakhir: persentase terhadap input dan terhadap log asal."""
        if not summary:
            self.result_label.setText("")
            return
        matching = int(summary.get("matching_cases", 0))
        inputs = int(summary.get("input_cases", 0))
        parts = [
            f"{matching:,} dari {inputs:,} case input "
            f"({float(summary.get('percentage_of_input', 0.0)):.4f}%)"
        ]
        original = summary.get("percentage_of_original")
        if original is not None:
            parts.append(
                f"{matching:,} dari {int(summary.get('denominator_cases', 0)):,} case log asal "
                f"({float(original):.4f}%)"
            )
        removed = int(summary.get("removed_events", 0) or 0)
        if removed:
            parts.append(f"{removed:,} event dibuang")
        text = "<b>Hasil filter terakhir:</b> " + " | ".join(parts)
        if note:
            text += f" ({note})"
        self.result_label.setText(text)

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._refresh_enabled()

    def clear(self) -> None:
        self._has_log = False
        self._has_lifecycle = False
        self._has_resource = False
        self._chain_length = 0
        self._attribute_numeric = {}
        for combo in (self.activity_combo, self.second_combo, self.attribute_combo):
            combo.clear()
        self.lifecycle_combo.clear()
        self.lifecycle_combo.addItem(ALL_LIFECYCLES, None)
        for widget in (
            self.contains_list,
            self.ends_list,
            self.starts_list,
            self.event_activities_list,
            self.event_lifecycle_list,
        ):
            widget.clear()
        for key, _label in FILTER_TYPES:
            self._set_type_enabled(key, True)
        self.active_label.setText(f"<b>Filter aktif:</b> {NO_FILTER_TEXT}")
        self.hint_label.setText(HINT_NO_LOG)
        self.result_label.setText("")
        self._refresh_enabled()

    def build_spec(self) -> dict[str, Any] | None:
        """Susun ``spec`` dari pilihan saat ini; ``None`` bila belum valid (hint diisi)."""
        kind = self.type_combo.currentData()
        spec: dict[str, Any]

        if kind in ("contains", "ends_with", "starts_with"):
            activity = self._selected_activity(self.activity_combo)
            if activity is None:
                return self._invalid(HINT_PICK_ACTIVITY)
            spec = {"type": kind, "activity": activity}

        elif kind in ("repeated", "same_resource"):
            activity = self._selected_activity(self.activity_combo)
            if activity is None:
                return self._invalid(HINT_PICK_ACTIVITY)
            spec = {
                "type": kind,
                "activity": activity,
                "min_count": int(self.min_spin.value()),
                "lifecycle": self.lifecycle_combo.currentData() if self._has_lifecycle else None,
            }

        elif kind == "eventually":
            activity = self._selected_activity(self.activity_combo)
            second = self._selected_activity(self.second_combo)
            if activity is None or second is None:
                return self._invalid(HINT_PICK_ACTIVITY)
            if second == activity:
                return self._invalid(HINT_SAME_ACTIVITY)
            spec = {"type": kind, "activity": activity, "second_activity": second}

        elif kind == "event_activity":
            if self.event_mode_combo.currentData() == "prefix":
                prefix = self.prefix_edit.text()
                if not prefix.strip():
                    return self._invalid(HINT_NO_PREFIX)
                spec = {"type": kind, "prefix": prefix}
            else:
                chosen = self._checked_values(self.event_activities_list)
                if not chosen:
                    return self._invalid(HINT_NO_ACTIVITIES)
                spec = {"type": kind, "activities": chosen}

        elif kind == "event_lifecycle":
            chosen = self._checked_values(self.event_lifecycle_list)
            if not chosen:
                return self._invalid(HINT_NO_LIFECYCLE_VALUE)
            spec = {"type": kind, "values": chosen}

        elif kind == "case_attribute":
            attribute = self.attribute_combo.currentData()
            if not attribute:
                return self._invalid(HINT_PICK_ATTRIBUTE)
            if self.attr_mode_combo.currentData() == "range":
                low = parse_number(self.attr_min_edit.text())
                high = parse_number(self.attr_max_edit.text())
                if low is None or high is None:
                    return self._invalid(HINT_BAD_NUMBER)
                if low > high:
                    return self._invalid(HINT_MIN_MAX)
                spec = {"type": kind, "attribute": attribute, "min": low, "max": high}
            else:
                tokens = [t.strip() for t in self.attr_values_edit.text().split(";") if t.strip()]
                if not tokens:
                    return self._invalid(HINT_NO_VALUES)
                values: list[Any] = tokens
                if self._attribute_numeric.get(str(attribute), False):
                    values = []
                    for token in tokens:
                        number = parse_number(token)
                        if number is None:
                            return self._invalid(HINT_BAD_NUMBER)
                        values.append(number)
                spec = {"type": kind, "attribute": attribute, "values": values}

        elif kind == "time_range":
            start, end = self.start_date.date(), self.end_date.date()
            if start > end:
                return self._invalid(HINT_DATE_ORDER)
            spec = {
                "type": kind,
                "mode": self.time_mode_combo.currentData(),
                "start": start.toString(DATE_FORMAT),
                "end": end.toString(DATE_FORMAT),
            }

        elif kind == "variant_top":
            spec = {"type": kind, "k": int(self.k_spin.value())}

        else:
            return self._invalid("Tipe filter tidak dikenal.")

        if kind not in EVENT_LEVEL_TYPES and self.negate_check.isChecked():
            spec["negate"] = True
        self.hint_label.setText("")
        return spec

    # ------------------------------------------------------------------ internal
    def _invalid(self, message: str) -> None:
        self.hint_label.setText(message)
        return None

    @staticmethod
    def _selected_activity(combo: QComboBox) -> str | None:
        text = combo.currentText().strip()
        index = combo.findText(text, Qt.MatchFlag.MatchExactly)
        return combo.itemText(index) if index >= 0 else None

    @staticmethod
    def _checked_values(widget: QListWidget) -> list[str]:
        values = []
        for row in range(widget.count()):
            item = widget.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                values.append(str(item.data(Qt.ItemDataRole.UserRole)))
        return values

    def _set_date_defaults(self, bounds: tuple[Any, Any]) -> None:
        start, end = map(_qdate, bounds)
        if start is not None and end is not None:
            self.start_date.setDate(start)
            self.end_date.setDate(end)

    def _set_type_enabled(self, key: str, enabled: bool) -> None:
        index = self.type_combo.findData(key)
        item = self.type_combo.model().item(index)
        if item is not None:
            flags = item.flags()
            item.setFlags(
                flags | Qt.ItemFlag.ItemIsEnabled if enabled else flags & ~Qt.ItemFlag.ItemIsEnabled
            )

    def _ensure_valid_type(self) -> None:
        item = self.type_combo.model().item(self.type_combo.currentIndex())
        if item is None or not item.isEnabled():
            self.type_combo.setCurrentIndex(self.type_combo.findData("contains"))

    @staticmethod
    def _fill_quick(widget: QListWidget, pairs: list[tuple[str, int]]) -> None:
        widget.clear()
        for name, count in pairs:
            item = QListWidgetItem(f"{name}  ({count:,} case)")
            item.setData(Qt.ItemDataRole.UserRole, name)
            widget.addItem(item)

    @staticmethod
    def _fill_check_list(widget: QListWidget, pairs: list[tuple[str, str]]) -> None:
        widget.clear()
        for value, label in pairs:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, value)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            widget.addItem(item)

    def _on_type_changed(self, *_args) -> None:
        kind = self.type_combo.currentData()
        repeating = kind in ("repeated", "same_resource")
        self.form.setRowVisible(self.activity_combo, kind in ACTIVITY_TYPES)
        self.form.setRowVisible(self.second_combo, kind == "eventually")
        self.form.setRowVisible(self.min_spin, repeating)
        self.form.setRowVisible(self.lifecycle_combo, repeating)
        self.form.setRowVisible(self.event_mode_combo, kind == "event_activity")
        self.form.setRowVisible(self.event_lifecycle_list, kind == "event_lifecycle")
        self.form.setRowVisible(self.attribute_combo, kind == "case_attribute")
        self.form.setRowVisible(self.attr_mode_combo, kind == "case_attribute")
        self.form.setRowVisible(self.time_mode_combo, kind == "time_range")
        self.form.setRowVisible(self.start_date, kind == "time_range")
        self.form.setRowVisible(self.end_date, kind == "time_range")
        self.form.setRowVisible(self.k_spin, kind == "variant_top")
        case_level = kind not in EVENT_LEVEL_TYPES
        if not case_level:
            self.negate_check.setChecked(False)  # filter tingkat event menolak 'negate'
        self.form.setRowVisible(self.negate_check, case_level)
        label = self.form.labelForField(self.activity_combo)
        if label is not None:
            label.setText("Aktivitas pertama" if kind == "eventually" else "Aktivitas")
        self._on_submode_changed()
        self._refresh_enabled()

    def _on_submode_changed(self, *_args) -> None:
        kind = self.type_combo.currentData()
        event_mode = self.event_mode_combo.currentData()
        attribute = kind == "case_attribute"
        attribute_mode = self.attr_mode_combo.currentData()
        self.form.setRowVisible(self.prefix_edit, kind == "event_activity" and event_mode == "prefix")
        self.form.setRowVisible(
            self.event_activities_list, kind == "event_activity" and event_mode == "activities"
        )
        self.form.setRowVisible(self.attr_min_edit, attribute and attribute_mode == "range")
        self.form.setRowVisible(self.attr_max_edit, attribute and attribute_mode == "range")
        self.form.setRowVisible(self.attr_values_edit, attribute and attribute_mode == "values")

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
            self.starts_list,
            self.event_mode_combo,
            self.prefix_edit,
            self.event_activities_list,
            self.event_lifecycle_list,
            self.attribute_combo,
            self.attr_mode_combo,
            self.attr_min_edit,
            self.attr_max_edit,
            self.attr_values_edit,
            self.time_mode_combo,
            self.start_date,
            self.end_date,
            self.k_spin,
            self.negate_check,
        ):
            widget.setEnabled(active)
        self.lifecycle_combo.setEnabled(active and self._has_lifecycle)
        self.btn_apply.setEnabled(active)
        self.btn_reset.setEnabled(not self._busy and self._chain_length > 0)
