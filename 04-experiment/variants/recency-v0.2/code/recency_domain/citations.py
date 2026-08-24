"""Reference implementation of distinct grant-edge fixed-window citations."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from statistics import median

from .dates import citation_is_in_window, window_is_complete


@dataclass(frozen=True, order=True)
class CitationEdge:
    citing_patent_id: str
    cited_patent_id: str


@dataclass(frozen=True)
class MultiWindowCitationResult:
    counts_by_window: dict[int, dict[str, int]]
    ineligible_by_window: dict[int, tuple[str, ...]]
    duplicate_edge_count: int
    missing_date_edge_count: int
    nonpositive_time_edge_count: int


@dataclass(frozen=True)
class WindowMetrics:
    eligible_patent_count: int
    mean_forward_citations: float | None
    median_forward_citations: float | None
    p90_forward_citations: int | None
    zero_citation_share: float | None


def count_forward_citations_by_window(
    *,
    focal_patent_ids: Iterable[str],
    patent_grant_dates: Mapping[str, date],
    edges: Iterable[CitationEdge],
    snapshot_date: date,
    window_years: Iterable[int],
) -> MultiWindowCitationResult:
    windows = tuple(sorted(set(window_years)))
    if not windows or any(years <= 0 for years in windows):
        raise ValueError("window_years must contain positive integers")
    focals = set(focal_patent_ids)
    counts: dict[int, dict[str, int]] = {}
    ineligible: dict[int, tuple[str, ...]] = {}
    for years in windows:
        eligible_ids = {
            patent_id
            for patent_id in focals
            if patent_id in patent_grant_dates
            and window_is_complete(patent_grant_dates[patent_id], snapshot_date, years)
        }
        counts[years] = {patent_id: 0 for patent_id in sorted(eligible_ids)}
        ineligible[years] = tuple(sorted(focals - eligible_ids))

    unique_edges: set[CitationEdge] = set()
    duplicate_count = 0
    for edge in edges:
        if edge in unique_edges:
            duplicate_count += 1
        else:
            unique_edges.add(edge)

    missing_date_count = 0
    nonpositive_count = 0
    for edge in unique_edges:
        if edge.cited_patent_id not in focals:
            continue
        focal_date = patent_grant_dates.get(edge.cited_patent_id)
        citing_date = patent_grant_dates.get(edge.citing_patent_id)
        if focal_date is None or citing_date is None:
            missing_date_count += 1
            continue
        if citing_date <= focal_date:
            nonpositive_count += 1
            continue
        for years in windows:
            if edge.cited_patent_id in counts[years] and citation_is_in_window(
                focal_date, citing_date, years
            ):
                counts[years][edge.cited_patent_id] += 1

    return MultiWindowCitationResult(
        counts_by_window=counts,
        ineligible_by_window=ineligible,
        duplicate_edge_count=duplicate_count,
        missing_date_edge_count=missing_date_count,
        nonpositive_time_edge_count=nonpositive_count,
    )


def aggregate_window_metrics(counts: Mapping[str, int]) -> WindowMetrics:
    values = sorted(int(value) for value in counts.values())
    if not values:
        return WindowMetrics(0, None, None, None, None)
    p90_index = max(0, (9 * len(values) + 9) // 10 - 1)
    return WindowMetrics(
        eligible_patent_count=len(values),
        mean_forward_citations=sum(values) / len(values),
        median_forward_citations=float(median(values)),
        p90_forward_citations=values[p90_index],
        zero_citation_share=sum(value == 0 for value in values) / len(values),
    )
