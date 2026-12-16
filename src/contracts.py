"""Lightweight integration contracts and TypedDict definitions for Stage 2.

Defines shared types for statistics, generic filtering, process discovery,
model evaluation, and GUI application state without extra dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

import pandas as pd

FilterType = Literal["contains", "ends_with", "repeated", "same_resource", "eventually"]


class FilterSpec(TypedDict, total=False):
    """Input specification for ``apply_filter(df, spec)``."""

    type: FilterType
    activity: str
    second_activity: str
    min_count: int
    lifecycle: str | None


class FilterMetadata(TypedDict):
    """Metadata block returned by ``apply_filter``."""

    filter_type: str
    parameters: dict[str, Any]
    denominator_rule: str
    denominator_cases: int
    input_cases: int
    original_case_count: int | None
    order_rule: str


class FilterSummary(TypedDict):
    """Aggregated summary metrics returned by ``apply_filter``."""

    input_cases: int
    matching_cases: int
    filtered_events: int
    denominator_cases: int
    percentage: float
    percentage_of_input: float
    percentage_of_original: float | None
    mean_cycle_time_days: float | None


class FilterResult(TypedDict):
    """Standardized 6-key return contract for ``apply_filter``."""

    metadata: FilterMetadata
    summary: FilterSummary
    case_ids: list[str]
    evidence: pd.DataFrame
    per_case: pd.DataFrame
    filtered_df: pd.DataFrame


class StatisticsResult(TypedDict):
    """Return contract for Husein's ``build_statistics(df)``."""

    summary: dict[str, Any]
    activities: pd.DataFrame
    resources: pd.DataFrame
    per_case: pd.DataFrame


class DiscoveryMetadata(TypedDict):
    """Metadata block returned by Tio's ``discover_model``."""

    algorithm: str
    parameter: dict[str, Any]
    parameter_description: str | None
    case_count: int
    event_count: int
    structure: dict[str, int]
    discovery_seconds: float
    pm4py_version: str


class DiscoveryResult(TypedDict):
    """Return contract for Tio's ``discover_model``."""

    net: Any
    im: Any
    fm: Any
    metadata: DiscoveryMetadata


class EvaluationResult(TypedDict):
    """Return contract for Tio's ``evaluate_model``."""

    soundness: Any
    diagnostics: Any
    fitness: Any
    precision: float | None
    generalization: float | None
    simplicity: float | None
    errors: list[str]


class ModelComparisonResult(TypedDict):
    """Three-model metric matrix and detailed per-model diagnostics."""

    algorithms: list[str]
    table: dict[str, dict[str, Any]]
    details: dict[str, EvaluationResult]


@dataclass
class AppState:
    """Shared application state managed by GUI / Nata."""

    original_df: pd.DataFrame | None = None
    active_df: pd.DataFrame | None = None
    active_model: DiscoveryResult | None = None
    evaluation: EvaluationResult | None = None
    filter_specs: list[FilterSpec] = field(default_factory=list)
    revision_id: int = 0
