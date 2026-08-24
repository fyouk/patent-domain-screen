"""Fixed-window forward-citation semantics for candidate patent sets."""

from dataclasses import dataclass
from datetime import date
from math import ceil
from statistics import fmean, median
from typing import Iterable, Mapping

from .dates import add_years


@dataclass(frozen=True)
class CitationEdge:
    """A directed US patent citation: citing patent -> cited patent."""

    citing_patent_id: str
    cited_patent_id: str


@dataclass(frozen=True)
class CitationWindowResult:
    counts_by_focal_patent: dict[str, int]
    ineligible_focal_patent_ids: tuple[str, ...]
    duplicate_edge_count: int
    nonpositive_time_edge_count: int
    after_window_edge_count: int
    missing_date_edge_count: int


@dataclass(frozen=True)
class CitationMetrics:
    eligible_patent_count: int
    mean_forward_citations: float | None
    median_forward_citations: float | None
    p90_forward_citations: float | None
    zero_citation_share: float | None


def count_fixed_window_forward_citations(
    *,
    focal_patent_ids: Iterable[str],
    patent_grant_dates: Mapping[str, date],
    edges: Iterable[CitationEdge],
    snapshot_date: date,
    window_years: int,
) -> CitationWindowResult:
    """Count distinct citing patents in a complete fixed post-grant window.

    The interval is ``focal_grant < citing_grant <= focal_grant + years``.
    Focal patents without a complete window at ``snapshot_date`` are excluded.
    """

    focal_ids = set(focal_patent_ids)
    eligible: set[str] = set()
    ineligible: set[str] = set()
    for patent_id in focal_ids:
        focal_grant = patent_grant_dates.get(patent_id)
        if focal_grant is None or add_years(focal_grant, window_years) > snapshot_date:
            ineligible.add(patent_id)
        else:
            eligible.add(patent_id)

    counts = {patent_id: 0 for patent_id in sorted(eligible)}
    duplicate_edges = 0
    nonpositive_edges = 0
    after_window_edges = 0
    missing_date_edges = 0
    seen_edges: set[tuple[str, str]] = set()

    for edge in edges:
        if edge.cited_patent_id not in eligible:
            continue

        key = (edge.citing_patent_id, edge.cited_patent_id)
        if key in seen_edges:
            duplicate_edges += 1
            continue
        seen_edges.add(key)

        citing_grant = patent_grant_dates.get(edge.citing_patent_id)
        cited_grant = patent_grant_dates.get(edge.cited_patent_id)
        if citing_grant is None or cited_grant is None:
            missing_date_edges += 1
            continue
        if citing_grant <= cited_grant:
            nonpositive_edges += 1
            continue
        if citing_grant > add_years(cited_grant, window_years):
            after_window_edges += 1
            continue
        counts[edge.cited_patent_id] += 1

    return CitationWindowResult(
        counts_by_focal_patent=counts,
        ineligible_focal_patent_ids=tuple(sorted(ineligible)),
        duplicate_edge_count=duplicate_edges,
        nonpositive_time_edge_count=nonpositive_edges,
        after_window_edge_count=after_window_edges,
        missing_date_edge_count=missing_date_edges,
    )


def aggregate_citation_metrics(result: CitationWindowResult) -> CitationMetrics:
    """Aggregate member-level counts while retaining zero-citation members."""

    values = list(result.counts_by_focal_patent.values())
    if not values:
        return CitationMetrics(0, None, None, None, None)

    ordered = sorted(values)
    p90_index = ceil(0.90 * len(ordered)) - 1
    return CitationMetrics(
        eligible_patent_count=len(values),
        mean_forward_citations=float(fmean(values)),
        median_forward_citations=float(median(values)),
        p90_forward_citations=float(ordered[p90_index]),
        zero_citation_share=sum(value == 0 for value in values) / len(values),
    )
