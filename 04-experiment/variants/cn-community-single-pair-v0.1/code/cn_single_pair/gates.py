from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class ScreeningThresholds:
    origin_start: date
    min_component_prior_years: int
    min_component_prior_grants: int
    min_pair_grants: int
    watchlist_pair_grants: int
    origin_end: date | None = None


@dataclass(frozen=True)
class PairEvidence:
    code_a: str
    code_b: str
    origin_date: date
    pair_grant_count: int
    code_a_first_observed_date: date
    code_b_first_observed_date: date
    code_a_prior_grant_count: int
    code_b_prior_grant_count: int
    citation_member_count: int
    citation_nonnull_count: int
    citation_gt5_count: int
    citation_p90: float | None


@dataclass(frozen=True)
class PairDecision:
    code_a: str
    code_b: str
    pair_status: str
    citation_status: str
    citation_blocking: bool
    structural_reasons: tuple[str, ...]


@dataclass(frozen=True)
class RunSummary:
    run_status: str
    young_candidate_count: int
    recent_history_hold_count: int
    early_mature_count: int
    watchlist_count: int


def _add_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def evaluate_pair(
    evidence: PairEvidence, thresholds: ScreeningThresholds
) -> PairDecision:
    """Apply structural single-pair gates and non-blocking citation labels."""

    reasons: list[str] = []
    origin_after_snapshot = (
        thresholds.origin_end is not None
        and evidence.origin_date > thresholds.origin_end
    )
    if origin_after_snapshot:
        reasons.append("ORIGIN_AFTER_SNAPSHOT")
    if _add_years(
        evidence.code_a_first_observed_date,
        thresholds.min_component_prior_years,
    ) > evidence.origin_date:
        reasons.append("COMPONENT_A_TOO_YOUNG")
    if _add_years(
        evidence.code_b_first_observed_date,
        thresholds.min_component_prior_years,
    ) > evidence.origin_date:
        reasons.append("COMPONENT_B_TOO_YOUNG")
    if evidence.code_a_prior_grant_count < thresholds.min_component_prior_grants:
        reasons.append("COMPONENT_A_TOO_SPARSE")
    if evidence.code_b_prior_grant_count < thresholds.min_component_prior_grants:
        reasons.append("COMPONENT_B_TOO_SPARSE")

    if evidence.citation_nonnull_count == 0:
        citation_status = "CITATION_INFORMATION_INSUFFICIENT"
    else:
        high_share_all = evidence.citation_gt5_count / max(
            evidence.citation_member_count, 1
        )
        high_share_known = evidence.citation_gt5_count / max(
            evidence.citation_nonnull_count, 1
        )
        citation_status = (
            "HIGH_CITATION_TAIL_OBSERVED"
            if high_share_all > 0.05
            or high_share_known > 0.05
            or (evidence.citation_p90 is not None and evidence.citation_p90 > 10)
            else "NO_HIGH_CITATION_COUNTEREVIDENCE"
        )

    if origin_after_snapshot:
        pair_status = "STRUCTURAL_FAIL"
    elif (
        evidence.origin_date < thresholds.origin_start
        and evidence.pair_grant_count >= thresholds.min_pair_grants
    ):
        pair_status = "EARLY_DOMAIN_NOW_MATURE"
    elif reasons and evidence.pair_grant_count >= thresholds.min_pair_grants:
        pair_status = "RECENT_LARGE_SINGLE_PAIR_HISTORY_HOLD"
    elif reasons:
        pair_status = "STRUCTURAL_FAIL"
    elif evidence.pair_grant_count >= thresholds.min_pair_grants:
        pair_status = "YOUNG_LARGE_SINGLE_PAIR_CANDIDATE"
    elif (
        evidence.origin_date >= thresholds.origin_start
        and evidence.pair_grant_count >= thresholds.watchlist_pair_grants
    ):
        pair_status = "SINGLE_PAIR_SCALE_WATCHLIST"
    else:
        pair_status = "STRUCTURAL_FAIL"
        reasons.append("PAIR_SCALE_TOO_SMALL")

    return PairDecision(
        code_a=evidence.code_a,
        code_b=evidence.code_b,
        pair_status=pair_status,
        citation_status=citation_status,
        citation_blocking=False,
        structural_reasons=tuple(reasons),
    )


def summarize_run(decisions: tuple[PairDecision, ...]) -> RunSummary:
    young = sum(
        row.pair_status == "YOUNG_LARGE_SINGLE_PAIR_CANDIDATE"
        for row in decisions
    )
    early = sum(
        row.pair_status == "EARLY_DOMAIN_NOW_MATURE" for row in decisions
    )
    recent_history_hold = sum(
        row.pair_status == "RECENT_LARGE_SINGLE_PAIR_HISTORY_HOLD"
        for row in decisions
    )
    watchlist = sum(
        row.pair_status == "SINGLE_PAIR_SCALE_WATCHLIST"
        for row in decisions
    )
    if young:
        status = "YOUNG_LARGE_SINGLE_PAIR_FOUND"
    elif recent_history_hold:
        status = "RECENT_LARGE_SINGLE_PAIR_HISTORY_HOLD"
    elif early:
        status = "ONLY_EARLY_DOMAINS_NOW_MATURE_FOUND"
    else:
        status = "NO_SINGLE_PAIR_REACHES_SCALE"
    return RunSummary(
        run_status=status,
        young_candidate_count=young,
        recent_history_hold_count=recent_history_hold,
        early_mature_count=early,
        watchlist_count=watchlist,
    )
