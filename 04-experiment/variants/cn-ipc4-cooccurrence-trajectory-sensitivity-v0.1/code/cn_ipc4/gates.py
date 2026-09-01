from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class IPC4Thresholds:
    origin_start: date = date(2020, 1, 1)
    origin_end: date = date(2024, 12, 31)
    recent_member_start: date = date(2020, 1, 1)
    recent_member_end: date = date(2024, 12, 31)
    min_recent_share: float = 0.50
    min_component_prior_years: int = 3
    min_component_prior_applications: int = 30
    tier_a_total: int = 1_000
    tier_a_follow_on: int = 500
    tier_a_recent: int = 500
    tier_b_total: int = 500
    tier_b_follow_on: int = 250
    tier_b_recent: int = 250
    watchlist_total: int = 200
    watchlist_follow_on: int = 100
    watchlist_recent: int = 100


@dataclass(frozen=True)
class IPC4PairEvidence:
    code_a: str
    code_b: str
    origin_date: date
    application_count: int
    origin_application_count: int
    follow_on_application_count: int
    recent_application_count: int
    code_a_first_observed_date: date
    code_b_first_observed_date: date
    code_a_prior_application_count: int
    code_b_prior_application_count: int
    same_grant_support_application_count: int
    cross_grant_union_only_application_count: int


@dataclass(frozen=True)
class IPC4PairDecision:
    code_a: str
    code_b: str
    pair_status: str
    scale_tier: str | None
    component_history_status: str
    member_recency_status: str
    support_audit_status: str
    recent_application_share: float
    same_grant_support_share: float
    reason_codes: tuple[str, ...]
    support_reason_codes: tuple[str, ...]


def _add_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def _validate_counts(evidence: IPC4PairEvidence) -> None:
    counts = {
        "application_count": evidence.application_count,
        "origin_application_count": evidence.origin_application_count,
        "follow_on_application_count": evidence.follow_on_application_count,
        "recent_application_count": evidence.recent_application_count,
        "code_a_prior_application_count": evidence.code_a_prior_application_count,
        "code_b_prior_application_count": evidence.code_b_prior_application_count,
        "same_grant_support_application_count": (
            evidence.same_grant_support_application_count
        ),
        "cross_grant_union_only_application_count": (
            evidence.cross_grant_union_only_application_count
        ),
    }
    if evidence.application_count <= 0 or any(value < 0 for value in counts.values()):
        raise ValueError("application counts must be non-negative with a positive total")
    if (
        evidence.origin_application_count + evidence.follow_on_application_count
        != evidence.application_count
    ):
        raise ValueError("origin plus follow-on applications must equal the total")
    if evidence.recent_application_count > evidence.application_count:
        raise ValueError("recent applications exceed the total")
    if (
        evidence.same_grant_support_application_count
        + evidence.cross_grant_union_only_application_count
        != evidence.application_count
    ):
        raise ValueError("support audit counts must equal the total")


def _scale_tier(
    evidence: IPC4PairEvidence, thresholds: IPC4Thresholds
) -> str | None:
    if (
        evidence.application_count >= thresholds.tier_a_total
        and evidence.follow_on_application_count >= thresholds.tier_a_follow_on
        and evidence.recent_application_count >= thresholds.tier_a_recent
    ):
        return "A"
    if (
        evidence.application_count >= thresholds.tier_b_total
        and evidence.follow_on_application_count >= thresholds.tier_b_follow_on
        and evidence.recent_application_count >= thresholds.tier_b_recent
    ):
        return "B"
    if (
        evidence.application_count >= thresholds.watchlist_total
        and evidence.follow_on_application_count >= thresholds.watchlist_follow_on
        and evidence.recent_application_count >= thresholds.watchlist_recent
    ):
        return "WATCHLIST"
    return None


def evaluate_pair(
    evidence: IPC4PairEvidence, thresholds: IPC4Thresholds
) -> IPC4PairDecision:
    """Apply pre-data structural gates to one application-level IPC4 pair."""

    _validate_counts(evidence)
    reasons: list[str] = []
    history_reasons: list[str] = []
    if evidence.origin_date < thresholds.origin_start:
        reasons.append("ORIGIN_BEFORE_STRICT_WINDOW")
    if evidence.origin_date > thresholds.origin_end:
        reasons.append("ORIGIN_AFTER_STRICT_WINDOW")
    if (
        _add_years(
            evidence.code_a_first_observed_date,
            thresholds.min_component_prior_years,
        )
        > evidence.origin_date
    ):
        history_reasons.append("COMPONENT_A_TOO_YOUNG")
    if (
        _add_years(
            evidence.code_b_first_observed_date,
            thresholds.min_component_prior_years,
        )
        > evidence.origin_date
    ):
        history_reasons.append("COMPONENT_B_TOO_YOUNG")
    if (
        evidence.code_a_prior_application_count
        < thresholds.min_component_prior_applications
    ):
        history_reasons.append("COMPONENT_A_TOO_SPARSE")
    if (
        evidence.code_b_prior_application_count
        < thresholds.min_component_prior_applications
    ):
        history_reasons.append("COMPONENT_B_TOO_SPARSE")
    reasons.extend(history_reasons)

    recent_share = evidence.recent_application_count / evidence.application_count
    member_recency_status = "PASS"
    if recent_share < thresholds.min_recent_share:
        member_recency_status = "FAIL"
        reasons.append("RECENT_SHARE_TOO_LOW")

    tier = _scale_tier(evidence, thresholds)
    if tier is None:
        reasons.append("PAIR_SCALE_TOO_SMALL")

    support_share = (
        evidence.same_grant_support_application_count / evidence.application_count
    )
    support_reason_codes: tuple[str, ...] = ()
    if evidence.cross_grant_union_only_application_count:
        support_status = "CROSS_GRANT_UNION_ONLY_PRESENT"
        support_reason_codes = ("CROSS_GRANT_UNION_ONLY_PRESENT",)
    else:
        support_status = "ALL_MEMBERS_HAVE_SAME_GRANT_SUPPORT"

    history_status = "HOLD" if history_reasons else "PASS"
    if evidence.origin_date > thresholds.origin_end:
        pair_status = "IPC4_TRAJECTORY_RIGHT_CENSORED_HOLD"
    elif evidence.origin_date < thresholds.origin_start:
        if tier is not None and member_recency_status == "PASS":
            pair_status = "EARLY_LARGE_TRAJECTORY_REFERENCE"
        elif member_recency_status != "PASS":
            pair_status = "IPC4_TRAJECTORY_MEMBER_RECENCY_FAIL"
        else:
            pair_status = "IPC4_TRAJECTORY_SCALE_INSUFFICIENT"
    elif history_status != "PASS" and tier is not None and member_recency_status == "PASS":
        pair_status = "IPC4_TRAJECTORY_COMPONENT_HISTORY_HOLD"
    elif member_recency_status != "PASS":
        pair_status = "IPC4_TRAJECTORY_MEMBER_RECENCY_FAIL"
    elif tier == "A":
        pair_status = "IPC4_TRAJECTORY_CANDIDATE_A"
    elif tier == "B":
        pair_status = "IPC4_TRAJECTORY_CANDIDATE_B"
    elif tier == "WATCHLIST":
        pair_status = "IPC4_TRAJECTORY_WATCHLIST"
    else:
        pair_status = "IPC4_TRAJECTORY_SCALE_INSUFFICIENT"

    return IPC4PairDecision(
        code_a=evidence.code_a,
        code_b=evidence.code_b,
        pair_status=pair_status,
        scale_tier=tier,
        component_history_status=history_status,
        member_recency_status=member_recency_status,
        support_audit_status=support_status,
        recent_application_share=recent_share,
        same_grant_support_share=support_share,
        reason_codes=tuple(reasons),
        support_reason_codes=support_reason_codes,
    )
