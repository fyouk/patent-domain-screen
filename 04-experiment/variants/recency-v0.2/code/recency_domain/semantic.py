"""Frozen equidistant sampling and semantic boundary decision rules."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class FollowOnSample:
    rows: tuple[Mapping[str, object], ...]
    complete: bool
    population_count: int
    requested_count: int
    selected_zero_based_positions: tuple[int, ...]


@dataclass(frozen=True)
class BoundaryDecision:
    passed: bool
    origin_count: int
    follow_on_count: int
    follow_on_in_count: int
    follow_on_adjacent_count: int
    follow_on_out_count: int
    follow_on_unresolved_count: int
    reason_codes: tuple[str, ...]


def _as_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError("filing_date must be a date")


def _half_up(value: float) -> int:
    return math.floor(value + 0.5)


def select_equidistant_follow_on_sample(
    members: Iterable[Mapping[str, object]], *, sample_size: int
) -> FollowOnSample:
    """Select fixed ranks from filing-date order without inspecting content."""

    if sample_size <= 0:
        raise ValueError("sample_size must be positive")
    follow_ons = sorted(
        (row for row in members if row.get("is_origin_patent") is not True),
        key=lambda row: (_as_date(row.get("filing_date")), str(row.get("patent_id"))),
    )
    population = len(follow_ons)
    if population < sample_size:
        positions = tuple(range(population))
        selected = tuple(follow_ons)
        complete = False
    elif sample_size == 1:
        positions = (0,)
        selected = (follow_ons[0],)
        complete = True
    else:
        positions = tuple(
            _half_up(index * (population - 1) / (sample_size - 1))
            for index in range(sample_size)
        )
        if len(set(positions)) != sample_size:
            raise ValueError("equidistant ranks are not unique")
        selected = tuple(follow_ons[position] for position in positions)
        complete = True
    return FollowOnSample(
        rows=selected,
        complete=complete,
        population_count=population,
        requested_count=sample_size,
        selected_zero_based_positions=positions,
    )


def evaluate_boundary_labels(
    *,
    origin_labels: Iterable[str],
    follow_on_labels: Iterable[str],
    required_follow_on_count: int,
    min_in: int,
    max_adjacent: int,
    max_out: int,
) -> BoundaryDecision:
    """Apply the frozen, non-compensatory origin and follow-on semantic gate."""

    origins = tuple(origin_labels)
    follow_ons = tuple(follow_on_labels)
    allowed = {"IN", "ADJACENT", "OUT", "UNRESOLVED"}
    if any(label not in allowed for label in (*origins, *follow_ons)):
        raise ValueError("unknown semantic boundary label")
    in_count = follow_ons.count("IN")
    adjacent_count = follow_ons.count("ADJACENT")
    out_count = follow_ons.count("OUT")
    unresolved_count = follow_ons.count("UNRESOLVED")
    reasons: list[str] = []
    if not origins:
        reasons.append("ORIGIN_SAMPLE_EMPTY")
    elif any(label != "IN" for label in origins):
        reasons.append("ORIGIN_NOT_ALL_IN")
    if len(follow_ons) != required_follow_on_count:
        reasons.append("FOLLOW_ON_SAMPLE_INCOMPLETE")
    if in_count < min_in:
        reasons.append("FOLLOW_ON_IN_TOO_LOW")
    if adjacent_count > max_adjacent:
        reasons.append("FOLLOW_ON_ADJACENT_TOO_HIGH")
    if out_count > max_out:
        reasons.append("FOLLOW_ON_OUT_TOO_HIGH")
    if unresolved_count:
        reasons.append("FOLLOW_ON_UNRESOLVED")
    return BoundaryDecision(
        passed=not reasons,
        origin_count=len(origins),
        follow_on_count=len(follow_ons),
        follow_on_in_count=in_count,
        follow_on_adjacent_count=adjacent_count,
        follow_on_out_count=out_count,
        follow_on_unresolved_count=unresolved_count,
        reason_codes=tuple(reasons),
    )
