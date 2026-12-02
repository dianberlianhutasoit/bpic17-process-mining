"""Deterministic, non-sensitive synthetic event log fixtures for Stage 2.

Covers generic non-BPIC activities, middle/end positions, lifecycle
transitions (start/complete), same-resource vs cross-resource repeats,
missing/placeholder resources, A->B vs B->A ordering, non-adjacent
eventually-follows, identical timestamps with deterministic row order,
non-matching cases, and empty schema-valid DataFrames.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from src.constants import (
    COL_ACTIVITY,
    COL_CASE_ID,
    COL_LIFECYCLE,
    COL_RESOURCE,
    COL_TIMESTAMP,
)

SYNTHETIC_XES_PATH: Path = Path(__file__).resolve().parent / "synthetic_sample.xes"


def _event(
    case_id: str,
    activity: str,
    timestamp: str,
    lifecycle: str = "complete",
    resource: Any = "R1",
) -> dict[str, Any]:
    return {
        COL_CASE_ID: case_id,
        COL_ACTIVITY: activity,
        COL_TIMESTAMP: timestamp,
        COL_LIFECYCLE: lifecycle,
        COL_RESOURCE: resource,
    }


def build_synthetic_event_log() -> pd.DataFrame:
    """Return a deterministic synthetic event log covering all Stage 2 test scenarios.

    Cases included:
    - ``C01``: Target ``Review`` in middle, ends with ``Archive`` (1 day).
    - ``C02``: Target ``Review`` at end of trace (2 days).
    - ``C03``: ``Audit`` repeated with ``start`` and ``complete`` (2 completes, 2 starts; 3 days).
    - ``C04``: ``Audit`` with 2 ``start`` and 1 ``complete`` (tests lifecycle filter; 1 day).
    - ``C05``: ``Review`` complete twice by same valid resource ``R1`` (2 days).
    - ``C06``: ``Review`` complete twice by different valid resources ``R1`` and ``R2`` (2 days).
    - ``C07``: ``Review`` complete thrice with missing/placeholder resources (``""``, ``"UNKNOWN"``, ``None``) (2 days).
    - ``C08``: Non-adjacent ``A -> X -> Y -> B`` (3 days).
    - ``C09``: Reverse order only ``B -> X -> A`` (2 days).
    - ``C10``: Identical timestamps ``2025-01-10T09:00:00Z`` with order ``B`` then ``A`` (ends with ``A``, 0 days).
    - ``C11``: Identical timestamps ``2025-01-11T09:00:00Z`` with order ``A`` then ``B`` (matches ``A -> B``, 0 days).
    - ``C12``: Single ``A`` only (must NOT match ``A -> A``, 0 days).
    - ``C13``: Repeated ``A -> X -> A`` (matches ``A -> A``, 1 day).
    - ``C14``: Non-matching control case ``Init -> Close`` (1 day).
    """
    rows: list[dict[str, Any]] = [
        # C01: Review in middle, ends with Archive
        _event("C01", "Submit", "2025-01-01T08:00:00Z", "complete", "R1"),
        _event("C01", "Review", "2025-01-01T14:00:00Z", "complete", "R2"),
        _event("C01", "Archive", "2025-01-02T08:00:00Z", "complete", "R3"),
        # C02: Review at end
        _event("C02", "Submit", "2025-01-02T08:00:00Z", "complete", "R1"),
        _event("C02", "Review", "2025-01-04T08:00:00Z", "complete", "R2"),
        # C03: Audit repeated with start and complete (2 completes, 4 total)
        _event("C03", "Audit", "2025-01-03T08:00:00Z", "start", "R1"),
        _event("C03", "Audit", "2025-01-04T08:00:00Z", "complete", "R1"),
        _event("C03", "Audit", "2025-01-05T08:00:00Z", "start", "R2"),
        _event("C03", "Audit", "2025-01-06T08:00:00Z", "complete", "R2"),
        # C04: Audit 2 starts, 1 complete
        _event("C04", "Audit", "2025-01-04T08:00:00Z", "start", "R1"),
        _event("C04", "Audit", "2025-01-04T12:00:00Z", "start", "R1"),
        _event("C04", "Audit", "2025-01-05T08:00:00Z", "complete", "R1"),
        # C05: Review complete twice by same resource R1
        _event("C05", "Submit", "2025-01-05T08:00:00Z", "complete", "R1"),
        _event("C05", "Review", "2025-01-06T08:00:00Z", "complete", "R1"),
        _event("C05", "Review", "2025-01-07T08:00:00Z", "complete", "R1"),
        # C06: Review complete twice by different resources R1 and R2
        _event("C06", "Submit", "2025-01-06T08:00:00Z", "complete", "R1"),
        _event("C06", "Review", "2025-01-07T08:00:00Z", "complete", "R1"),
        _event("C06", "Review", "2025-01-08T08:00:00Z", "complete", "R2"),
        # C07: Missing / placeholder resources on Review
        _event("C07", "Review", "2025-01-07T08:00:00Z", "complete", ""),
        _event("C07", "Review", "2025-01-08T08:00:00Z", "complete", "UNKNOWN"),
        _event("C07", "Review", "2025-01-09T08:00:00Z", "complete", None),
        # C08: A -> X -> Y -> B (non-adjacent)
        _event("C08", "A", "2025-01-08T08:00:00Z", "complete", "R1"),
        _event("C08", "X", "2025-01-09T08:00:00Z", "complete", "R2"),
        _event("C08", "Y", "2025-01-10T08:00:00Z", "complete", "R2"),
        _event("C08", "B", "2025-01-11T08:00:00Z", "complete", "R3"),
        # C09: B -> X -> A (reverse order only)
        _event("C09", "B", "2025-01-09T08:00:00Z", "complete", "R1"),
        _event("C09", "X", "2025-01-10T08:00:00Z", "complete", "R2"),
        _event("C09", "A", "2025-01-11T08:00:00Z", "complete", "R3"),
        # C10: Identical timestamps, original order B then A
        _event("C10", "B", "2025-01-10T09:00:00Z", "complete", "R1"),
        _event("C10", "A", "2025-01-10T09:00:00Z", "complete", "R1"),
        # C11: Identical timestamps, original order A then B
        _event("C11", "A", "2025-01-11T09:00:00Z", "complete", "R1"),
        _event("C11", "B", "2025-01-11T09:00:00Z", "complete", "R1"),
        # C12: Single A only
        _event("C12", "A", "2025-01-12T08:00:00Z", "complete", "R1"),
        # C13: A -> X -> A (same activity eventually follows)
        _event("C13", "A", "2025-01-13T08:00:00Z", "complete", "R1"),
        _event("C13", "X", "2025-01-13T16:00:00Z", "complete", "R1"),
        _event("C13", "A", "2025-01-14T08:00:00Z", "complete", "R2"),
        # C14: Control case not matching any target activity
        _event("C14", "Init", "2025-01-14T08:00:00Z", "complete", "R4"),
        _event("C14", "Close", "2025-01-15T08:00:00Z", "complete", "R4"),
    ]
    return pd.DataFrame(rows)


def build_empty_event_log(include_optional: bool = True) -> pd.DataFrame:
    """Return an empty DataFrame with valid XES schema."""
    cols = [COL_CASE_ID, COL_ACTIVITY, COL_TIMESTAMP]
    if include_optional:
        cols.extend([COL_LIFECYCLE, COL_RESOURCE])
    return pd.DataFrame(columns=cols)
