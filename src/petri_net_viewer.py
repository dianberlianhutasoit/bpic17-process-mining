"""F10 - Visualisasi Petri net hasil discovery (place, transition, arc, marking).

Gambar dibuat oleh visualizer Petri net PM4Py (Graphviz ``dot``) sebagai SVG,
lalu ditampilkan di ``QGraphicsView`` agar tetap tajam saat diperbesar.

Modul ini tidak menjalankan discovery. Ia hanya menampilkan dict hasil
``discover_model`` (kunci ``net``, ``im``, ``fm``, ``metadata``).

    render_petri_net(model, fmt="svg") -> bytes     # tanpa GUI, aman di worker
    PetriNetViewer.set_model(model)                 # render lalu tampilkan
    PetriNetViewer.set_rendered(model, svg_bytes)   # tampilkan hasil render worker
    PetriNetViewer.show_error(message)              # tampilkan kegagalan, gambar lama dihapus
    PetriNetViewer.clear()
    PetriNetViewer.export_image(path)               # .png atau .svg
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from weakref import ref

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QPainter, QWheelEvent
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QGraphicsSvgItem
from PySide6.QtWidgets import (
    QFileDialog,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

EXPORT_FORMATS = ("png", "svg")
ALGORITHM_NAMES = {
    "alpha": "Alpha Miner",
    "heuristics": "Heuristics Miner",
    "inductive": "Inductive Miner",
}

HINT_NO_MODEL = "Belum ada model. Jalankan discovery untuk menampilkan Petri net."
LEGEND = (
    "Legenda: lingkaran = place; kotak berlabel = transisi aktivitas; "
    "kotak hitam = transisi diam (silent, tanpa aktivitas); "
    "● = token initial marking; ■ = final marking (place berlingkar ganda)."
)
GRAPHVIZ_MISSING = (
    "Graphviz (program 'dot') tidak ditemukan, sehingga Petri net tidak dapat digambar. "
    "Pasang Graphviz dari https://graphviz.org/download/, tambahkan folder 'bin'-nya "
    "ke PATH, lalu buka ulang aplikasi."
)

MIN_ZOOM = 0.05
MAX_ZOOM = 20.0
ZOOM_STEP = 1.25
MAX_PNG_DIMENSION = 8192


class PetriNetRenderError(RuntimeError):
    """Petri net tidak dapat digambar atau diekspor; pesannya siap ditampilkan."""


# ----------------------------------------------------------------- tanpa GUI
def _check_model(model: Any) -> tuple[Any, Any, Any]:
    if not isinstance(model, Mapping):
        raise PetriNetRenderError("Model tidak valid: hasil discovery harus berupa dict.")
    missing = [key for key in ("net", "im", "fm") if model.get(key) is None]
    if missing:
        raise PetriNetRenderError(f"Model tidak lengkap: kunci {', '.join(missing)} tidak ada.")
    net = model["net"]
    if not hasattr(net, "places") or not hasattr(net, "transitions"):
        raise PetriNetRenderError("Model tidak valid: 'net' bukan Petri net PM4Py.")
    return net, model["im"], model["fm"]


def render_petri_net(model: Mapping[str, Any], fmt: str = "svg") -> bytes:
    """Gambar Petri net dengan visualizer PM4Py dan kembalikan isi file-nya.

    Tidak menyentuh GUI, sehingga aman dipanggil di worker thread.

    Raises
    ------
    PetriNetRenderError
        Model tidak valid, format tidak didukung, Graphviz tidak ada, atau gagal.
    """
    fmt = str(fmt).lower().lstrip(".")
    if fmt not in EXPORT_FORMATS:
        raise PetriNetRenderError(
            f"Format '{fmt}' tidak didukung. Pilihan: {', '.join(EXPORT_FORMATS)}."
        )
    net, im, fm = _check_model(model)
    if shutil.which("dot") is None:
        raise PetriNetRenderError(GRAPHVIZ_MISSING)

    import graphviz
    from pm4py.visualization.petri_net import visualizer

    params = visualizer.Variants.WO_DECORATION.value.Parameters
    try:
        gviz = visualizer.apply(net, im, fm, parameters={params.FORMAT: fmt})
        data = gviz.pipe(format=fmt)
    except graphviz.ExecutableNotFound as exc:
        raise PetriNetRenderError(GRAPHVIZ_MISSING) from exc
    except Exception as exc:  # noqa: BLE001 - semua kegagalan dilaporkan ke pengguna
        raise PetriNetRenderError(
            f"Petri net gagal digambar: {type(exc).__name__}: {exc}"
        ) from exc
    if not data:
        raise PetriNetRenderError("Petri net gagal digambar: Graphviz tidak menghasilkan output.")
    return data


def _svg_to_png(svg: bytes, renderer: QSvgRenderer | None = None) -> bytes:
    """Rasterisasi SVG Petri net yang sudah dirender menjadi byte PNG via Qt."""
    svg_renderer = (
        renderer if renderer is not None and renderer.isValid() else QSvgRenderer(QByteArray(svg))
    )
    if not svg_renderer.isValid():
        raise PetriNetRenderError("Petri net gagal diekspor: hasil render SVG tidak valid.")
    size = svg_renderer.defaultSize()
    if not size.isValid() or size.width() <= 0 or size.height() <= 0:
        size = svg_renderer.viewBoxF().size().toSize()
    if size.width() <= 0 or size.height() <= 0:
        raise PetriNetRenderError("Petri net gagal diekspor: ukuran gambar SVG kosong.")

    max_side = max(size.width(), size.height())
    if max_side * 2 <= MAX_PNG_DIMENSION:
        target_size = size * 2
    elif max_side > MAX_PNG_DIMENSION:
        scale = MAX_PNG_DIMENSION / max_side
        target_size = QSize(
            max(1, round(size.width() * scale)), max(1, round(size.height() * scale))
        )
    else:
        target_size = size

    image = QImage(target_size, QImage.Format.Format_ARGB32)
    if image.isNull():
        raise PetriNetRenderError("Petri net gagal diekspor: tidak cukup memori untuk gambar PNG.")
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    painter.setRenderHints(
        QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
    )
    svg_renderer.render(painter)
    painter.end()

    buf = QBuffer()
    if not buf.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(buf, "PNG"):
        raise PetriNetRenderError("Petri net gagal diekspor ke format PNG.")
    data = bytes(buf.data())
    if not data:
        raise PetriNetRenderError("Petri net gagal diekspor: output PNG kosong.")
    return data


def _format_marking(marking: Any) -> str:
    items = getattr(marking, "items", None)
    if items is None:
        return str(marking)
    parts = [f"{getattr(place, 'name', place)} ({count} token)" for place, count in items()]
    return ", ".join(parts) if parts else "(kosong)"


def describe_model(model: Mapping[str, Any]) -> str:
    """Ringkasan satu baris: algoritma, ukuran net, marking, dan log yang dipakai."""
    net, im, fm = _check_model(model)
    meta = model.get("metadata") or {}
    algorithm = str(meta.get("algorithm", ""))
    name = ALGORITHM_NAMES.get(algorithm, algorithm or "Model")
    params = meta.get("parameter") or {}
    if params:
        name += " (" + ", ".join(f"{k} = {v}" for k, v in params.items()) + ")"
    silent = sum(1 for t in net.transitions if t.label is None)
    visible = len(net.transitions) - silent
    parts = [
        name,
        f"{len(net.places)} place, {len(net.transitions)} transisi "
        f"({visible} visible, {silent} silent), {len(net.arcs)} arc",
        f"initial marking: {_format_marking(im)}",
        f"final marking: {_format_marking(fm)}",
    ]
    if "case_count" in meta and "event_count" in meta:
        parts.append(f"log: {meta['case_count']:,} case, {meta['event_count']:,} event")
    return " | ".join(parts)


# ----------------------------------------------------------------------- GUI
class _ZoomView(QGraphicsView):
    """QGraphicsView dengan zoom Ctrl+scroll dan geser dengan seret mouse."""

    def __init__(self, viewer: PetriNetViewer) -> None:
        super().__init__(viewer)
        # Let Qt own the view without a Python cycle that a worker's GC can collect.
        self._viewer = ref(viewer)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(Qt.GlobalColor.white)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - nama Qt
        viewer = self._viewer()
        if viewer is not None and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y() > 0:
                viewer.zoom_in()
            elif event.angleDelta().y() < 0:
                viewer.zoom_out()
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - nama Qt
        super().resizeEvent(event)
        viewer = self._viewer()
        if viewer is not None:
            viewer._refit_if_auto()


class PetriNetViewer(QWidget):
    """Menampilkan satu Petri net (net, initial marking, final marking)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._model: Mapping[str, Any] | None = None
        self._svg: bytes | None = None
        self._renderer: QSvgRenderer | None = None
        self._item: QGraphicsSvgItem | None = None
        self._auto_fit = True

        self.info_label = QLabel()
        self.info_label.setWordWrap(True)
        self.info_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.legend_label = QLabel(LEGEND)
        self.legend_label.setWordWrap(True)

        self.btn_zoom_in = QPushButton("Perbesar (+)")
        self.btn_zoom_out = QPushButton("Perkecil (-)")
        self.btn_fit = QPushButton("Pas ke layar")
        self.btn_actual = QPushButton("100%")
        self.btn_export = QPushButton("Ekspor gambar (PNG/SVG)...")
        self.zoom_label = QLabel()
        self.btn_zoom_in.clicked.connect(self.zoom_in)
        self.btn_zoom_out.clicked.connect(self.zoom_out)
        self.btn_fit.clicked.connect(self.fit_to_view)
        self.btn_actual.clicked.connect(self.reset_zoom)
        self.btn_export.clicked.connect(self._on_export_clicked)

        self.scene = QGraphicsScene(self)
        self.view = _ZoomView(self)
        self.view.setScene(self.scene)

        tools = QHBoxLayout()
        for widget in (self.btn_zoom_in, self.btn_zoom_out, self.btn_fit, self.btn_actual):
            tools.addWidget(widget)
        tools.addWidget(self.zoom_label)
        tools.addStretch(1)
        tools.addWidget(self.btn_export)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>Petri net</h2>"))
        layout.addWidget(self.info_label)
        layout.addLayout(tools)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.legend_label)

        self.clear()

    # ------------------------------------------------------------- status
    def has_model(self) -> bool:
        return self._item is not None

    def zoom_factor(self) -> float:
        return self.view.transform().m11()

    def _set_buttons(self) -> None:
        shown = self.has_model()
        for button in (self.btn_zoom_in, self.btn_zoom_out, self.btn_fit, self.btn_actual):
            button.setEnabled(shown)
        self.btn_export.setEnabled(shown)
        self.zoom_label.setText(f"{self.zoom_factor():.0%}" if shown else "")

    def _drop_picture(self) -> None:
        self.scene.clear()
        self._item = None
        self._renderer = None
        self._svg = None
        self._model = None
        self.view.resetTransform()
        self._auto_fit = True

    # -------------------------------------------------------------- kontrak
    def clear(self) -> None:
        """Kosongkan tampilan, misalnya saat dataset atau filter berubah."""
        self._drop_picture()
        self.info_label.setText(HINT_NO_MODEL)
        self._set_buttons()

    def show_error(self, message: str) -> None:
        """Tampilkan kegagalan; gambar model sebelumnya dihapus agar tidak dikira hasil baru."""
        self._drop_picture()
        self.info_label.setText(f"Petri net tidak dapat ditampilkan. {message}")
        self._set_buttons()

    def set_model(self, model: Mapping[str, Any]) -> None:
        """Gambar lalu tampilkan model. Menahan GUI selama render (sekitar 1-8 detik)."""
        try:
            svg = render_petri_net(model, "svg")
        except PetriNetRenderError as exc:
            self.show_error(str(exc))
            return
        self.set_rendered(model, svg)

    def set_rendered(self, model: Mapping[str, Any], svg: bytes) -> None:
        """Tampilkan SVG hasil ``render_petri_net`` yang sudah dibuat di worker."""
        try:
            summary = describe_model(model)
        except PetriNetRenderError as exc:
            self.show_error(str(exc))
            return
        renderer = QSvgRenderer(QByteArray(bytes(svg or b"")))
        if not renderer.isValid():
            self.show_error("Hasil render bukan SVG yang valid.")
            return

        self._drop_picture()
        self._model = model
        self._svg = bytes(svg)
        self._renderer = renderer
        self._item = QGraphicsSvgItem()
        self._item.setSharedRenderer(renderer)
        self.scene.addItem(self._item)
        self.scene.setSceneRect(self._item.boundingRect())
        self.info_label.setText(summary)
        self.fit_to_view()

    # ----------------------------------------------------------------- zoom
    def _apply_zoom(self, factor: float) -> None:
        if not self.has_model():
            return
        current = self.zoom_factor()
        # Batas hanya menahan langkah, tidak membalik arah: bila "Pas ke layar"
        # menghasilkan zoom < MIN_ZOOM (net besar), "Perkecil" tidak boleh memperbesar.
        if factor >= 1:
            target = min(current * factor, max(MAX_ZOOM, current))
        else:
            target = max(current * factor, min(MIN_ZOOM, current))
        if current > 0:
            self.view.scale(target / current, target / current)
        self._auto_fit = False
        self._set_buttons()

    def zoom_in(self) -> None:
        self._apply_zoom(ZOOM_STEP)

    def zoom_out(self) -> None:
        self._apply_zoom(1 / ZOOM_STEP)

    def reset_zoom(self) -> None:
        if self.has_model():
            self.view.resetTransform()
            self._auto_fit = False
            self._set_buttons()

    def fit_to_view(self) -> None:
        """Perkecil/perbesar agar seluruh Petri net terlihat."""
        if not self.has_model():
            return
        self.view.resetTransform()
        self.view.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)
        if self.zoom_factor() > MAX_ZOOM:
            self.view.resetTransform()
            self.view.scale(MAX_ZOOM, MAX_ZOOM)
        self._auto_fit = True
        self._set_buttons()

    def _refit_if_auto(self) -> None:
        if self._auto_fit and self.has_model():
            self.fit_to_view()

    # --------------------------------------------------------------- ekspor
    def export_image(self, path: str | Path) -> Path:
        """Simpan Petri net yang sedang tampil sebagai PNG atau SVG (dari ekstensi)."""
        if not self.has_model() or self._model is None:
            raise PetriNetRenderError("Belum ada Petri net yang ditampilkan untuk diekspor.")
        target = Path(path)
        fmt = target.suffix.lower().lstrip(".")
        if fmt not in EXPORT_FORMATS:
            raise PetriNetRenderError(
                f"Ekstensi '{target.suffix or '(kosong)'}' tidak didukung. Gunakan .png atau .svg."
            )
        if fmt == "svg":
            data = self._svg if self._svg else render_petri_net(self._model, "svg")
        else:
            try:
                data = render_petri_net(self._model, "png")
            except PetriNetRenderError:
                if not self._svg:
                    raise
                data = _svg_to_png(self._svg, self._renderer)
        try:
            target.write_bytes(data)
        except PermissionError as exc:
            raise PetriNetRenderError(
                f"Tidak bisa menulis {target.name}: file sedang dibuka aplikasi lain "
                "atau folder tidak boleh ditulisi."
            ) from exc
        except OSError as exc:
            raise PetriNetRenderError(f"Tidak bisa menulis {target}: {exc}") from exc
        return target

    def _default_export_name(self) -> str:
        meta = (self._model or {}).get("metadata") or {}
        return f"petri_net_{meta.get('algorithm') or 'model'}.png"

    def _on_export_clicked(self) -> None:
        if not self.has_model():
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Ekspor Petri net",
            str(Path.home() / self._default_export_name()),
            "PNG (*.png);;SVG (*.svg)",
        )
        if not path:
            return
        try:
            saved = self.export_image(path)
        except PetriNetRenderError as exc:
            QMessageBox.critical(self, "Ekspor gagal", str(exc))
            return
        QMessageBox.information(self, "Ekspor selesai", f"Petri net disimpan ke:\n{saved}")
