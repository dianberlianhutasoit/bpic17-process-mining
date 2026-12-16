"""Panel Evaluation: menampilkan hasil ``evaluate_model``.

Panel ini TIDAK menghitung apa pun. Tombol dan worker disambungkan di MainWindow.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

ROWS: tuple[tuple[str, str, str], ...] = (
    (
        "soundness",
        "Correctness (Soundness)",
        "Sound: model berupa workflow net yang selalu bisa mencapai akhir, tanpa "
        "deadlock/livelock dan tanpa transisi mati. Not Sound: syarat itu dilanggar.",
    ),
    (
        "fitness",
        "Fitness",
        "Seberapa baik perilaku pada log dapat diputar ulang oleh model. "
        "Mendekati 1 berarti hampir semua perilaku log diterima.",
    ),
    (
        "precision",
        "Precision",
        "Seberapa sedikit model mengizinkan perilaku yang tidak ada di log. "
        "Rendah berarti model terlalu longgar (underfitting).",
    ),
    (
        "generalization",
        "Generalization",
        "Perkiraan kemampuan model menerima perilaku wajar yang belum terlihat. "
        "Rendah berarti banyak bagian model jarang dilalui (cenderung overfitting).",
    ),
    (
        "simplicity",
        "Simplicity",
        "Kesederhanaan struktur berdasarkan derajat arc. "
        "Mendekati 1 berarti model lebih mudah dibaca.",
    ),
)

# Hanya diagnostik yang terbaca manusia; matriks/graf mentah WOFLAN tidak ditampilkan.
SHOWN_DIAGNOSTICS: tuple[str, ...] = (
    "diagnostic_messages",
    "dead_tasks",
    "uncovered_places_s_component",
    "uncovered_places_uniform",
    "uncovered_places_weighted",
    "not_well_handled_pairs",
    "locking_scenarios",
)

NOT_AVAILABLE: str = "N/A"
_PLACEHOLDER: str = "Belum ada hasil evaluasi."


def format_value(key: str, value: Any) -> str:
    """Teks nilai untuk tabel. ``None`` selalu N/A, bukan 0."""
    if value is None:
        return NOT_AVAILABLE
    if key == "soundness":
        return "Sound" if value else "Not Sound"
    return f"{float(value):.4f}"


class EvaluationPanel(QWidget):
    """Tampilan status soundness, empat metrik, penjelasan, dan diagnostik."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.status_label = QLabel(_PLACEHOLDER)
        self.status_label.setWordWrap(True)

        self.table = QTableWidget(len(ROWS), 3)
        self.table.setHorizontalHeaderLabels(["Dimensi", "Nilai", "Penjelasan"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.sectionResized.connect(lambda *_: self.table.resizeRowsToContents())
        for row, (_, title, explanation) in enumerate(ROWS):
            for col, text in enumerate((title, "", explanation)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                )
                self.table.setItem(row, col, item)

        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.comparison_table = QTableWidget()
        self.comparison_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.comparison_table.setVisible(False)

        layout = QVBoxLayout(self)
        layout.addWidget(self.status_label)
        layout.addWidget(self.comparison_table, 2)
        layout.addWidget(self.table, 3)
        layout.addWidget(QLabel("Diagnostik soundness dan pesan error:"))
        layout.addWidget(self.details, 1)
        self.clear()

    def value_text(self, key: str) -> str:
        """Teks nilai yang sedang tampil untuk satu dimensi."""
        row = [name for name, _, _ in ROWS].index(key)
        return self.table.item(row, 1).text()

    def clear(self) -> None:
        """Hapus seluruh hasil (dipanggil saat log, filter, atau model berubah)."""
        self.status_label.setText(_PLACEHOLDER)
        self.comparison_table.clear()
        self.comparison_table.setRowCount(0)
        self.comparison_table.setColumnCount(0)
        self.comparison_table.setVisible(False)
        self.table.setVisible(True)
        for row in range(len(ROWS)):
            self.table.item(row, 1).setText("-")
        self.details.clear()
        self.table.resizeRowsToContents()

    def set_evaluation(self, result: Mapping[str, Any] | None) -> None:
        """Tampilkan hasil ``evaluate_model``; hasil lama selalu dibuang dulu."""
        self.clear()
        if result is None:
            return

        for row, (key, _, _) in enumerate(ROWS):
            self.table.item(row, 1).setText(format_value(key, result.get(key)))

        errors = list(result.get("errors") or [])
        status = f"Soundness: {format_value('soundness', result.get('soundness'))}."
        if result.get("soundness") is False:
            status += (
                " Model tidak sound, sehingga nilai token-based replay perlu "
                "ditafsirkan dengan hati-hati."
            )
        if errors:
            status += f" {len(errors)} pemeriksaan gagal (lihat pesan di bawah)."
        self.status_label.setText(status)

        lines: list[str] = []
        diagnostics = result.get("diagnostics") or {}
        if isinstance(diagnostics, Mapping):
            shown = [key for key in SHOWN_DIAGNOSTICS if key in diagnostics]
            if shown:
                lines.append("Diagnostik soundness:")
                lines += [f"- {key}: {diagnostics[key]}" for key in shown]
        elif isinstance(diagnostics, (list, tuple)) and diagnostics:
            lines.append("Diagnostik soundness:")
            lines += [f"- {item}" for item in diagnostics]
        if errors:
            lines.append("Error:")
            lines += [f"- {message}" for message in errors]
        self.details.setPlainText("\n".join(lines))
        self.table.resizeRowsToContents()

    def set_comparison(self, comparison: Mapping[str, Any] | None) -> None:
        """Tampilkan metrik Alpha, Heuristics, dan Inductive berdampingan."""
        self.clear()
        if comparison is None:
            return
        algorithms = [str(item) for item in comparison.get("algorithms", [])]
        table = comparison.get("table") or {}
        metric_names = list(table)
        self.comparison_table.setRowCount(len(metric_names))
        self.comparison_table.setColumnCount(len(algorithms) + 1)
        self.comparison_table.setHorizontalHeaderLabels(["Metrik", *algorithms])
        self.comparison_table.verticalHeader().setVisible(False)
        for row, metric in enumerate(metric_names):
            self.comparison_table.setItem(row, 0, QTableWidgetItem(str(metric)))
            values = table.get(metric) or {}
            for col, algorithm in enumerate(algorithms, 1):
                value = values.get(algorithm)
                text = format_value(metric, value)
                self.comparison_table.setItem(row, col, QTableWidgetItem(text))
        self.comparison_table.resizeColumnsToContents()
        self.comparison_table.setVisible(True)
        self.table.setVisible(False)
        self.status_label.setText("Perbandingan evaluasi model pada log aktif.")

        details = comparison.get("details") or {}
        lines: list[str] = []
        for algorithm in algorithms:
            result = details.get(algorithm) or {}
            errors = result.get("errors") or []
            lines.append(f"{algorithm}: " + ("; ".join(str(error) for error in errors) if errors else "Tidak ada error."))
        self.details.setPlainText("\n".join(lines))
