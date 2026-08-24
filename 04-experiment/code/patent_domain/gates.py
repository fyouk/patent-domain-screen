"""Pre-registered numeric gates and explicit candidate status labels."""

from dataclasses import dataclass
from datetime import date
from typing import Iterable

from .dates import add_years


@dataclass(frozen=True)
class GateThresholds:
    origin_start: date
    origin_end: date
    min_domain_patents: int
    min_follow_on_patents: int
    min_component_prior_years: int
    min_component_prior_patents: int
    min_window_eligible_patents: int
    max_median_forward_citations: float
    min_zero_citation_share: float
    max_low_citation_percentile: float


@dataclass(frozen=True)
class CandidateEvidence:
    origin_date: date
    patent_count: int
    follow_on_patent_count: int
    code_a_first_observed_date: date
    code_b_first_observed_date: date
    code_a_prior_patent_count: int
    code_b_prior_patent_count: int
    eligible_patent_count: int
    median_forward_citations: float | None
    zero_citation_share: float | None
    low_citation_percentile: float | None
    semantic_audit_passed: bool | None


@dataclass(frozen=True)
class GateResult:
    status: str
    numeric_gates_passed: bool
    reason_codes: tuple[str, ...]


def lower_midrank_percentile(value: float, peer_values: Iterable[float]) -> float:
    """Return a lower-is-better empirical percentile with midrank tie handling."""

    peers = list(peer_values)
    if not peers:
        raise ValueError("peer_values must not be empty")
    below = sum(peer < value for peer in peers)
    equal = sum(peer == value for peer in peers)
    return (below + 0.5 * equal) / len(peers)


def evaluate_candidate(
    evidence: CandidateEvidence, thresholds: GateThresholds
) -> GateResult:
    """Evaluate a pair set without overstating it as a validated technology domain."""

    reasons: list[str] = []

    if not thresholds.origin_start <= evidence.origin_date <= thresholds.origin_end:
        reasons.append("ORIGIN_OUTSIDE_COHORT")
    if evidence.patent_count < thresholds.min_domain_patents:
        reasons.append("DOMAIN_SCALE_TOO_SMALL")
    if evidence.follow_on_patent_count < thresholds.min_follow_on_patents:
        reasons.append("FOLLOW_ON_SCALE_TOO_SMALL")

    if (
        add_years(
            evidence.code_a_first_observed_date,
            thresholds.min_component_prior_years,
        )
        > evidence.origin_date
    ):
        reasons.append("COMPONENT_A_TOO_YOUNG")
    if evidence.code_a_prior_patent_count < thresholds.min_component_prior_patents:
        reasons.append("COMPONENT_A_TOO_SPARSE")
    if (
        add_years(
            evidence.code_b_first_observed_date,
            thresholds.min_component_prior_years,
        )
        > evidence.origin_date
    ):
        reasons.append("COMPONENT_B_TOO_YOUNG")
    if evidence.code_b_prior_patent_count < thresholds.min_component_prior_patents:
        reasons.append("COMPONENT_B_TOO_SPARSE")

    citation_window_sample_too_small = (
        evidence.eligible_patent_count < thresholds.min_window_eligible_patents
    )
    if citation_window_sample_too_small:
        reasons.append("CITATION_WINDOW_SAMPLE_TOO_SMALL")

    missing_citation_metrics = any(
        value is None
        for value in (
            evidence.median_forward_citations,
            evidence.zero_citation_share,
            evidence.low_citation_percentile,
        )
    )
    if missing_citation_metrics:
        reasons.append("MISSING_CITATION_METRICS")
    else:
        if (
            evidence.median_forward_citations
            > thresholds.max_median_forward_citations
        ):
            reasons.append("MEDIAN_CITATIONS_TOO_HIGH")
        if evidence.zero_citation_share < thresholds.min_zero_citation_share:
            reasons.append("ZERO_CITATION_SHARE_TOO_LOW")
        if evidence.low_citation_percentile > thresholds.max_low_citation_percentile:
            reasons.append("CITATION_PERCENTILE_TOO_HIGH")

    if missing_citation_metrics and not citation_window_sample_too_small:
        return GateResult("NOT_EVALUABLE", False, tuple(reasons))
    if reasons:
        return GateResult("REJECTED", False, tuple(reasons))
    if evidence.semantic_audit_passed is False:
        return GateResult("REJECTED", True, ("SEMANTIC_AUDIT_FAILED",))
    if evidence.semantic_audit_passed is True:
        return GateResult("BOUNDARY_VALIDATED_CANDIDATE", True, ())
    return GateResult("PAIR_SET_SHORTLISTED", True, ())
