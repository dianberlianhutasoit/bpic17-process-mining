"""Lightweight integration contracts and TypedDict definitions for Stage 2 and UAS.

Defines shared types for statistics, generic filtering, process discovery,
model evaluation, and GUI application state without extra dependencies.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, NotRequired, TypedDict

import pandas as pd

FilterType = Literal[
    "contains", "ends_with", "repeated", "same_resource", "eventually",
    "starts_with", "event_activity", "event_lifecycle", "case_attribute",
    "time_range", "variant_top",
]
TimeRangeMode = Literal["starts_in", "ends_in", "contained", "intersecting"]
COL_UTC_OFFSET_MINUTES = "time:utc_offset_minutes"


class FilterSpec(TypedDict, total=False):
    """Input specification for ``apply_filter(df, spec)``."""

    type: FilterType
    activity: str
    second_activity: str
    min_count: int
    lifecycle: str | None
    negate: bool
    prefix: str
    activities: list[str] | tuple[str, ...]
    values: list[Any] | tuple[Any, ...]
    attribute: str
    min: int | float | Decimal | str
    max: int | float | Decimal | str
    mode: TimeRangeMode
    start: str
    end: str
    k: int


class FilterMetadata(TypedDict):
    """Metadata block returned by ``apply_filter``."""

    filter_type: str
    parameters: dict[str, Any]
    denominator_rule: str
    denominator_cases: int
    input_cases: int
    original_case_count: int | None
    order_rule: str
    variant_tie_breaker: NotRequired[str]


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
    removed_events: NotRequired[int]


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


class RankedVariant(TypedDict):
    """One activity sequence and its cases from the shared variant ranking."""

    variant: tuple[str, ...]
    case_ids: list[str]
    rank: NotRequired[int]
    case_count: NotRequired[int]
    case_percentage: NotRequired[float]
    variant_label: NotRequired[str]


class VariantRanking(TypedDict):
    """Shared ranking from ``src.overview.compute_variants(df)``."""

    variants: list[RankedVariant]
    tie_breaker: str
    table: NotRequired[pd.DataFrame]
    total_cases: NotRequired[int]
    variant_count: NotRequired[int]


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
    models_by_algorithm: dict[str, DiscoveryResult] = field(default_factory=dict)
    evaluations_by_algorithm: dict[str, EvaluationResult] = field(default_factory=dict)
    evaluation_comparison: dict[str, Any] | None = None
