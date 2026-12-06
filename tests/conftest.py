"""Pytest shared fixtures for Stage 2 modules."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from tests.fixtures import (
    SYNTHETIC_XES_PATH,
    build_empty_event_log,
    build_synthetic_event_log,
)


@pytest.fixture
def synthetic_df() -> pd.DataFrame:
    """Return a fresh copy of the shared deterministic synthetic event log."""
    return build_synthetic_event_log()


@pytest.fixture
def empty_df() -> pd.DataFrame:
    """Return an empty DataFrame with valid standard XES columns."""
    return build_empty_event_log(include_optional=True)


@pytest.fixture
def synthetic_xes_path() -> Path:
    """Return path to the shared small synthetic XES file."""
    return SYNTHETIC_XES_PATH
