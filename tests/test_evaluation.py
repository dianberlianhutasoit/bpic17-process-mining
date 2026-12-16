"""Test F11/F12: evaluate_model dan EvaluationPanel."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pandas as pd
import pm4py
import pytest
from pm4py.objects.petri_net.obj import Marking, PetriNet
from pm4py.objects.petri_net.utils import petri_utils
from PySide6.QtWidgets import QApplication

from src.constants import COL_ACTIVITY, COL_CASE_ID, COL_TIMESTAMP
from src.contracts import EvaluationResult
from src.discovery import discover_model
from src.evaluation import METRIC_NAMES, EvaluationError, compare_models, evaluate_model
from src.evaluation_panel import EvaluationPanel


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def sequence_log() -> pd.DataFrame:
    return pd.DataFrame(
        {
            COL_CASE_ID: ["1", "1", "2", "2"],
            COL_ACTIVITY: ["a", "b", "a", "b"],
            COL_TIMESTAMP: pd.date_range("2025-01-01", periods=4, freq="h", tz="UTC"),
        }
    )


def deadlock_model() -> dict:
    """XOR-split yang ditutup AND-join: workflow net yang pasti deadlock."""
    net = PetriNet("deadlock")
    places = {name: PetriNet.Place(name) for name in ("i", "p1", "p2", "o")}
    net.places.update(places.values())
    transitions = {name: PetriNet.Transition(name, name) for name in ("a", "b", "c")}
    net.transitions.update(transitions.values())
    for source, target in (
        (places["i"], transitions["a"]),
        (transitions["a"], places["p1"]),
        (places["i"], transitions["b"]),
        (transitions["b"], places["p2"]),
        (places["p1"], transitions["c"]),
        (places["p2"], transitions["c"]),
        (transitions["c"], places["o"]),
    ):
        petri_utils.add_arc_from_to(source, target, net)
    return {"net": net, "im": Marking({places["i"]: 1}), "fm": Marking({places["o"]: 1})}


def test_perfect_sequence_model() -> None:
    log = sequence_log()
    result = evaluate_model(log, discover_model(log, "inductive"))
    assert set(result.keys()) == set(EvaluationResult.__annotations__.keys())
    assert result["errors"] == []
    assert result["soundness"] is True
    assert result["fitness"] == pytest.approx(1.0)
    assert result["precision"] == pytest.approx(1.0)
    assert 0 <= result["generalization"] <= 1
    assert 0 <= result["simplicity"] <= 1


@pytest.mark.parametrize("algorithm", ["alpha", "heuristics", "inductive"])
def test_values_equal_direct_pm4py_calls(synthetic_df, algorithm) -> None:
    model = discover_model(synthetic_df, algorithm)
    result = evaluate_model(synthetic_df, model)
    log = synthetic_df.copy()
    log[COL_TIMESTAMP] = pd.to_datetime(log[COL_TIMESTAMP], utc=True)
    args = (model["net"], model["im"], model["fm"])
    expected = {
        "fitness": pm4py.fitness_token_based_replay(log, *args)["log_fitness"],
        "precision": pm4py.precision_token_based_replay(log, *args),
        "generalization": pm4py.generalization_tbr(log, *args),
        "simplicity": pm4py.simplicity_petri_net(*args),
    }
    assert result["errors"] == []
    assert isinstance(result["soundness"], bool)
    for name, value in expected.items():
        assert result[name] == pytest.approx(value), name


def test_unsound_model_is_false_not_truthy_tuple() -> None:
    result = evaluate_model(sequence_log(), deadlock_model())
    assert result["soundness"] is False
    assert result["diagnostics"]


def test_one_failing_metric_does_not_stop_the_others(synthetic_df, monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("precision rusak")

    model = discover_model(synthetic_df, "inductive")
    monkeypatch.setattr(pm4py, "precision_token_based_replay", boom)
    result = evaluate_model(synthetic_df, model)
    assert result["precision"] is None
    assert result["errors"] == ["precision: RuntimeError: precision rusak"]
    assert all(result[n] is not None for n in METRIC_NAMES if n != "precision")


def test_soundness_failure_and_nan_become_not_available(synthetic_df, monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("woflan gagal")

    model = discover_model(synthetic_df, "inductive")
    monkeypatch.setattr(pm4py, "check_soundness", boom)
    monkeypatch.setattr(pm4py, "generalization_tbr", lambda *a, **k: float("nan"))
    # soundness_timeout=None: monkeypatch tidak berlaku di proses terpisah.
    result = evaluate_model(synthetic_df, model, soundness_timeout=None)
    assert result["soundness"] is None
    assert result["generalization"] is None
    assert len(result["errors"]) == 2


def test_soundness_timeout_gives_not_available(synthetic_df) -> None:
    model = discover_model(synthetic_df, "inductive")
    result = evaluate_model(synthetic_df, model, soundness_timeout=0.01)
    assert result["soundness"] is None
    assert result["errors"][0].startswith("soundness: TimeoutError")
    assert all(result[name] is not None for name in METRIC_NAMES if name != "soundness")


def test_works_without_console(synthetic_df, monkeypatch) -> None:
    model = discover_model(synthetic_df, "inductive")
    monkeypatch.setattr("sys.stderr", None)
    result = evaluate_model(synthetic_df, model, soundness_timeout=None)
    assert result["errors"] == []


def test_inputs_are_not_mutated(synthetic_df) -> None:
    model = discover_model(synthetic_df, "alpha")
    before = synthetic_df.copy(deep=True)
    shape = (len(model["net"].places), len(model["net"].transitions), len(model["net"].arcs))
    im, fm = str(model["im"]), str(model["fm"])
    evaluate_model(synthetic_df, model)
    pd.testing.assert_frame_equal(synthetic_df, before)
    assert shape == (
        len(model["net"].places),
        len(model["net"].transitions),
        len(model["net"].arcs),
    )
    assert (str(model["im"]), str(model["fm"])) == (im, fm)


@pytest.mark.parametrize("model", [None, {}, {"net": None, "im": None, "fm": None}])
def test_missing_model_is_rejected(synthetic_df, model) -> None:
    with pytest.raises(EvaluationError):
        evaluate_model(synthetic_df, model)


def test_different_log_snapshot_is_rejected(synthetic_df) -> None:
    model = discover_model(synthetic_df, "inductive")
    with pytest.raises(EvaluationError, match="discovery ulang"):
        evaluate_model(synthetic_df.iloc[:-1], model)


def test_comparison_evaluates_three_models_on_same_log(synthetic_df) -> None:
    result = compare_models(synthetic_df, soundness_timeout=None)
    assert result["algorithms"] == ["alpha", "heuristics", "inductive"]
    assert list(result["table"]) == list(METRIC_NAMES)
    assert all(set(result["table"][metric]) == set(result["algorithms"]) for metric in METRIC_NAMES)
    assert all(set(result["details"][name]) == set(EvaluationResult.__annotations__) for name in result["algorithms"])


def test_comparison_rejects_missing_model(synthetic_df) -> None:
    models = {name: discover_model(synthetic_df, name) for name in ("alpha", "inductive")}
    with pytest.raises(EvaluationError, match="heuristics"):
        compare_models(synthetic_df, models)


def test_panel_shows_values_na_and_clears(app) -> None:
    panel = EvaluationPanel()
    panel.set_evaluation(
        {
            "soundness": False,
            "diagnostics": {"diagnostic_messages": "bukan workflow net"},
            "fitness": 0.5,
            "precision": None,
            "generalization": 0.0,
            "simplicity": 1.0,
            "errors": ["precision: RuntimeError: x"],
        }
    )
    assert panel.value_text("soundness") == "Not Sound"
    assert panel.value_text("fitness") == "0.5000"
    assert panel.value_text("precision") == "N/A"
    assert panel.value_text("generalization") == "0.0000"
    assert "bukan workflow net" in panel.details.toPlainText()
    assert "precision: RuntimeError" in panel.details.toPlainText()
    panel.clear()
    assert panel.value_text("fitness") == "-"
    assert panel.details.toPlainText() == ""


def test_panel_replaces_previous_result(app) -> None:
    panel = EvaluationPanel()
    panel.set_evaluation({"soundness": True, "fitness": 1.0, "errors": []})
    assert panel.value_text("soundness") == "Sound"
    panel.set_evaluation(
        {"soundness": None, "diagnostics": ["info list"], "errors": ["soundness: x"]}
    )
    assert panel.value_text("soundness") == "N/A"
    assert panel.value_text("fitness") == "N/A"
    assert "info list" in panel.details.toPlainText()
