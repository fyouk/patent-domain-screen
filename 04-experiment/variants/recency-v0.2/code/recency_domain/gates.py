"""Pure pre-registered gates and mutually exclusive recency statuses."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from .dates import add_years

STRUCTURAL = "RECENT_STRUCTURAL_CANDIDATE"
CITATION_NOT_MATURE = "RECENT_CITATION_NOT_MATURE"
NUMERIC_PASS = "RECENT_NUMERIC_PASS"
BOUNDARY_AUDITED = "RECENT_BOUNDARY_AUDITED_CANDIDATE"
NO_TARGET = "NO_RECENT_TARGET_FOUND_UNDER_RECENCY_V0.2"


@dataclass(frozen=True)
class GateThresholds:
    origin_start: date
    origin_end: date
    retention_scale: int
    primary_scale: int
    min_follow_on: int
    min_component_prior_years: int
    min_component_prior_patents: int
    recent_grant_start: date
    min_recent_follow_on_grants: int
    min_code_age_years: int
    min_origin_both_inventive: int
    min_eligible_1y: int
    max_median_1y: float
    min_zero_share_1y: float
    max_midrank_1y: float


@dataclass(frozen=True)
class CandidateEvidence:
    origin_date: date
    patent_count: int
    follow_on_patent_count: int
    code_a_first_observed_date: date
    code_b_first_observed_date: date
    code_a_prior_patent_count: int
    code_b_prior_patent_count: int
    recent_follow_on_grant_count: int
    code_a_classifying_episode_start: date | None
    code_b_classifying_episode_start: date | None
    code_a_is_indexing: bool | None
    code_b_is_indexing: bool | None
    concordance_status: str | None
    origin_both_inventive_count: int | None
    eligible_patent_count_1y: int
    origin_year_peer_count_1y: int
    median_forward_citations_1y: float | None
    zero_citation_share_1y: float | None
    low_citation_midrank_1y: float | None
    semantic_audit_passed: bool


@dataclass(frozen=True)
class GateResult:
    retained: bool
    status: str | None
    reason_codes: tuple[str, ...]
    audit_blockers: tuple[str, ...]


def lower_midrank_percentile(value: float, peer_values: Iterable[float]) -> float:
    peers = tuple(float(peer) for peer in peer_values)
    if not peers:
        raise ValueError("peer_values must not be empty")
    below = sum(peer < value for peer in peers)
    equal = sum(peer == value for peer in peers)
    return (below + 0.5 * equal) / len(peers)


def _structural_reasons(
    evidence: CandidateEvidence, thresholds: GateThresholds
) -> list[str]:
    reasons: list[str] = []
    if not thresholds.origin_start <= evidence.origin_date <= thresholds.origin_end:
        reasons.append("ORIGIN_OUT_OF_RANGE")
    if evidence.patent_count < thresholds.retention_scale:
        reasons.append("RETENTION_DOMAIN_SCALE_TOO_SMALL")
    if evidence.follow_on_patent_count < thresholds.min_follow_on:
        reasons.append("FOLLOW_ON_SCALE_TOO_SMALL")
    if (
        add_years(
            evidence.code_a_first_observed_date,
            thresholds.min_component_prior_years,
        )
        > evidence.origin_date
    ):
        reasons.append("COMPONENT_A_TOO_YOUNG")
    if (
        add_years(
            evidence.code_b_first_observed_date,
            thresholds.min_component_prior_years,
        )
        > evidence.origin_date
    ):
        reasons.append("COMPONENT_B_TOO_YOUNG")
    if evidence.code_a_prior_patent_count < thresholds.min_component_prior_patents:
        reasons.append("COMPONENT_A_TOO_SPARSE")
    if evidence.code_b_prior_patent_count < thresholds.min_component_prior_patents:
        reasons.append("COMPONENT_B_TOO_SPARSE")
    if evidence.recent_follow_on_grant_count < thresholds.min_recent_follow_on_grants:
        reasons.append("NO_RECENT_FOLLOW_ON_GRANT")
    return reasons


def _version_reasons(
    evidence: CandidateEvidence, thresholds: GateThresholds
) -> list[str]:
    reasons: list[str] = []
    if (
        evidence.code_a_classifying_episode_start is None
        or evidence.code_b_classifying_episode_start is None
        or evidence.code_a_is_indexing is None
        or evidence.code_b_is_indexing is None
        or evidence.concordance_status is None
        or evidence.origin_both_inventive_count is None
    ):
        return ["VERSION_EVIDENCE_MISSING"]
    if evidence.code_a_is_indexing or evidence.code_b_is_indexing:
        reasons.append("INDEXING_SCHEME_EXCLUDED")
    if (
        add_years(
            evidence.code_a_classifying_episode_start,
            thresholds.min_code_age_years,
        )
        > evidence.origin_date
    ):
        reasons.append("CODE_A_INTRODUCTION_TOO_RECENT")
    if (
        add_years(
            evidence.code_b_classifying_episode_start,
            thresholds.min_code_age_years,
        )
        > evidence.origin_date
    ):
        reasons.append("CODE_B_INTRODUCTION_TOO_RECENT")
    if evidence.concordance_status not in {"NOT_REQUIRED", "RESOLVED"}:
        reasons.append(str(evidence.concordance_status))
    if evidence.origin_both_inventive_count < thresholds.min_origin_both_inventive:
        reasons.append("ORIGIN_BOTH_INVENTIVE_MISSING")
    return reasons


def evaluate_candidate(
    evidence: CandidateEvidence, thresholds: GateThresholds
) -> GateResult:
    """Apply the frozen hierarchy without converting missing evidence into PASS."""

    structural_reasons = _structural_reasons(evidence, thresholds)
    if structural_reasons:
        return GateResult(False, None, tuple(structural_reasons), ())

    if evidence.patent_count < thresholds.primary_scale:
        return GateResult(True, None, ("PRIMARY_DOMAIN_SCALE_TOO_SMALL",), ())

    audit_blockers = _version_reasons(evidence, thresholds)

    maturity_reasons: list[str] = []
    if evidence.eligible_patent_count_1y < thresholds.min_eligible_1y:
        maturity_reasons.append("CITATION_WINDOW_SAMPLE_TOO_SMALL")
    if maturity_reasons:
        return GateResult(
            True,
            CITATION_NOT_MATURE,
            tuple(maturity_reasons),
            tuple(audit_blockers),
        )

    evaluability_reasons: list[str] = []
    if evidence.origin_year_peer_count_1y <= 1:
        evaluability_reasons.append("ORIGIN_YEAR_PEER_SET_TOO_SMALL")
    if (
        evidence.median_forward_citations_1y is None
        or evidence.zero_citation_share_1y is None
        or evidence.low_citation_midrank_1y is None
    ):
        evaluability_reasons.append("MISSING_CITATION_METRICS")
    if evaluability_reasons:
        return GateResult(
            True,
            STRUCTURAL,
            tuple(evaluability_reasons),
            tuple(audit_blockers),
        )

    numeric_reasons: list[str] = []
    if evidence.median_forward_citations_1y > thresholds.max_median_1y:
        numeric_reasons.append("MEDIAN_CITATIONS_TOO_HIGH")
    if evidence.zero_citation_share_1y < thresholds.min_zero_share_1y:
        numeric_reasons.append("ZERO_CITATION_SHARE_TOO_LOW")
    if evidence.low_citation_midrank_1y > thresholds.max_midrank_1y:
        numeric_reasons.append("CITATION_PERCENTILE_TOO_HIGH")
    if numeric_reasons:
        return GateResult(
            True, STRUCTURAL, tuple(numeric_reasons), tuple(audit_blockers)
        )

    if evidence.semantic_audit_passed is None:
        audit_blockers.append("SEMANTIC_AUDIT_PENDING")
    elif not evidence.semantic_audit_passed:
        audit_blockers.append("SEMANTIC_AUDIT_FAIL")
    status = BOUNDARY_AUDITED if not audit_blockers else NUMERIC_PASS
    return GateResult(True, status, (), tuple(audit_blockers))


def summarize_run_status(
    statuses: Iterable[str], *, audit_queue_exhausted: bool
) -> str | None:
    observed = set(statuses)
    if BOUNDARY_AUDITED in observed:
        return BOUNDARY_AUDITED
    return NO_TARGET if audit_queue_exhausted else None
