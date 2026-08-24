"""Load and fail-closed validate the frozen recency-v0.2 configuration."""

from __future__ import annotations

import hashlib
import json
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class RecencyConfig:
    snapshot_date: date
    origin_start: date
    origin_end: date
    recent_grant_start: date
    recent_grant_end: date
    primary_scale: int
    retention_scale: int
    sensitivity_scales: tuple[int, ...]
    min_follow_on: int
    min_component_prior_years: int
    min_component_prior_patents: int
    min_recent_follow_on_grants: int
    primary_citation_window_years: int
    sensitivity_citation_window_years: tuple[int, ...]
    min_window_eligible_patents: int
    max_median_forward_citations: float
    min_zero_citation_share: float
    low_percentile: float
    primary_order: str
    min_code_age_years: int
    min_origin_both_inventive: int


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_spec_lock(
    *, config_path: Path, method_path: Path, lock_path: Path
) -> list[str]:
    """Return stable issues unless the pre-result config and method lock matches."""

    path = Path(lock_path)
    if not path.is_file():
        return ["SPEC_LOCK_MISSING"]
    try:
        lock = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return ["SPEC_LOCK_UNREADABLE"]
    issues: list[str] = []
    if lock.get("schema_version") != 1:
        issues.append("SPEC_LOCK_SCHEMA_MISMATCH")
    if lock.get("spec_version") != "recency-v0.2":
        issues.append("SPEC_LOCK_VERSION_MISMATCH")
    if lock.get("state") != "FROZEN":
        issues.append("SPEC_LOCK_NOT_FROZEN")
    if lock.get("candidate_outputs_observed_before_freeze") is not False:
        issues.append("SPEC_LOCK_RESULT_BLINDNESS_NOT_CONFIRMED")
    if lock.get("config_sha256") != _sha256(Path(config_path)):
        issues.append("SPEC_LOCK_CONFIG_HASH_MISMATCH")
    if lock.get("method_sha256") != _sha256(Path(method_path)):
        issues.append("SPEC_LOCK_METHOD_HASH_MISMATCH")
    return issues


def _positive_int(value: object, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def load_and_validate_config(path: Path) -> RecencyConfig:
    """Load the one supported specification and reject semantic drift."""

    with Path(path).open("rb") as source:
        raw = tomllib.load(source)

    if raw.get("spec", {}).get("name") != "recency-v0.2":
        raise ValueError("spec.name must be recency-v0.2")

    snapshot = date.fromisoformat(raw["snapshot"]["date"])
    origin_start = date.fromisoformat(raw["origin"]["start"])
    origin_end = date.fromisoformat(raw["origin"]["end"])
    recent_start = date.fromisoformat(raw["recent_activity"]["grant_start"])
    recent_end = date.fromisoformat(raw["recent_activity"]["grant_end"])
    if origin_start > origin_end or origin_end != snapshot:
        raise ValueError("origin interval must end at the snapshot")
    if recent_start > recent_end or recent_end != snapshot:
        raise ValueError("recent activity interval must end at the snapshot")
    if raw["origin"].get("primary_order") != "origin_date_desc":
        raise ValueError("weighted or non-recency primary ordering is forbidden")
    if raw["recent_activity"].get("membership_scope") != "follow_on_only":
        raise ValueError("recent activity must be based on follow-on members")

    primary_scale = _positive_int(
        raw["scale"]["min_domain_patents"], "min_domain_patents"
    )
    retention_scale = _positive_int(
        raw["scale"]["retention_min_domain_patents"],
        "retention_min_domain_patents",
    )
    sensitivity_scales = tuple(
        _positive_int(value, "sensitivity_domain_patents")
        for value in raw["scale"]["sensitivity_domain_patents"]
    )
    if retention_scale > primary_scale or retention_scale not in sensitivity_scales:
        raise ValueError("retention scale must be a registered primary sensitivity")

    primary_window = _positive_int(
        raw["citation"]["primary_window_years"], "primary_window_years"
    )
    sensitivity_windows = tuple(
        _positive_int(value, "sensitivity_window_years")
        for value in raw["citation"]["sensitivity_window_years"]
    )
    if primary_window in sensitivity_windows:
        raise ValueError("primary citation window must not be repeated as sensitivity")
    zero_share = float(raw["citation"]["min_zero_citation_share"])
    percentile = float(raw["citation"]["low_percentile"])
    if not 0 <= zero_share <= 1 or not 0 <= percentile <= 1:
        raise ValueError("citation shares and percentiles must be within [0, 1]")

    return RecencyConfig(
        snapshot_date=snapshot,
        origin_start=origin_start,
        origin_end=origin_end,
        recent_grant_start=recent_start,
        recent_grant_end=recent_end,
        primary_scale=primary_scale,
        retention_scale=retention_scale,
        sensitivity_scales=sensitivity_scales,
        min_follow_on=_positive_int(
            raw["scale"]["min_follow_on_patents"], "min_follow_on_patents"
        ),
        min_component_prior_years=_positive_int(
            raw["component_maturity"]["min_prior_years"], "min_prior_years"
        ),
        min_component_prior_patents=_positive_int(
            raw["component_maturity"]["min_prior_patents"], "min_prior_patents"
        ),
        min_recent_follow_on_grants=_positive_int(
            raw["recent_activity"]["min_recent_grants"], "min_recent_grants"
        ),
        primary_citation_window_years=primary_window,
        sensitivity_citation_window_years=sensitivity_windows,
        min_window_eligible_patents=_positive_int(
            raw["citation"]["min_window_eligible_patents"],
            "min_window_eligible_patents",
        ),
        max_median_forward_citations=float(
            raw["citation"]["max_median_forward_citations"]
        ),
        min_zero_citation_share=zero_share,
        low_percentile=percentile,
        primary_order=raw["origin"]["primary_order"],
        min_code_age_years=_positive_int(
            raw["ipc_version"]["min_code_age_years_at_origin"],
            "min_code_age_years_at_origin",
        ),
        min_origin_both_inventive=_positive_int(
            raw["ipc_version"]["min_origin_patents_with_both_codes_inventive"],
            "min_origin_patents_with_both_codes_inventive",
        ),
    )
