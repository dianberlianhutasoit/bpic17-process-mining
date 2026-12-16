"""Regression Tahap 2: log aktif dari filter mengalir ke semua modul.

Alur yang diuji (tanpa MainWindow; itu menyusul setelah GUI Tahap 2 di-merge):
original_df -> rantai filter (AND) -> active_df -> statistik, Case Explorer,
discovery, evaluasi, Petri net viewer, ekspor.

Tiga lapis:
1. Log sintetis (selalu jalan).
2. Sepsis Cases (jalan bila file XES atau XES.GZ tersedia di ``data/``).
   Evaluasi kualitas model ~2 menit, jadi butuh ``RUN_STAGE2_FULL=1``.
3. BPIC17 (butuh ``RUN_BPIC17_FULL=1``; impor ~90 detik): angka Tahap 1
   direproduksi lewat filter generik.

Expected Sepsis dihitung ulang dengan pandas biasa (lihat docs/stage2_test_report.md),
bukan disalin dari output filter engine.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re
import shutil
from pathlib import Path

import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication

from src.case_explorer import CaseExplorerWidget
from src.constants import COL_ACTIVITY, COL_CASE_ID
from src.data_loader import EventLogLoadError, load_xes
from src.discovery import DiscoveryError, discover_model
from src.evaluation import evaluate_model
from src.exporter import (
    NO_FILTER,
    describe_filters,
    export_filter_result_csv,
    export_statistics_csv,
)
from src.filter_engine import apply_filter
from src.overview import compute_overview
from src.petri_net_viewer import PetriNetViewer, describe_model, render_petri_net

needs_dot = pytest.mark.skipif(shutil.which("dot") is None, reason="Graphviz (dot) tidak terpasang")

SEPSIS_PATH = Path("data/Sepsis Cases - Event Log.xes")
if not SEPSIS_PATH.exists():
    SEPSIS_PATH = Path("data/Sepsis Cases - Event Log.xes.gz")
BPIC_PATHS = (
    Path("data/BPI Challenge 2017.xes.gz"),
    Path("data/BPI_Challenge_2017.xes.gz"),
    Path("data/BPI_Challenge_2017.xes"),
)


# ------------------------------------------------------------------ helper
def apply_chain(original: pd.DataFrame, specs: list[dict]) -> tuple[pd.DataFrame, dict | None]:
    """Pola AppState dari docs/stage2_filter_report.md bagian 7 (dipakai GUI Nata)."""
    total = original[COL_CASE_ID].nunique()
    active, last = original, None
    for spec in specs:
        last = apply_filter(active, spec, original_case_count=total)
        active = last["filtered_df"]
    return active, last


def case_set(df: pd.DataFrame) -> set[str]:
    return set(df[COL_CASE_ID].astype(str))


def read_csv(path: str | Path) -> pd.DataFrame:
    return pd.read_csv(path, encoding="utf-8-sig")


def listed(explorer: CaseExplorerWidget) -> list[str]:
    return explorer.case_table.model().dataframe[COL_CASE_ID].tolist()


def svg_texts(svg: bytes) -> set[str]:
    return set(re.findall(r"<text[^>]*>([^<]*)</text>", svg.decode("utf-8")))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def explorer(app):
    widget = CaseExplorerWidget()
    yield widget
    widget.close()


# =============================================================== 1. sintetis
CHAIN = [
    {"type": "contains", "activity": "Review"},
    {"type": "repeated", "activity": "Review", "min_count": 2, "lifecycle": "complete"},
]
CHAIN_NAME = "contains 'Review' AND repeated 'Review' >= 2x (lifecycle complete)"


def test_contains_works_for_every_activity_in_the_log(synthetic_df) -> None:
    # Tidak ada nama aktivitas yang di-hard-code: semua diambil dari log.
    for activity in synthetic_df[COL_ACTIVITY].unique():
        expected = set(synthetic_df.loc[synthetic_df[COL_ACTIVITY] == activity, COL_CASE_ID])
        result = apply_filter(synthetic_df, {"type": "contains", "activity": activity})
        assert set(result["case_ids"]) == expected, activity


def test_chain_keeps_whole_traces_and_reset_restores_original(synthetic_df) -> None:
    active, last = apply_chain(synthetic_df, CHAIN)
    assert last["case_ids"] == ["C05", "C06", "C07"]
    expected_rows = synthetic_df[synthetic_df[COL_CASE_ID].isin(last["case_ids"])]
    assert len(active) == len(expected_rows) == 9  # trace utuh, bukan hanya event Review
    assert last["summary"]["denominator_cases"] == 14
    assert last["summary"]["percentage"] == pytest.approx(21.4286)
    assert last["summary"]["percentage_of_input"] == pytest.approx(60.0)

    reset, none = apply_chain(synthetic_df, [])
    assert none is None and reset is synthetic_df


def test_active_log_is_the_same_everywhere(synthetic_df, explorer, tmp_path) -> None:
    active, last = apply_chain(synthetic_df, CHAIN)
    ids = last["case_ids"]

    stats = compute_overview(active)
    assert stats["summary"]["total_cases"] == len(ids)

    explorer.set_log(active, f"Filter: {describe_filters(CHAIN)}.")
    assert listed(explorer) == ids
    assert explorer.log_label.text() == (
        f"Log aktif: {len(ids)} case, {len(active)} event. Filter: {CHAIN_NAME}."
    )

    for algorithm in ("alpha", "inductive"):
        model = discover_model(active, algorithm)
        assert (model["metadata"]["case_count"], model["metadata"]["event_count"]) == (3, 9)
        labels = {t.label for t in model["net"].transitions if t.label is not None}
        assert labels == set(active[COL_ACTIVITY])

    stat_files = export_statistics_csv(stats, tmp_path / "s.csv", dataset="Sintetis", filters=CHAIN)
    filter_files = export_filter_result_csv(last, tmp_path / "f.csv", dataset="Sintetis", filters=CHAIN)
    metrics = read_csv(stat_files[0]).set_index("metrik")
    assert int(metrics.loc["Jumlah case", "nilai"]) == len(ids)
    assert read_csv(filter_files[0]).loc[0, "case_lolos"] == len(ids)
    assert read_csv(filter_files[1])[COL_CASE_ID].tolist() == ids
    assert len(read_csv(filter_files[3])) == len(active)
    assert (read_csv(filter_files[0])["filter"] == CHAIN_NAME).all()


@needs_dot
def test_viewer_shows_model_of_active_log(synthetic_df, app) -> None:
    active, _ = apply_chain(synthetic_df, CHAIN)
    model = discover_model(active, "inductive")
    assert set(active[COL_ACTIVITY]) <= svg_texts(render_petri_net(model))

    viewer = PetriNetViewer()
    viewer.set_model(model)
    assert viewer.has_model() and "log: 3 case, 9 event" in viewer.info_label.text()
    viewer.clear()  # dataset diganti / filter di-reset
    assert not viewer.has_model()
    viewer.close()


def test_empty_filter_result_is_handled_by_every_module(synthetic_df, explorer, tmp_path) -> None:
    active, last = apply_chain(synthetic_df, [{"type": "ends_with", "activity": "Submit"}])
    assert last["summary"]["matching_cases"] == 0 and active.empty

    explorer.set_log(active)
    assert listed(explorer) == [] and explorer.count_label.text().startswith("0 case")

    written = export_filter_result_csv(last, tmp_path / "f.csv", dataset="Sintetis")
    assert read_csv(written[0]).loc[0, "case_lolos"] == 0
    with pytest.raises(DiscoveryError, match="kosong"):
        discover_model(active, "alpha")


def test_identical_timestamps_follow_xes_order_in_filter_and_explorer(synthetic_df, explorer) -> None:
    # C10: B lalu A pada detik yang sama; C11: A lalu B pada detik yang sama.
    result = apply_filter(synthetic_df, {"type": "eventually", "activity": "A", "second_activity": "B"})
    assert result["case_ids"] == ["C08", "C11"]
    ends_a = apply_filter(synthetic_df, {"type": "ends_with", "activity": "A"})["case_ids"]
    ends_b = apply_filter(synthetic_df, {"type": "ends_with", "activity": "B"})["case_ids"]
    assert "C10" in ends_a and "C11" in ends_b
    assert "C10" not in ends_b and "C11" not in ends_a

    explorer.set_log(synthetic_df)
    for case_id, order in (("C10", ["B", "A"]), ("C11", ["A", "B"])):
        explorer.open_case(case_id)
        assert explorer.trace_table.model().dataframe[COL_ACTIVITY].tolist() == order


def test_log_without_resource_still_works(synthetic_df, explorer, tmp_path) -> None:
    no_resource = synthetic_df.drop(columns=["org:resource"])
    with pytest.raises(ValueError, match="org:resource"):
        apply_filter(no_resource, {"type": "same_resource", "activity": "Review", "min_count": 2})

    active, last = apply_chain(no_resource, CHAIN)
    assert last["case_ids"] == ["C05", "C06", "C07"]
    explorer.set_log(active)
    assert listed(explorer) == last["case_ids"]
    assert discover_model(active, "inductive")["metadata"]["case_count"] == 3
    written = export_statistics_csv(compute_overview(active), tmp_path / "s.csv", dataset="X")
    metrics = read_csv(written[0]).set_index("metrik")["nilai"]
    assert int(metrics["Jumlah case"]) == 3
    assert pd.isna(metrics["Resource unik"])  # kosong, bukan 0 palsu


def test_synthetic_xes_file_gives_same_result_as_dataframe(synthetic_xes_path, synthetic_df) -> None:
    loaded = load_xes(synthetic_xes_path).dataframe
    assert case_set(loaded) == case_set(synthetic_df)
    assert len(loaded) == len(synthetic_df)
    _, from_file = apply_chain(loaded, CHAIN)
    _, from_frame = apply_chain(synthetic_df, CHAIN)
    assert from_file["case_ids"] == from_frame["case_ids"]



# ------------------------------------------------------ import gagal
def _variant(source: Path, target: Path, drop: tuple[str, ...] = (), cut: int | None = None) -> Path:
    """Salinan XES sintetis tanpa baris atribut tertentu, atau dipotong agar rusak."""
    lines = source.read_text(encoding="utf-8").splitlines()
    lines = [line for line in lines if not any(f'key="{key}"' in line for key in drop)]
    target.write_text("\n".join(lines[:cut] if cut else lines), encoding="utf-8")
    return target


@pytest.mark.parametrize(
    ("name", "drop", "cut", "mention"),
    [
        ("rusak.xes", (), 40, "rusak.xes"),
        ("tanpa_timestamp.xes", ("time:timestamp",), None, "time:timestamp"),
        ("bukan_xes.csv", (), None, ".xes"),
        ("kosong.xes", (), None, "0 byte"),
    ],
)
def test_failed_import_gives_clear_message_and_keeps_active_log(
    synthetic_xes_path, synthetic_df, explorer, app, tmp_path, name, drop, cut, mention
) -> None:
    # Log aktif dan model lama sudah tampil sebelum impor file yang gagal.
    active, last = apply_chain(synthetic_df, CHAIN)
    explorer.set_log(active)
    viewer = PetriNetViewer()
    viewer.set_rendered(discover_model(active, "alpha"), b"<svg xmlns='http://www.w3.org/2000/svg'/>")

    bad = tmp_path / name
    if name == "kosong.xes":
        bad.write_bytes(b"")
    else:
        _variant(synthetic_xes_path, bad, drop, cut)
    with pytest.raises(EventLogLoadError) as info:  # satu kelas error untuk ditangkap GUI
        load_xes(bad)
    assert mention in str(info.value)

    assert listed(explorer) == last["case_ids"]
    assert viewer.has_model()
    viewer.close()


def test_log_without_lifecycle_and_resource_loads_with_warnings(synthetic_xes_path, tmp_path) -> None:
    path = _variant(synthetic_xes_path, tmp_path / "minimal.xes", drop=("lifecycle:transition", "org:resource"))
    loaded = load_xes(path)
    assert loaded.status == "loaded_with_warnings"
    assert any("lifecycle:transition" in w for w in loaded.warnings)
    assert any("org:resource" in w for w in loaded.warnings)

    df = loaded.dataframe
    assert apply_filter(df, {"type": "contains", "activity": "Review"})["case_ids"] == [
        "C01", "C02", "C05", "C06", "C07"]
    # Filter yang butuh lifecycle ditolak dengan pesan; tanpa lifecycle tetap jalan.
    with pytest.raises(ValueError, match="lifecycle:transition"):
        apply_filter(df, {"type": "repeated", "activity": "Review", "min_count": 2, "lifecycle": "complete"})
    repeated = apply_filter(df, {"type": "repeated", "activity": "Review", "min_count": 2, "lifecycle": None})
    assert repeated["case_ids"] == ["C05", "C06", "C07"]
    assert discover_model(df, "inductive")["metadata"]["case_count"] == 14


# ------------------------------------------------------ pergantian model
@needs_dot
def test_switching_model_replaces_picture_and_summary(synthetic_df, app, tmp_path) -> None:
    viewer = PetriNetViewer()
    alpha, inductive = (discover_model(synthetic_df, a) for a in ("alpha", "inductive"))
    silent = sum(t.label is None for t in inductive["net"].transitions)
    assert silent > 0 and all(t.label is not None for t in alpha["net"].transitions)

    viewer.set_model(alpha)
    assert viewer.info_label.text().startswith("Alpha Miner")
    viewer.export_image(tmp_path / "alpha.svg")

    viewer.set_model(inductive)
    assert viewer.info_label.text().startswith("Inductive Miner (noise_threshold = 0.0)")
    assert f" visible, {silent} silent)" in viewer.info_label.text()
    assert len(viewer.scene.items()) == 1  # gambar lama tidak menumpuk
    viewer.export_image(tmp_path / "inductive.svg")

    def black_nodes(path: Path) -> int:
        svg = path.read_text(encoding="utf-8")
        nodes = re.findall(r'<g id="node\d+" class="node">(.*?)</g>', svg, flags=re.S)
        return sum('fill="black"' in n and "<polygon" in n for n in nodes)

    assert black_nodes(tmp_path / "alpha.svg") == 0
    assert black_nodes(tmp_path / "inductive.svg") == silent
    viewer.close()


@needs_dot
def test_new_filter_clears_old_model_before_new_discovery(synthetic_df, app) -> None:
    viewer = PetriNetViewer()
    viewer.set_model(discover_model(synthetic_df, "inductive"))
    assert "log: 14 case, 38 event" in viewer.info_label.text()

    active, _ = apply_chain(synthetic_df, CHAIN)  # filter berubah: model lama tidak berlaku
    viewer.clear()
    assert not viewer.has_model() and not viewer.btn_export.isEnabled()
    viewer.set_model(discover_model(active, "inductive"))
    assert "log: 3 case, 9 event" in viewer.info_label.text()
    viewer.close()

# ================================================================ 2. Sepsis
needs_sepsis = pytest.mark.skipif(not SEPSIS_PATH.exists(), reason=f"{SEPSIS_PATH} tidak ada")
needs_full = pytest.mark.skipif(
    os.environ.get("RUN_STAGE2_FULL") != "1",
    reason="Set RUN_STAGE2_FULL=1 untuk evaluasi kualitas model Sepsis (~2 menit).",
)
SEPSIS_CASES = 1050

# (spec, case lolos, event lolos, persentase dari 1.050, mean cycle time hari)
SEPSIS_FILTERS = {
    "contains Admission IC": (
        {"type": "contains", "activity": "Admission IC"}, 110, 3544, 10.4762, 51.7910),
    "ends_with Release A": (
        {"type": "ends_with", "activity": "Release A"}, 393, 6041, 37.4286, 6.6646),
    "ends_with Return ER": (
        {"type": "ends_with", "activity": "Return ER"}, 291, 5332, 27.7143, 89.7658),
    "repeated Admission NC >= 2": (
        {"type": "repeated", "activity": "Admission NC", "min_count": 2, "lifecycle": "complete"},
        313, 6223, 29.8095, 37.2751),
    "eventually ER Registration -> IV Antibiotics": (
        {"type": "eventually", "activity": "ER Registration", "second_activity": "IV Antibiotics"},
        821, 13291, 78.1905, 32.2561),
    "eventually IV Antibiotics -> ER Registration": (
        {"type": "eventually", "activity": "IV Antibiotics", "second_activity": "ER Registration"},
        2, 32, 0.1905, 30.3485),
}
SEPSIS_CHAIN = [SEPSIS_FILTERS["contains Admission IC"][0], SEPSIS_FILTERS["ends_with Release A"][0]]

# Laporan Tio (docs/stage2_discovery_eval.md bagian 3).
SEPSIS_MODELS = {
    "alpha": ("6 place, 16 transisi (16 visible, 0 silent), 34 arc",
              {"fitness": 0.2659, "precision": 0.4426, "generalization": 0.9132, "simplicity": 0.4783}),
    "inductive": ("39 place, 50 transisi (16 visible, 34 silent), 116 arc",
                  {"fitness": 1.0, "precision": 0.2576, "generalization": 0.9025, "simplicity": 0.6224}),
}


@pytest.fixture(scope="module")
def sepsis() -> pd.DataFrame:
    if not SEPSIS_PATH.exists():
        pytest.skip(f"{SEPSIS_PATH} tidak ada")
    return load_xes(SEPSIS_PATH).dataframe


@needs_sepsis
def test_sepsis_overview(sepsis) -> None:
    summary = compute_overview(sepsis)["summary"]
    assert (summary["total_cases"], summary["total_events"], summary["unique_activities"]) == (
        SEPSIS_CASES, 15214, 16)
    assert summary["mean_cycle_time_days"] == pytest.approx(28.4691, abs=1e-4)
    assert summary["median_cycle_time_days"] == pytest.approx(5.3434, abs=1e-4)
    assert "org:resource" not in sepsis.columns and "org:group" in sepsis.columns


@needs_sepsis
@pytest.mark.parametrize("name", list(SEPSIS_FILTERS))
def test_sepsis_filters(sepsis, name) -> None:
    spec, cases, events, percentage, mean_days = SEPSIS_FILTERS[name]
    summary = apply_filter(sepsis, spec, original_case_count=SEPSIS_CASES)["summary"]
    assert (summary["matching_cases"], summary["filtered_events"]) == (cases, events)
    assert summary["percentage"] == pytest.approx(percentage, abs=1e-4)
    assert summary["mean_cycle_time_days"] == pytest.approx(mean_days, abs=1e-4)


@needs_sepsis
def test_sepsis_chain_uses_original_denominator(sepsis) -> None:
    active, last = apply_chain(sepsis, SEPSIS_CHAIN)
    summary = last["summary"]
    assert (summary["input_cases"], summary["matching_cases"]) == (110, 43)
    assert summary["denominator_cases"] == SEPSIS_CASES
    assert summary["percentage"] == pytest.approx(4.0952, abs=1e-4)
    assert summary["percentage_of_input"] == pytest.approx(39.0909, abs=1e-4)
    assert summary["mean_cycle_time_days"] == pytest.approx(11.5210, abs=1e-4)
    assert len(active) == len(sepsis[sepsis[COL_CASE_ID].isin(last["case_ids"])])


@needs_sepsis
def test_sepsis_same_resource_explains_missing_column(sepsis) -> None:
    with pytest.raises(ValueError, match="org:resource"):
        apply_filter(sepsis, {"type": "same_resource", "activity": "CRP", "min_count": 2})


@needs_sepsis
def test_sepsis_case_explorer_follows_filter(sepsis, explorer) -> None:
    active, last = apply_chain(sepsis, SEPSIS_CHAIN)
    explorer.set_log(active, f"Filter: {describe_filters(SEPSIS_CHAIN)}.")
    assert listed(explorer) == last["case_ids"]
    assert explorer.count_label.text().startswith("43 case")

    explorer.open_case(last["case_ids"][0])
    assert "org:group" not in explorer.trace_table.model().dataframe.columns
    explorer.all_attributes_check.setChecked(True)
    assert "org:group" in explorer.trace_table.model().dataframe.columns
    assert "org:resource" in explorer.trace_label.text()  # disebut sebagai atribut yang tidak ada


@needs_sepsis
@pytest.mark.parametrize("algorithm", list(SEPSIS_MODELS))
def test_sepsis_discovery_structure(sepsis, algorithm) -> None:
    model = discover_model(sepsis, algorithm)
    assert SEPSIS_MODELS[algorithm][0] in describe_model(model)
    assert "log: 1,050 case, 15,214 event" in describe_model(model)


@needs_sepsis
@needs_dot
def test_sepsis_inductive_model_is_rendered_with_all_activities(sepsis, app) -> None:
    model = discover_model(sepsis, "inductive")
    assert set(sepsis[COL_ACTIVITY]) <= svg_texts(render_petri_net(model))
    viewer = PetriNetViewer()
    viewer.set_model(model)
    assert viewer.has_model()
    viewer.close()


@needs_sepsis
def test_sepsis_export_matches_filter_and_statistics(sepsis, tmp_path) -> None:
    active, last = apply_chain(sepsis, SEPSIS_CHAIN)
    filter_files = export_filter_result_csv(
        last, tmp_path / "f.csv", dataset=SEPSIS_PATH.name, filters=SEPSIS_CHAIN)
    stat_files = export_statistics_csv(
        compute_overview(active), tmp_path / "s.csv", dataset=SEPSIS_PATH.name, filters=SEPSIS_CHAIN)

    row = read_csv(filter_files[0]).iloc[0]
    assert row["filter"] == "contains 'Admission IC' AND ends with 'Release A'"
    assert (row["case_input"], row["case_lolos"], row["denominator_case"]) == (110, 43, SEPSIS_CASES)
    assert row["persentase"] == pytest.approx(4.0952)
    assert row["mean_cycle_time_hari"] == pytest.approx(11.5210)
    metrics = read_csv(stat_files[0]).set_index("metrik")["nilai"]
    assert int(metrics["Jumlah case"]) == 43 and int(metrics["Jumlah event"]) == len(active)
    assert float(metrics["Mean cycle time"]) == pytest.approx(11.5210)
    assert len(read_csv(filter_files[3])) == len(active)


@needs_sepsis
@needs_full
@pytest.mark.parametrize("algorithm", list(SEPSIS_MODELS))
def test_sepsis_model_quality(sepsis, algorithm) -> None:
    model = discover_model(sepsis, algorithm)
    result = evaluate_model(sepsis, model, soundness_timeout=10)
    for metric, expected in SEPSIS_MODELS[algorithm][1].items():
        assert result[metric] == pytest.approx(expected, abs=1e-4), metric
    if algorithm == "alpha":
        assert result["soundness"] is False
    else:
        # WOFLAN tidak selesai di Sepsis (laporan Tio): N/A beserta alasannya, bukan 0/True palsu.
        assert result["soundness"] in (None, True)
        if result["soundness"] is None:
            assert any("soundness" in error for error in result["errors"])


# ================================================================= 3. BPIC17
needs_bpic = pytest.mark.skipif(
    os.environ.get("RUN_BPIC17_FULL") != "1",
    reason="Set RUN_BPIC17_FULL=1 untuk regression BPIC17 penuh (impor ~90 detik).",
)
FRAUD = "W_Assess potential fraud"
# Jawaban Tahap 1 (docs/test_report.md): (spec, case lolos, mean hari atau None, persentase atau None)
BPIC_FILTERS = {
    "11.7 C": ({"type": "contains", "activity": "O_Accepted"}, 17228, 18.1343, None),
    "11.7 D": ({"type": "contains", "activity": "O_Refused"}, 3720, 16.8775, None),
    "11.7 E": ({"type": "ends_with", "activity": "O_Cancelled"}, 4436, 23.5104, None),
    "11.15": ({"type": "repeated", "activity": FRAUD, "min_count": 2, "lifecycle": "complete"}, 13, None, None),
    "11.18": ({"type": "same_resource", "activity": FRAUD, "min_count": 2, "lifecycle": "complete"}, 3, None, None),
    "11.22": ({"type": "eventually", "activity": "O_Cancelled", "second_activity": "O_Accepted"}, 902, None, 2.8627),
}


@pytest.fixture(scope="module")
def bpic() -> pd.DataFrame:
    path = next((p for p in BPIC_PATHS if p.exists()), None)
    if path is None:
        pytest.skip("BPIC17 tidak ada di folder data/")
    return load_xes(path).dataframe


@needs_bpic
def test_bpic_overview(bpic) -> None:
    summary = compute_overview(bpic)["summary"]
    assert (summary["total_cases"], summary["total_events"]) == (31509, 1202267)
    assert summary["mean_cycle_time_days"] == pytest.approx(21.8996, abs=1e-4)


@needs_bpic
@pytest.mark.parametrize("name", list(BPIC_FILTERS))
def test_bpic_stage1_answers_through_generic_filter(bpic, name) -> None:
    spec, cases, mean_days, percentage = BPIC_FILTERS[name]
    summary = apply_filter(bpic, spec, original_case_count=31509)["summary"]
    assert summary["matching_cases"] == cases
    if mean_days is not None:
        assert summary["mean_cycle_time_days"] == pytest.approx(mean_days, abs=1e-4)
    if percentage is not None:
        assert summary["percentage"] == pytest.approx(percentage, abs=1e-4)


@needs_bpic
def test_bpic_export_of_filter_result(bpic, tmp_path) -> None:
    spec = BPIC_FILTERS["11.7 C"][0]
    result = apply_filter(bpic, spec, original_case_count=31509)
    written = export_filter_result_csv(
        result, tmp_path / "f.csv", dataset="BPI Challenge 2017", filters=[spec], include_events=False)
    row = read_csv(written[0]).iloc[0]
    assert (row["case_lolos"], row["denominator_case"]) == (17228, 31509)
    assert row["persentase"] == pytest.approx(54.6764)
    assert row["mean_cycle_time_hari"] == pytest.approx(18.1343)
    assert row["filter"] != NO_FILTER
