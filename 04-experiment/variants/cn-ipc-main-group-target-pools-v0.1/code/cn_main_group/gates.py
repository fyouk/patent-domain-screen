from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class MainGroupThresholds:
    code_recent_start: date = date(2015, 1, 1)
    code_very_recent_start: date = date(2020, 1, 1)
    recent_member_start: date = date(2020, 1, 1)
    recent_member_end: date = date(2024, 12, 31)
    min_recent_share: float = 0.50
    max_legacy_pre_code_share: float = 0.15
    warning_blocks_code_vintage: bool = False
    tier_a_total: int = 1_000
    tier_a_recent: int = 500
    tier_b_total: int = 500
    tier_b_recent: int = 250
    watchlist_total: int = 200
    watchlist_recent: int = 100


@dataclass(frozen=True)
class MainGroupEvidence:
    ipc_main_group: str
    scheme_entry_type: str | None
    entry_type_at_snapshot: str | None
    first_classifying_date: date | None
    current_contiguous_classifying_start: date | None
    warning_applies: bool | None
    concordance_status: str | None
    application_count: int
    recent_application_count: int
    legacy_pre_code_application_count: int


@dataclass(frozen=True)
class MainGroupDecision:
    code_vintage_bucket: str
    code_vintage_status: str
    lineage_status: str
    member_recency_status: str
    scale_tier: str | None
    pool_status: str
    recent_application_share: float | None
    legacy_pre_code_share: float | None
    reason_codes: tuple[str, ...]
    lineage_reason_codes: tuple[str, ...]


def evaluate_main_group(
    evidence: MainGroupEvidence,
    thresholds: MainGroupThresholds,
) -> MainGroupDecision:
    """Evaluate administrative code vintage and member recency separately."""

    total = evidence.application_count
    recent_share = (
        evidence.recent_application_count / total if total else None
    )
    legacy_share = (
        evidence.legacy_pre_code_application_count / total if total else None
    )

    first = evidence.first_classifying_date
    if first is None:
        bucket = "UNKNOWN"
    elif first >= thresholds.code_very_recent_start:
        bucket = "VERY_RECENT_2020_PLUS"
    elif first >= thresholds.code_recent_start:
        bucket = "RECENT_2015_2019"
    else:
        bucket = "OLDER_PRE_2015"

    code_reasons: list[str] = []
    if evidence.scheme_entry_type != "K" or evidence.entry_type_at_snapshot != "K":
        code_reasons.append("NOT_CURRENT_CLASSIFYING_ENTRY")
    if first is None or evidence.current_contiguous_classifying_start is None:
        code_reasons.append("CODE_VINTAGE_EVIDENCE_MISSING")
    elif first < thresholds.code_recent_start:
        code_reasons.append("CODE_FIRST_CLASSIFYING_TOO_OLD")
    elif evidence.current_contiguous_classifying_start != first:
        code_reasons.append("DISCONTINUOUS_CLASSIFYING_HISTORY")
    if evidence.warning_applies is None:
        code_reasons.append("WARNING_EVIDENCE_MISSING")
    elif evidence.warning_applies and thresholds.warning_blocks_code_vintage:
        code_reasons.append("RECLASSIFICATION_WARNING")
    code_status = "PASS" if not code_reasons else "HOLD"

    lineage_reasons: list[str] = []
    if evidence.warning_applies:
        lineage_reasons.append("RECLASSIFICATION_WARNING")
    if evidence.concordance_status not in {"NOT_REQUIRED", "RESOLVED"}:
        lineage_reasons.append(
            evidence.concordance_status or "CONCORDANCE_EVIDENCE_MISSING"
        )
    lineage_status = "PASS" if not lineage_reasons else "HOLD"

    member_reasons: list[str] = []
    if recent_share is None or recent_share < thresholds.min_recent_share:
        member_reasons.append("RECENT_MEMBER_SHARE_TOO_LOW")
    if legacy_share is None or legacy_share > thresholds.max_legacy_pre_code_share:
        member_reasons.append("LEGACY_PRE_CODE_SHARE_TOO_HIGH")
    member_status = "PASS" if not member_reasons else "FAIL"

    scale_tier: str | None = None
    if (
        total >= thresholds.tier_a_total
        and evidence.recent_application_count >= thresholds.tier_a_recent
    ):
        scale_tier = "A"
    elif (
        total >= thresholds.tier_b_total
        and evidence.recent_application_count >= thresholds.tier_b_recent
    ):
        scale_tier = "B"
    elif (
        total >= thresholds.watchlist_total
        and evidence.recent_application_count >= thresholds.watchlist_recent
    ):
        scale_tier = "WATCHLIST"

    if code_status != "PASS":
        pool_status = "IPC_MAIN_GROUP_CODE_VINTAGE_HOLD"
    elif member_status != "PASS":
        pool_status = "IPC_MAIN_GROUP_MEMBER_RECENCY_FAIL"
    elif scale_tier == "A":
        pool_status = "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_A"
    elif scale_tier == "B":
        pool_status = "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_B"
    elif scale_tier == "WATCHLIST":
        pool_status = "IPC_MAIN_GROUP_TARGET_POOL_WATCHLIST"
    else:
        pool_status = "IPC_MAIN_GROUP_SCALE_INSUFFICIENT"

    return MainGroupDecision(
        code_vintage_bucket=bucket,
        code_vintage_status=code_status,
        lineage_status=lineage_status,
        member_recency_status=member_status,
        scale_tier=scale_tier,
        pool_status=pool_status,
        recent_application_share=recent_share,
        legacy_pre_code_share=legacy_share,
        reason_codes=tuple(code_reasons + member_reasons),
        lineage_reason_codes=tuple(lineage_reasons),
    )
