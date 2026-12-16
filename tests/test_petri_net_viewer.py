"""Uji F10: render Petri net, zoom/fit, ekspor, dan pesan kegagalan."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re
import shutil
from weakref import ref

import pytest
from pm4py.objects.petri_net.obj import Marking, PetriNet
from pm4py.objects.petri_net.utils.petri_utils import add_arc_from_to
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

import src.petri_net_viewer as pnv
from src.discovery import discover_model
from src.petri_net_viewer import (
    GRAPHVIZ_MISSING,
    HINT_NO_MODEL,
    MAX_ZOOM,
    MIN_ZOOM,
    PetriNetRenderError,
    PetriNetViewer,
    describe_model,
    render_petri_net,
)

needs_dot = pytest.mark.skipif(shutil.which("dot") is None, reason="Graphviz (dot) tidak terpasang")

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def build_model() -> dict:
    """start -> Daftar -> p1 -> (Periksa | tau) -> end, ditulis tangan."""
    net = PetriNet("uji")
    start, p1, end = PetriNet.Place("start"), PetriNet.Place("p1"), PetriNet.Place("end")
    daftar = PetriNet.Transition("t_daftar", "Daftar")
    periksa = PetriNet.Transition("t_periksa", "Periksa")
    lewati = PetriNet.Transition("t_skip", None)  # transisi diam
    for place in (start, p1, end):
        net.places.add(place)
    for transition in (daftar, periksa, lewati):
        net.transitions.add(transition)
    add_arc_from_to(start, daftar, net)
    add_arc_from_to(daftar, p1, net)
    for transition in (periksa, lewati):
        add_arc_from_to(p1, transition, net)
        add_arc_from_to(transition, end, net)
    return {
        "net": net,
        "im": Marking({start: 1}),
        "fm": Marking({end: 1}),
        "metadata": {
            "algorithm": "inductive",
            "parameter": {"noise_threshold": 0.0},
            "case_count": 2,
            "event_count": 3,
        },
    }


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def dialogs(monkeypatch) -> list[tuple[str, str, str]]:
    shown: list[tuple[str, str, str]] = []
    for kind in ("critical", "information", "warning"):
        monkeypatch.setattr(
            QMessageBox,
            kind,
            staticmethod(lambda _p, title, text, _k=kind: shown.append((_k, title, text))),
        )
    return shown


@pytest.fixture
def viewer(app, dialogs):
    widget = PetriNetViewer()
    widget.resize(900, 600)
    yield widget
    widget.close()


@pytest.fixture
def no_dot(monkeypatch):
    monkeypatch.setattr(pnv.shutil, "which", lambda _name: None)


def svg_texts(svg: bytes) -> list[str]:
    return re.findall(r"<text[^>]*>([^<]*)</text>", svg.decode("utf-8"))


# ------------------------------------------------------------------ render
@needs_dot
def test_render_svg_shows_labels_and_markings() -> None:
    svg = render_petri_net(build_model(), "svg")
    texts = svg_texts(svg)
    assert svg.lstrip().startswith(b"<?xml")
    assert {"Daftar", "Periksa"} <= set(texts)
    assert texts.count("●") == 1  # token initial marking
    assert texts.count("■") == 1  # final marking


@needs_dot
def test_silent_transition_is_drawn_black_without_label() -> None:
    svg = render_petri_net(build_model(), "svg").decode("utf-8")
    nodes = re.findall(r'<g id="node\d+" class="node">(.*?)</g>', svg, flags=re.S)
    black = [n for n in nodes if 'fill="black"' in n and "<polygon" in n]
    assert len(black) == 1
    assert "<text" not in black[0]


@needs_dot
def test_render_png() -> None:
    assert render_petri_net(build_model(), "png").startswith(PNG_SIGNATURE)


@needs_dot
@pytest.mark.parametrize("algorithm", ["alpha", "inductive"])
def test_render_discovered_models(synthetic_df, algorithm) -> None:
    model = discover_model(synthetic_df, algorithm)
    texts = set(svg_texts(render_petri_net(model, "svg")))
    activities = {t.label for t in model["net"].transitions if t.label is not None}
    assert activities <= texts


@pytest.mark.parametrize(
    "model",
    [None, [], {"net": None, "im": None, "fm": None}, {"net": "bukan net", "im": 1, "fm": 1}],
)
def test_invalid_model_is_rejected(model) -> None:
    with pytest.raises(PetriNetRenderError, match="Model"):
        render_petri_net(model)


def test_unsupported_format_is_rejected() -> None:
    with pytest.raises(PetriNetRenderError, match="pdf"):
        render_petri_net(build_model(), "pdf")


def test_missing_graphviz_gives_instructions(no_dot) -> None:
    with pytest.raises(PetriNetRenderError) as info:
        render_petri_net(build_model())
    assert str(info.value) == GRAPHVIZ_MISSING
    assert "graphviz.org" in str(info.value) and "PATH" in str(info.value)


def test_describe_model() -> None:
    text = describe_model(build_model())
    assert text.startswith("Inductive Miner (noise_threshold = 0.0)")
    assert "3 place, 3 transisi (2 visible, 1 silent), 6 arc" in text
    assert "initial marking: start (1 token)" in text
    assert "final marking: end (1 token)" in text
    assert "log: 2 case, 3 event" in text


# ------------------------------------------------------------------ widget
def test_empty_viewer(viewer) -> None:
    assert not viewer.has_model()
    assert viewer.info_label.text() == HINT_NO_MODEL
    assert not viewer.btn_export.isEnabled()
    assert not viewer.btn_zoom_in.isEnabled()


@needs_dot
def test_set_model_shows_picture_and_summary(viewer) -> None:
    viewer.set_model(build_model())
    assert viewer.has_model()
    assert len(viewer.scene.items()) == 1
    assert "3 transisi (2 visible, 1 silent)" in viewer.info_label.text()
    assert viewer.btn_export.isEnabled()
    assert "silent" in viewer.legend_label.text()


@needs_dot
def test_set_rendered_uses_worker_output(viewer) -> None:
    model = build_model()
    viewer.set_rendered(model, render_petri_net(model))
    assert viewer.has_model()


@needs_dot
def test_closed_viewer_is_released_on_gui_thread(app) -> None:
    widget = PetriNetViewer()
    widget.set_model(build_model())
    assert widget.has_model()
    widget.close()
    viewer_ref = ref(widget)

    # Releasing the last reference must not leave the Qt widget for cyclic GC.
    del widget
    assert viewer_ref() is None


@needs_dot
def test_zoom_and_fit(viewer) -> None:
    viewer.set_model(build_model())
    fitted = viewer.zoom_factor()
    viewer.zoom_in()
    assert viewer.zoom_factor() == pytest.approx(fitted * 1.25)
    viewer.zoom_out()
    viewer.zoom_out()
    assert viewer.zoom_factor() == pytest.approx(fitted / 1.25)
    viewer.reset_zoom()
    assert viewer.zoom_factor() == pytest.approx(1.0)
    viewer.fit_to_view()
    assert viewer.zoom_factor() == pytest.approx(fitted)
    assert viewer.zoom_label.text() == f"{fitted:.0%}"


@needs_dot
def test_zoom_is_limited(viewer) -> None:
    viewer.set_model(build_model())
    for _ in range(60):
        viewer.zoom_in()
    assert viewer.zoom_factor() == pytest.approx(MAX_ZOOM)
    for _ in range(120):
        viewer.zoom_out()
    assert viewer.zoom_factor() == pytest.approx(MIN_ZOOM)


@needs_dot
def test_zoom_never_moves_in_the_wrong_direction(viewer) -> None:
    """Net besar di panel kecil: fit bisa < MIN_ZOOM; tombol tetap searah."""
    viewer.set_model(build_model())
    viewer.view.resetTransform()
    viewer.view.scale(MIN_ZOOM / 4, MIN_ZOOM / 4)
    tiny = viewer.zoom_factor()
    viewer.zoom_out()
    assert viewer.zoom_factor() == pytest.approx(tiny)
    viewer.zoom_in()
    assert viewer.zoom_factor() == pytest.approx(tiny * 1.25)


@needs_dot
def test_fit_keeps_whole_net_visible(viewer, app) -> None:
    viewer.resize(320, 260)  # lebih kecil dari gambar pada zoom 100%
    viewer.show()
    app.processEvents()
    viewer.set_model(build_model())
    app.processEvents()
    visible = viewer.view.mapToScene(viewer.view.viewport().rect()).boundingRect()
    assert viewer.zoom_factor() < 1.0
    assert visible.contains(viewer.scene.sceneRect())


@needs_dot
def test_clear_removes_picture(viewer) -> None:
    viewer.set_model(build_model())
    viewer.clear()
    assert not viewer.has_model()
    assert viewer.scene.items() == []
    assert viewer.info_label.text() == HINT_NO_MODEL
    assert not viewer.btn_export.isEnabled()


@needs_dot
def test_failed_render_does_not_keep_old_picture(viewer, monkeypatch) -> None:
    viewer.set_model(build_model())
    assert viewer.has_model()
    monkeypatch.setattr(pnv.shutil, "which", lambda _name: None)  # Graphviz "hilang"
    viewer.set_model(build_model())
    assert not viewer.has_model()
    assert viewer.scene.items() == []
    assert "Graphviz" in viewer.info_label.text()
    assert not viewer.btn_export.isEnabled()


def test_invalid_svg_is_reported(viewer) -> None:
    viewer.set_rendered(build_model(), b"bukan svg")
    assert not viewer.has_model()
    assert "SVG" in viewer.info_label.text()


def test_show_error(viewer) -> None:
    viewer.show_error("Discovery gagal.")
    assert viewer.info_label.text().endswith("Discovery gagal.")
    assert not viewer.has_model()


# ------------------------------------------------------------------ ekspor
@needs_dot
@pytest.mark.parametrize(("suffix", "signature"), [(".png", PNG_SIGNATURE), (".SVG", b"<?xml")])
def test_export_image(viewer, tmp_path, suffix, signature) -> None:
    viewer.set_model(build_model())
    saved = viewer.export_image(tmp_path / f"model{suffix}")
    assert saved.read_bytes().startswith(signature)


@needs_dot
def test_export_rejects_other_extension(viewer, tmp_path) -> None:
    viewer.set_model(build_model())
    with pytest.raises(PetriNetRenderError, match=r"\.png atau \.svg"):
        viewer.export_image(tmp_path / "model.jpg")
    assert list(tmp_path.iterdir()) == []


def test_export_without_model(viewer, tmp_path) -> None:
    with pytest.raises(PetriNetRenderError, match="Belum ada"):
        viewer.export_image(tmp_path / "model.png")


@needs_dot
def test_export_button_saves_file(viewer, tmp_path, monkeypatch, dialogs) -> None:
    viewer.set_model(build_model())
    target = tmp_path / "dari_tombol.png"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *_a, **_k: (str(target), ""))
    )
    viewer.btn_export.click()
    assert target.read_bytes().startswith(PNG_SIGNATURE)
    assert dialogs[-1][0] == "information"


@needs_dot
def test_export_button_cancel_writes_nothing(viewer, tmp_path, monkeypatch, dialogs) -> None:
    viewer.set_model(build_model())
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *_a, **_k: ("", "")))
    viewer.btn_export.click()
    assert list(tmp_path.iterdir()) == []
    assert dialogs == []


@needs_dot
def test_export_error_is_shown(viewer, tmp_path, monkeypatch, dialogs) -> None:
    viewer.set_model(build_model())
    blocked = tmp_path / "terkunci.png"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *_a, **_k: (str(blocked), ""))
    )
    monkeypatch.setattr(
        pnv.Path, "write_bytes", lambda *_a, **_k: (_ for _ in ()).throw(PermissionError())
    )
    viewer.btn_export.click()
    assert dialogs[-1][0] == "critical"
    assert "terkunci.png" in dialogs[-1][2]


def test_export_png_falls_back_to_svg_when_dot_lacks_png(viewer, tmp_path, monkeypatch) -> None:
    svg = (
        b"<?xml version='1.0' encoding='UTF-8'?>"
        b"<svg xmlns='http://www.w3.org/2000/svg' width='120pt' height='60pt'>"
        b"<rect width='120' height='60' fill='white'/>"
        b"<text x='20' y='35'>Leucocytes</text></svg>"
    )
    viewer.set_rendered(build_model(), svg)

    def fail_png(_model, fmt="svg"):
        raise PetriNetRenderError('Format: "png" not recognized')

    monkeypatch.setattr(pnv, "render_petri_net", fail_png)
    saved = viewer.export_image(tmp_path / "fallback.png")
    assert saved.read_bytes().startswith(PNG_SIGNATURE)
