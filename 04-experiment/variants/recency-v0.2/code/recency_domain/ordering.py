"""Deterministic recency-first ordering and tie-complete audit batches."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def recency_order(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        (dict(row) for row in rows),
        key=lambda row: (
            -row["origin_date"].toordinal(),
            row["code_a"],
            row["code_b"],
        ),
    )


def expand_batch_to_complete_origin_tie(
    ordered_rows: Sequence[Mapping[str, Any]], batch_size: int
) -> list[dict[str, Any]]:
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    rows = [dict(row) for row in ordered_rows]
    if len(rows) <= batch_size:
        return rows
    boundary_origin = rows[batch_size - 1]["origin_date"]
    end = batch_size
    while end < len(rows) and rows[end]["origin_date"] == boundary_origin:
        end += 1
    return rows[:end]


def select_semantic_audit_cohort(
    rows: Sequence[Mapping[str, Any]], limit: int
) -> list[dict[str, Any]]:
    numeric = recency_order(
        [row for row in rows if row.get("status") == "RECENT_NUMERIC_PASS"]
    )
    return expand_batch_to_complete_origin_tie(numeric, limit) if numeric else []
