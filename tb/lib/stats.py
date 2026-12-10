"""Small helpers for latency measurements in testbenches."""

from __future__ import annotations

from collections.abc import Iterable


def span(values: Iterable[int]) -> tuple[int, int]:
    """(min, max) of a non-empty sequence of cycle counts."""
    vals = list(values)
    if not vals:
        raise ValueError("no samples")
    return min(vals), max(vals)
