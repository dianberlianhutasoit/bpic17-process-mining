"""Test F09: discover_model."""

from __future__ import annotations

import pandas as pd
import pm4py
import pytest
from pm4py.objects.petri_net.obj import Marking, PetriNet

from src.constants import COL_ACTIVITY, COL_CASE_ID, COL_TIMESTAMP
from src.contracts import DiscoveryMetadata, DiscoveryResult
from src.discovery import DiscoveryError, discover_model, model_structure, prepare_event_log


@pytest.mark.parametrize("algorithm", ["alpha", "heuristics", "inductive"])
def test_returns_petri_net_markings_and_metadata(synthetic_df, algorithm) -> None:
    model = discover_model(synthetic_df, algorithm)
    assert set(model.keys()) == set(DiscoveryResult.__annotations__.keys())
    assert isinstance(model["net"], PetriNet)
    assert isinstance(model["im"], Marking)
    assert isinstance(model["fm"], Marking)
    meta = model["metadata"]
    assert set(meta.keys()) == set(DiscoveryMetadata.__annotations__.keys())
    assert meta["algorithm"] == algorithm
    assert meta["case_count"] == synthetic_df[COL_CASE_ID].nunique()
    assert meta["event_count"] == len(synthetic_df)
    assert meta["discovery_seconds"] >= 0
    assert meta["pm4py_version"] == pm4py.__version__
    assert meta["structure"] == model_structure(model["net"])
    assert set(meta["structure"]) == {
        "places", "visible_transitions", "silent_transitions", "arcs"
    }


def test_parameters_recorded_per_algorithm(synthetic_df) -> None:
    assert discover_model(synthetic_df, "alpha")["metadata"]["parameter"] == {}
    inductive = discover_model(synthetic_df, "Inductive Miner")
    assert inductive["metadata"]["parameter"] == {"noise_threshold": 0.0}
    heuristics = discover_model(synthetic_df, "Heuristics Miner")
    assert heuristics["metadata"]["parameter"] == {}
    assert heuristics["metadata"]["parameter_description"] == "pengaturan default"


def test_visible_transitions_come_from_the_log(synthetic_df) -> None:
    model = discover_model(synthetic_df, "inductive")
    labels = {t.label for t in model["net"].transitions if t.label is not None}
    assert labels == set(synthetic_df[COL_ACTIVITY])


def test_input_is_not_mutated(synthetic_df) -> None:
    before = synthetic_df.copy(deep=True)
    discover_model(synthetic_df, "alpha")
    discover_model(synthetic_df, "inductive")
    pd.testing.assert_frame_equal(synthetic_df, before)


def test_works_without_optional_columns(synthetic_df) -> None:
    df = synthetic_df[[COL_CASE_ID, COL_ACTIVITY, COL_TIMESTAMP]]
    assert discover_model(df, "inductive")["net"].places


def test_preprocessing_sorts_by_time_and_keeps_tie_order() -> None:
    df = pd.DataFrame(
        {
            COL_CASE_ID: ["1", "1", "1"],
            COL_ACTIVITY: ["late", "tie_first", "tie_second"],
            COL_TIMESTAMP: ["2025-01-02T00:00:00Z"] + ["2025-01-01T00:00:00Z"] * 2,
        }
    )
    assert list(prepare_event_log(df)[COL_ACTIVITY]) == ["tie_first", "tie_second", "late"]


@pytest.mark.parametrize("algorithm", ["unsupported", "", None])
def test_unknown_algorithm_is_rejected(synthetic_df, algorithm) -> None:
    with pytest.raises(DiscoveryError):
        discover_model(synthetic_df, algorithm)


@pytest.mark.parametrize("noise", [-0.1, 1.5, "0", None, True, float("nan")])
def test_invalid_noise_threshold_is_rejected(synthetic_df, noise) -> None:
    with pytest.raises(DiscoveryError):
        discover_model(synthetic_df, "inductive", noise)


def test_empty_log_is_rejected(empty_df) -> None:
    with pytest.raises(DiscoveryError, match="kosong"):
        discover_model(empty_df, "alpha")


def test_missing_column_and_bad_values_are_rejected(synthetic_df) -> None:
    with pytest.raises(DiscoveryError, match="wajib"):
        discover_model(synthetic_df.drop(columns=[COL_ACTIVITY]), "alpha")
    for column, value in ((COL_ACTIVITY, None), (COL_CASE_ID, " "), (COL_TIMESTAMP, "x")):
        broken = synthetic_df.copy()
        broken.loc[0, column] = value
        with pytest.raises(DiscoveryError):
            discover_model(broken, "alpha")


def test_pm4py_failure_is_reported(synthetic_df, monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("gagal simulasi")

    monkeypatch.setattr(pm4py, "discover_petri_net_alpha", boom)
    with pytest.raises(DiscoveryError, match="gagal simulasi"):
        discover_model(synthetic_df, "alpha")
