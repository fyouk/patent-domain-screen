"""Fail-closed assessment assembly for the frozen recency-v0.2 run."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from .config import RecencyConfig
from .gates import (
    CITATION_NOT_MATURE,
    NO_TARGET,
    NUMERIC_PASS,
    STRUCTURAL,
    lower_midrank_percentile,
)


@dataclass(frozen=True)
class AssessmentBuildResult:
    structural_candidate_count: int
    primary_candidate_count: int
    numeric_pass_count: int
    citation_not_mature_count: int
    distinct_primary_member_set_count: int
    largest_exact_member_set_pair_cluster: int
    audit_queue_exhausted: bool
    run_status: str | None


_RANKING_SCHEMA = pa.schema(
    [
        ("display_rank", pa.int64()),
        ("same_origin_date_rank", pa.int64()),
        ("code_a", pa.string()),
        ("code_b", pa.string()),
        ("origin_date", pa.date32()),
        ("origin_year", pa.int32()),
        ("patent_count", pa.int64()),
        ("eligible_patent_count_1y", pa.int64()),
        ("origin_year_peer_count_1y", pa.int64()),
        ("mean_forward_citations_1y", pa.float64()),
        ("median_forward_citations_1y", pa.float64()),
        ("p90_forward_citations_1y", pa.int64()),
        ("zero_citation_share_1y", pa.float64()),
        ("low_citation_midrank_1y", pa.float64()),
        ("numeric_gate_pass", pa.bool_()),
        ("status", pa.string()),
        ("reason_codes", pa.list_(pa.string())),
    ]
)

ASSESSMENT_SCHEMA = pa.schema(
    [
        *_RANKING_SCHEMA,
        ("origin_patent_count", pa.int64()),
        ("follow_on_patent_count", pa.int64()),
        ("recent_member_grant_count", pa.int64()),
        ("recent_follow_on_grant_count", pa.int64()),
        ("recent_member_grant_share", pa.float64()),
        ("last_filing_date", pa.date32()),
        ("last_filing_lag_days", pa.int64()),
        ("meets_scale_20", pa.bool_()),
        ("meets_primary_scale_30", pa.bool_()),
        ("meets_scale_50", pa.bool_()),
        ("meets_scale_100", pa.bool_()),
        ("version_batch_id", pa.int64()),
        ("version_disposition", pa.string()),
        ("origin_role_disposition", pa.string()),
        ("audit_disposition", pa.string()),
        ("audit_blockers", pa.list_(pa.string())),
        ("eligible_patent_count_2y", pa.int64()),
        ("mean_forward_citations_2y", pa.float64()),
        ("median_forward_citations_2y", pa.float64()),
        ("p90_forward_citations_2y", pa.int64()),
        ("zero_citation_share_2y", pa.float64()),
        ("eligible_patent_count_3y", pa.int64()),
        ("mean_forward_citations_3y", pa.float64()),
        ("median_forward_citations_3y", pa.float64()),
        ("p90_forward_citations_3y", pa.int64()),
        ("zero_citation_share_3y", pa.float64()),
        ("semantic_audit_status", pa.string()),
        ("family_dedup_status", pa.string()),
        ("recall_audit_status", pa.string()),
    ]
)


_STRUCTURAL_COLUMNS = (
    "code_a",
    "code_b",
    "origin_date",
    "patent_count",
    "origin_patent_count",
    "follow_on_patent_count",
    "recent_member_grant_count",
    "recent_follow_on_grant_count",
    "recent_member_grant_share",
    "last_filing_date",
    "last_filing_lag_days",
    "meets_scale_20",
    "meets_primary_scale_30",
    "meets_scale_50",
    "meets_scale_100",
)

_VERSION_COLUMNS = (
    "code_a",
    "code_b",
    "origin_date",
    "version_batch_id",
    "version_disposition",
    "origin_role_disposition",
    "audit_disposition",
    "audit_blockers",
)

_WINDOW_COLUMNS = (
    "code_a",
    "code_b",
    "origin_date",
    "patent_count",
    "meets_primary_scale_30",
    "window_years",
    "eligible_patent_count",
    "mean_forward_citations",
    "median_forward_citations",
    "p90_forward_citations",
    "zero_citation_share",
)


def _read_rows(path: Path, columns: Iterable[str]) -> list[dict[str, Any]]:
    path = Path(path)
    requested = tuple(columns)
    available = set(pq.read_schema(path).names)
    missing = sorted(set(requested) - available)
    if missing:
        raise ValueError(f"missing Parquet columns in {path}: {missing}")
    return pq.read_table(path, columns=list(requested)).to_pylist()


def _as_date(value: Any, *, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as error:
            raise ValueError(f"invalid {field}: {value!r}") from error
    raise ValueError(f"invalid {field}: {value!r}")


def _pair_key(row: Mapping[str, Any]) -> tuple[str, str]:
    code_a = str(row["code_a"])
    code_b = str(row["code_b"])
    if not code_a or not code_b or code_a >= code_b:
        raise ValueError(f"invalid canonical pair: {(code_a, code_b)!r}")
    return code_a, code_b


def _index_unique(
    rows: Iterable[dict[str, Any]], *, label: str
) -> dict[tuple[str, str], dict[str, Any]]:
    result: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = _pair_key(row)
        if key in result:
            raise ValueError(f"duplicate {label} pair: {key}")
        result[key] = row
    return result


def _normalize_structural_rows(
    path: Path, config: RecencyConfig
) -> dict[tuple[str, str], dict[str, Any]]:
    indexed = _index_unique(_read_rows(path, _STRUCTURAL_COLUMNS), label="structural")
    for key, row in indexed.items():
        row["code_a"], row["code_b"] = key
        row["origin_date"] = _as_date(row["origin_date"], field="origin_date")
        row["last_filing_date"] = _as_date(
            row["last_filing_date"], field="last_filing_date"
        )
        patent_count = int(row["patent_count"])
        origin_count = int(row["origin_patent_count"])
        follow_on_count = int(row["follow_on_patent_count"])
        if patent_count < config.retention_scale:
            raise ValueError(f"structural pair below retention scale: {key}")
        if origin_count <= 0 or origin_count + follow_on_count != patent_count:
            raise ValueError(f"structural origin/follow-on count mismatch: {key}")
        if follow_on_count < config.min_follow_on:
            raise ValueError(f"structural pair below follow-on scale: {key}")
        expected_flags = {
            "meets_scale_20": patent_count >= 20,
            "meets_primary_scale_30": patent_count >= config.primary_scale,
            "meets_scale_50": patent_count >= 50,
            "meets_scale_100": patent_count >= 100,
        }
        for field, expected in expected_flags.items():
            if bool(row[field]) != expected:
                raise ValueError(f"structural scale flag mismatch for {key}: {field}")
            row[field] = expected
        row["patent_count"] = patent_count
        for field in (
            "origin_patent_count",
            "follow_on_patent_count",
            "recent_member_grant_count",
            "recent_follow_on_grant_count",
            "last_filing_lag_days",
        ):
            row[field] = int(row[field])
        row["recent_member_grant_share"] = float(row["recent_member_grant_share"])
    return indexed


def _load_memberships(
    path: Path,
    structural: Mapping[tuple[str, str], Mapping[str, Any]],
) -> tuple[dict[tuple[str, str], tuple[str, ...]], int, int]:
    rows = _read_rows(path, ("code_a", "code_b", "patent_id"))
    grouped: dict[tuple[str, str], set[str]] = defaultdict(set)
    all_patents: set[str] = set()
    for row in rows:
        key = _pair_key(row)
        if key not in structural:
            raise ValueError(f"membership has no structural pair: {key}")
        patent_id = str(row["patent_id"])
        if not patent_id or patent_id in grouped[key]:
            raise ValueError(
                f"duplicate or empty structural membership: {(*key, patent_id)}"
            )
        grouped[key].add(patent_id)
        all_patents.add(patent_id)
    if set(grouped) != set(structural):
        raise ValueError("structural membership pair coverage mismatch")
    for key, pair in structural.items():
        if len(grouped[key]) != int(pair["patent_count"]):
            raise ValueError(f"structural membership count mismatch: {key}")
    normalized = {key: tuple(sorted(values)) for key, values in grouped.items()}
    return normalized, len(rows), len(all_patents)


def _normalize_windows(
    path: Path,
    structural: Mapping[tuple[str, str], Mapping[str, Any]],
    config: RecencyConfig,
) -> dict[tuple[str, str, int], dict[str, Any]]:
    expected_years = {
        config.primary_citation_window_years,
        *config.sensitivity_citation_window_years,
    }
    result: dict[tuple[str, str, int], dict[str, Any]] = {}
    for row in _read_rows(path, _WINDOW_COLUMNS):
        pair_key = _pair_key(row)
        years = int(row["window_years"])
        key = (*pair_key, years)
        if pair_key not in structural or years not in expected_years:
            raise ValueError(f"unexpected citation window key: {key}")
        if key in result:
            raise ValueError(f"duplicate citation window key: {key}")
        pair = structural[pair_key]
        origin_date = _as_date(row["origin_date"], field="origin_date")
        if (
            origin_date != pair["origin_date"]
            or int(row["patent_count"]) != pair["patent_count"]
            or bool(row["meets_primary_scale_30"]) != pair["meets_primary_scale_30"]
        ):
            raise ValueError(f"citation window structural mismatch: {key}")
        eligible = int(row["eligible_patent_count"])
        if not 0 <= eligible <= pair["patent_count"]:
            raise ValueError(f"invalid eligible citation count: {key}")
        result[key] = {
            **row,
            "code_a": pair_key[0],
            "code_b": pair_key[1],
            "origin_date": origin_date,
            "patent_count": pair["patent_count"],
            "meets_primary_scale_30": pair["meets_primary_scale_30"],
            "window_years": years,
            "eligible_patent_count": eligible,
        }
    expected_keys = {
        (*pair_key, years) for pair_key in structural for years in expected_years
    }
    if set(result) != expected_keys:
        raise ValueError("citation window coverage mismatch")
    return result


def _recompute_ranking(
    structural: Mapping[tuple[str, str], Mapping[str, Any]],
    windows: Mapping[tuple[str, str, int], Mapping[str, Any]],
    config: RecencyConfig,
) -> list[dict[str, Any]]:
    primary_year = config.primary_citation_window_years
    primary_metrics = {
        key: windows[(*key, primary_year)]
        for key, pair in structural.items()
        if pair["meets_primary_scale_30"]
    }
    mature_by_year: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for metrics in primary_metrics.values():
        if metrics["eligible_patent_count"] >= config.min_window_eligible_patents:
            mature_by_year[metrics["origin_date"].year].append(metrics)

    ranking: list[dict[str, Any]] = []
    for key, metrics in primary_metrics.items():
        origin_year = metrics["origin_date"].year
        eligible = int(metrics["eligible_patent_count"])
        peers = mature_by_year.get(origin_year, [])
        peer_medians = [row["median_forward_citations"] for row in peers]
        own_median = metrics["median_forward_citations"]
        midrank = (
            lower_midrank_percentile(float(own_median), peer_medians)
            if eligible >= config.min_window_eligible_patents
            and own_median is not None
            and all(value is not None for value in peer_medians)
            else None
        )
        if eligible < config.min_window_eligible_patents:
            status = CITATION_NOT_MATURE
            reasons = ["CITATION_WINDOW_SAMPLE_TOO_SMALL"]
        else:
            reasons: list[str] = []
            if len(peers) <= 1:
                reasons.append("ORIGIN_YEAR_PEER_SET_TOO_SMALL")
            if (
                metrics["median_forward_citations"] is None
                or metrics["zero_citation_share"] is None
                or midrank is None
            ):
                reasons.append("MISSING_CITATION_METRICS")
            if not reasons:
                if (
                    metrics["median_forward_citations"]
                    > config.max_median_forward_citations
                ):
                    reasons.append("MEDIAN_CITATIONS_TOO_HIGH")
                if metrics["zero_citation_share"] < config.min_zero_citation_share:
                    reasons.append("ZERO_CITATION_SHARE_TOO_LOW")
                if midrank > config.low_percentile:
                    reasons.append("CITATION_PERCENTILE_TOO_HIGH")
            status = STRUCTURAL if reasons else NUMERIC_PASS
        ranking.append(
            {
                "display_rank": 0,
                "same_origin_date_rank": 0,
                "code_a": key[0],
                "code_b": key[1],
                "origin_date": metrics["origin_date"],
                "origin_year": origin_year,
                "patent_count": int(metrics["patent_count"]),
                "eligible_patent_count_1y": eligible,
                "origin_year_peer_count_1y": len(peers),
                "mean_forward_citations_1y": metrics["mean_forward_citations"],
                "median_forward_citations_1y": metrics["median_forward_citations"],
                "p90_forward_citations_1y": metrics["p90_forward_citations"],
                "zero_citation_share_1y": metrics["zero_citation_share"],
                "low_citation_midrank_1y": midrank,
                "numeric_gate_pass": status == NUMERIC_PASS,
                "status": status,
                "reason_codes": reasons,
            }
        )
    ranking.sort(
        key=lambda row: (
            -row["origin_date"].toordinal(),
            row["code_a"],
            row["code_b"],
        )
    )
    date_counts: dict[date, int] = defaultdict(int)
    for display_rank, row in enumerate(ranking, start=1):
        row["display_rank"] = display_rank
        date_counts[row["origin_date"]] += 1
        row["same_origin_date_rank"] = date_counts[row["origin_date"]]
    return ranking


def _validated_ranking(
    path: Path, expected_rows: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    observed_rows = _read_rows(path, _RANKING_SCHEMA.names)
    observed = pa.Table.from_pylist(observed_rows, schema=_RANKING_SCHEMA)
    expected = pa.Table.from_pylist(list(expected_rows), schema=_RANKING_SCHEMA)
    if not observed.equals(expected):
        raise ValueError("primary ranking does not match recomputed citation metrics")
    return list(expected_rows)


def _normalize_versions(
    path: Path,
    primary_keys: set[tuple[str, str]],
    structural: Mapping[tuple[str, str], Mapping[str, Any]],
) -> dict[tuple[str, str], dict[str, Any]]:
    versions = _index_unique(_read_rows(path, _VERSION_COLUMNS), label="version audit")
    if set(versions) != primary_keys:
        raise ValueError("version audit primary-pair coverage mismatch")
    for key, row in versions.items():
        row["code_a"], row["code_b"] = key
        row["origin_date"] = _as_date(row["origin_date"], field="origin_date")
        if row["origin_date"] != structural[key]["origin_date"]:
            raise ValueError(f"version audit origin mismatch: {key}")
        row["version_batch_id"] = int(row["version_batch_id"])
        row["audit_blockers"] = list(row["audit_blockers"] or [])
    return versions


def _assemble_rows(
    ranking: Sequence[Mapping[str, Any]],
    structural: Mapping[tuple[str, str], Mapping[str, Any]],
    versions: Mapping[tuple[str, str], Mapping[str, Any]],
    windows: Mapping[tuple[str, str, int], Mapping[str, Any]],
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for ranking_row in ranking:
        key = _pair_key(ranking_row)
        pair = structural[key]
        version = versions[key]
        row = dict(ranking_row)
        for field in (
            "origin_patent_count",
            "follow_on_patent_count",
            "recent_member_grant_count",
            "recent_follow_on_grant_count",
            "recent_member_grant_share",
            "last_filing_date",
            "last_filing_lag_days",
            "meets_scale_20",
            "meets_primary_scale_30",
            "meets_scale_50",
            "meets_scale_100",
        ):
            row[field] = pair[field]
        for field in (
            "version_batch_id",
            "version_disposition",
            "origin_role_disposition",
            "audit_disposition",
            "audit_blockers",
        ):
            row[field] = version[field]
        for years in (2, 3):
            metrics = windows[(*key, years)]
            for source_field in (
                "eligible_patent_count",
                "mean_forward_citations",
                "median_forward_citations",
                "p90_forward_citations",
                "zero_citation_share",
            ):
                row[f"{source_field}_{years}y"] = metrics[source_field]
        row["semantic_audit_status"] = (
            "SEMANTIC_AUDIT_PENDING"
            if row["status"] == NUMERIC_PASS
            else "NOT_APPLICABLE_NO_NUMERIC_PASS"
        )
        row["family_dedup_status"] = "FAMILY_DEDUP_PENDING"
        row["recall_audit_status"] = "RECALL_NOT_AUDITED"
        result.append(row)
    return result


def _member_set_summary(
    memberships: Mapping[tuple[str, str], tuple[str, ...]],
    primary_keys: set[tuple[str, str]],
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, ...], list[tuple[str, str]]] = defaultdict(list)
    for key in primary_keys:
        groups[memberships[key]].append(key)
    result: list[dict[str, Any]] = []
    for patent_ids, pair_keys in groups.items():
        canonical = json.dumps(
            list(patent_ids), ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        pairs = [
            {"code_a": code_a, "code_b": code_b} for code_a, code_b in sorted(pair_keys)
        ]
        result.append(
            {
                "member_set_sha256": hashlib.sha256(canonical).hexdigest(),
                "member_count": len(patent_ids),
                "pair_count": len(pairs),
                "pairs": pairs,
            }
        )
    result.sort(
        key=lambda row: (
            row["member_set_sha256"],
            json.dumps(row["pairs"], sort_keys=True, separators=(",", ":")),
        )
    )
    return result


def _counter(rows: Iterable[Mapping[str, Any]], field: str) -> dict[str, int]:
    return dict(sorted(Counter(str(row[field]) for row in rows).items()))


def _build_summary(
    *,
    structural: Mapping[tuple[str, str], Mapping[str, Any]],
    membership_row_count: int,
    distinct_candidate_patents: int,
    versions: Mapping[tuple[str, str], Mapping[str, Any]],
    ranking: Sequence[Mapping[str, Any]],
    windows: Mapping[tuple[str, str, int], Mapping[str, Any]],
    exact_member_sets: Sequence[Mapping[str, Any]],
    config: RecencyConfig,
) -> dict[str, Any]:
    numeric_count = sum(row["status"] == NUMERIC_PASS for row in ranking)
    immature_count = sum(row["status"] == CITATION_NOT_MATURE for row in ranking)
    audit_queue_exhausted = numeric_count == 0
    version_rows = list(versions.values())
    reason_counts = Counter(reason for row in ranking for reason in row["reason_codes"])
    origins = [row["origin_date"] for row in ranking]
    window_diagnostics: dict[str, dict[str, int]] = {}
    for years in sorted(
        {
            config.primary_citation_window_years,
            *config.sensitivity_citation_window_years,
        }
    ):
        rows = [row for key, row in windows.items() if key[2] == years]
        eligible = [int(row["eligible_patent_count"]) for row in rows]
        window_diagnostics[str(years)] = {
            "pair_count": len(rows),
            "primary_pair_count": sum(
                bool(row["meets_primary_scale_30"]) for row in rows
            ),
            "eligible_patent_count_total": sum(eligible),
            "pairs_with_any_eligible_members": sum(value > 0 for value in eligible),
            "pairs_meeting_primary_minimum": sum(
                value >= config.min_window_eligible_patents for value in eligible
            ),
            "minimum_eligible_patent_count": min(eligible, default=0),
            "maximum_eligible_patent_count": max(eligible, default=0),
        }
    limitations = [
        "US grant observation unit; no DOCDB/simple-family deduplication.",
        (
            f"{immature_count} structurally eligible recent pairs have fewer than "
            f"{config.min_window_eligible_patents} complete one-year citation windows."
        ),
        (
            f"{len(ranking)} primary IPC pairs collapse to "
            f"{len(exact_member_sets)} exact grant-member sets."
        ),
        "No semantic boundary audit is represented in assessment inputs.",
        "Recall outside the two-code seed is not audited.",
    ]
    return {
        "schema_version": "recency-run-summary-v1",
        "spec_version": "recency-v0.2",
        "snapshot_date": config.snapshot_date.isoformat(),
        "counts": {
            "boundary_audited_candidates": 0,
            "citation_not_mature_pairs": immature_count,
            "combined_version_role_audit": _counter(version_rows, "audit_disposition"),
            "distinct_candidate_patents": distinct_candidate_patents,
            "largest_exact_member_set_pair_cluster": max(
                (int(row["pair_count"]) for row in exact_member_sets), default=0
            ),
            "meets_scale_100_pairs": sum(
                bool(row["meets_scale_100"]) for row in structural.values()
            ),
            "meets_scale_20_pairs": sum(
                bool(row["meets_scale_20"]) for row in structural.values()
            ),
            "meets_scale_50_pairs": sum(
                bool(row["meets_scale_50"]) for row in structural.values()
            ),
            "numeric_pass_pairs": numeric_count,
            "origin_role_disposition": _counter(
                version_rows, "origin_role_disposition"
            ),
            "primary_candidate_status": _counter(ranking, "status"),
            "primary_distinct_member_sets": len(exact_member_sets),
            "primary_reason_codes": dict(sorted(reason_counts.items())),
            "primary_scale_pairs": len(ranking),
            "scale_20_to_29_pairs": sum(
                bool(row["meets_scale_20"]) and not bool(row["meets_primary_scale_30"])
                for row in structural.values()
            ),
            "structural_membership_rows": membership_row_count,
            "structural_retained_pairs": len(structural),
            "version_disposition": _counter(version_rows, "version_disposition"),
        },
        "date_diagnostics": {
            "newest_primary_origin_date": max(origins).isoformat() if origins else None,
            "oldest_primary_origin_date": min(origins).isoformat() if origins else None,
            "primary_pairs_originating_2022_through_2024": sum(
                date(2022, 1, 1) <= value <= config.snapshot_date for value in origins
            ),
        },
        "citation_window_diagnostics": window_diagnostics,
        "exact_primary_member_sets": list(exact_member_sets),
        "frozen_primary_thresholds": {
            "citation_window_years": config.primary_citation_window_years,
            "component_prior_patents_min": config.min_component_prior_patents,
            "component_prior_years_min": config.min_component_prior_years,
            "eligible_member_min": config.min_window_eligible_patents,
            "follow_on_count_min": config.min_follow_on,
            "median_max": config.max_median_forward_citations,
            "origin_end": config.origin_end.isoformat(),
            "origin_start": config.origin_start.isoformat(),
            "patent_count_min": config.primary_scale,
            "recent_follow_on_grant_min": config.min_recent_follow_on_grants,
            "same_origin_year_lower_midrank_max": config.low_percentile,
            "zero_share_min": config.min_zero_citation_share,
        },
        "interpretation": (
            "No pair passed all frozen primary structural and one-year citation "
            "numeric gates; this does not claim that no recent technology exists."
            if audit_queue_exhausted
            else "At least one pair passed the frozen numeric gates; semantic audit "
            "is still required before any run-level target conclusion."
        ),
        "issues": [],
        "limitations": limitations,
        "run_status": NO_TARGET if audit_queue_exhausted else None,
        "selected_target": None,
        "audit_queue_exhausted": audit_queue_exhausted,
        "semantic_audit_required": not audit_queue_exhausted,
        "semantic_audit_reason": (
            "NUMERIC_PASS_QUEUE_EMPTY"
            if audit_queue_exhausted
            else "NUMERIC_PASS_QUEUE_PENDING"
        ),
    }


def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _write_csv(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
    fieldnames: Sequence[str],
) -> None:
    with Path(path).open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(
            target,
            fieldnames=fieldnames,
            extrasaction="raise",
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({field: _csv_value(row[field]) for field in fieldnames})


def _publish_outputs(
    *,
    parquet_outputs: Sequence[tuple[pa.Table, Path]],
    csv_outputs: Sequence[tuple[Sequence[Mapping[str, Any]], Sequence[str], Path]],
    summary: Mapping[str, Any],
    summary_path: Path,
) -> None:
    final_paths = [Path(path) for _, path in parquet_outputs]
    final_paths.extend(Path(path) for _, _, path in csv_outputs)
    final_paths.append(Path(summary_path))
    if len(final_paths) != len(set(final_paths)):
        raise ValueError("assessment output paths must be distinct")
    for path in final_paths:
        if path.exists():
            raise FileExistsError(path)

    staged: list[tuple[Path, Path]] = []
    published: list[tuple[Path, int, int]] = []
    try:
        for table, final_path in parquet_outputs:
            final_path = Path(final_path)
            final_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = final_path.with_name(f".{final_path.name}.{uuid4().hex}.tmp")
            staged.append((temporary, final_path))
            pq.write_table(table, temporary, compression="zstd")
            if pq.ParquetFile(temporary).metadata.num_rows != table.num_rows:
                raise RuntimeError(f"staged Parquet row count mismatch: {final_path}")
        for rows, fieldnames, final_path in csv_outputs:
            final_path = Path(final_path)
            final_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = final_path.with_name(f".{final_path.name}.{uuid4().hex}.tmp")
            staged.append((temporary, final_path))
            _write_csv(temporary, rows, fieldnames)
        final_summary_path = Path(summary_path)
        final_summary_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_summary = final_summary_path.with_name(
            f".{final_summary_path.name}.{uuid4().hex}.tmp"
        )
        staged.append((temporary_summary, final_summary_path))
        temporary_summary.write_text(
            json.dumps(
                summary,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
            + "\n",
            encoding="utf-8",
        )

        for temporary, final_path in staged:
            source_stat = temporary.stat()
            os.link(temporary, final_path, follow_symlinks=False)
            published.append((final_path, source_stat.st_dev, source_stat.st_ino))
            temporary.unlink()
    except BaseException:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)
        for path, expected_device, expected_inode in reversed(published):
            try:
                observed = path.stat()
                if (
                    observed.st_dev == expected_device
                    and observed.st_ino == expected_inode
                ):
                    path.unlink()
            except FileNotFoundError:
                pass
        raise


def build_assessment_outputs(
    *,
    structural_pairs_path: Path,
    structural_membership_path: Path,
    version_pair_audit_path: Path,
    primary_ranking_path: Path,
    pair_citation_windows_path: Path,
    candidate_assessment_output_path: Path,
    numeric_pass_output_path: Path,
    citation_not_mature_output_path: Path,
    run_summary_output_path: Path,
    primary_ranking_csv_output_path: Path,
    numeric_pass_csv_output_path: Path,
    citation_not_mature_csv_output_path: Path,
    config: RecencyConfig,
) -> AssessmentBuildResult:
    """Recompute the assessment layer and publish all seven files atomically.

    The run-level exhaustion flag is intentionally not caller supplied. With no
    semantic-audit input, only an empty numeric-pass queue proves exhaustion.
    """

    input_paths = (
        structural_pairs_path,
        structural_membership_path,
        version_pair_audit_path,
        primary_ranking_path,
        pair_citation_windows_path,
    )
    if any(not Path(path).is_file() for path in input_paths):
        raise FileNotFoundError("assessment input missing")
    structural = _normalize_structural_rows(Path(structural_pairs_path), config)
    memberships, membership_row_count, distinct_patents = _load_memberships(
        Path(structural_membership_path), structural
    )
    windows = _normalize_windows(Path(pair_citation_windows_path), structural, config)
    recomputed_ranking = _recompute_ranking(structural, windows, config)
    ranking = _validated_ranking(Path(primary_ranking_path), recomputed_ranking)
    primary_keys = {_pair_key(row) for row in ranking}
    versions = _normalize_versions(
        Path(version_pair_audit_path), primary_keys, structural
    )
    assessment_rows = _assemble_rows(ranking, structural, versions, windows)
    numeric_rows = [row for row in assessment_rows if row["status"] == NUMERIC_PASS]
    immature_rows = [
        row for row in assessment_rows if row["status"] == CITATION_NOT_MATURE
    ]
    exact_member_sets = _member_set_summary(memberships, primary_keys)
    summary = _build_summary(
        structural=structural,
        membership_row_count=membership_row_count,
        distinct_candidate_patents=distinct_patents,
        versions=versions,
        ranking=ranking,
        windows=windows,
        exact_member_sets=exact_member_sets,
        config=config,
    )
    assessment_table = pa.Table.from_pylist(assessment_rows, schema=ASSESSMENT_SCHEMA)
    numeric_table = pa.Table.from_pylist(numeric_rows, schema=ASSESSMENT_SCHEMA)
    immature_table = pa.Table.from_pylist(immature_rows, schema=ASSESSMENT_SCHEMA)
    _publish_outputs(
        parquet_outputs=(
            (assessment_table, Path(candidate_assessment_output_path)),
            (numeric_table, Path(numeric_pass_output_path)),
            (immature_table, Path(citation_not_mature_output_path)),
        ),
        csv_outputs=(
            (
                ranking,
                _RANKING_SCHEMA.names,
                Path(primary_ranking_csv_output_path),
            ),
            (
                numeric_rows,
                ASSESSMENT_SCHEMA.names,
                Path(numeric_pass_csv_output_path),
            ),
            (
                immature_rows,
                ASSESSMENT_SCHEMA.names,
                Path(citation_not_mature_csv_output_path),
            ),
        ),
        summary=summary,
        summary_path=Path(run_summary_output_path),
    )
    numeric_count = len(numeric_rows)
    return AssessmentBuildResult(
        structural_candidate_count=len(structural),
        primary_candidate_count=len(assessment_rows),
        numeric_pass_count=numeric_count,
        citation_not_mature_count=len(immature_rows),
        distinct_primary_member_set_count=len(exact_member_sets),
        largest_exact_member_set_pair_cluster=max(
            (int(row["pair_count"]) for row in exact_member_sets), default=0
        ),
        audit_queue_exhausted=numeric_count == 0,
        run_status=NO_TARGET if numeric_count == 0 else None,
    )


def validate_assessment_outputs(
    *,
    structural_pairs_path: Path,
    structural_membership_path: Path,
    version_pair_audit_path: Path,
    primary_ranking_path: Path,
    pair_citation_windows_path: Path,
    candidate_assessment_output_path: Path,
    numeric_pass_output_path: Path,
    citation_not_mature_output_path: Path,
    run_summary_output_path: Path,
    primary_ranking_csv_output_path: Path,
    numeric_pass_csv_output_path: Path,
    citation_not_mature_csv_output_path: Path,
    config: RecencyConfig,
) -> list[str]:
    """Rebuild in a temporary directory and compare every output field/order."""

    required = (
        structural_pairs_path,
        structural_membership_path,
        version_pair_audit_path,
        primary_ranking_path,
        pair_citation_windows_path,
        candidate_assessment_output_path,
        numeric_pass_output_path,
        citation_not_mature_output_path,
        run_summary_output_path,
        primary_ranking_csv_output_path,
        numeric_pass_csv_output_path,
        citation_not_mature_csv_output_path,
    )
    if any(not Path(path).is_file() for path in required):
        return ["ASSESSMENT_REQUIRED_INPUT_MISSING"]
    try:
        actual_summary = json.loads(
            Path(run_summary_output_path).read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return ["ASSESSMENT_RUN_SUMMARY_UNREADABLE"]
    if actual_summary.get("selected_target") is not None:
        return ["ASSESSMENT_SELECTED_TARGET_FORBIDDEN"]

    try:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            expected_paths = {
                "candidate": root / "candidate_assessment.parquet",
                "numeric": root / "numeric_pass_shortlist.parquet",
                "immature": root / "citation_not_mature_candidates.parquet",
                "summary": root / "run-summary.json",
                "ranking_csv": root / "primary_ranking.csv",
                "numeric_csv": root / "numeric_pass_shortlist.csv",
                "immature_csv": root / "citation_not_mature_candidates.csv",
            }
            build_assessment_outputs(
                structural_pairs_path=structural_pairs_path,
                structural_membership_path=structural_membership_path,
                version_pair_audit_path=version_pair_audit_path,
                primary_ranking_path=primary_ranking_path,
                pair_citation_windows_path=pair_citation_windows_path,
                candidate_assessment_output_path=expected_paths["candidate"],
                numeric_pass_output_path=expected_paths["numeric"],
                citation_not_mature_output_path=expected_paths["immature"],
                run_summary_output_path=expected_paths["summary"],
                primary_ranking_csv_output_path=expected_paths["ranking_csv"],
                numeric_pass_csv_output_path=expected_paths["numeric_csv"],
                citation_not_mature_csv_output_path=expected_paths["immature_csv"],
                config=config,
            )
            parquet_comparisons = (
                (
                    Path(candidate_assessment_output_path),
                    expected_paths["candidate"],
                    "ASSESSMENT_CANDIDATE_OUTPUT_MISMATCH",
                ),
                (
                    Path(numeric_pass_output_path),
                    expected_paths["numeric"],
                    "ASSESSMENT_NUMERIC_SHORTLIST_OUTPUT_MISMATCH",
                ),
                (
                    Path(citation_not_mature_output_path),
                    expected_paths["immature"],
                    "ASSESSMENT_CITATION_NOT_MATURE_OUTPUT_MISMATCH",
                ),
            )
            for actual_path, expected_path, issue in parquet_comparisons:
                try:
                    actual = pq.read_table(actual_path).combine_chunks()
                    expected = pq.read_table(expected_path).combine_chunks()
                except (OSError, pa.ArrowException):
                    return [issue]
                if not actual.equals(expected):
                    return [issue]
            csv_comparisons = (
                (
                    Path(primary_ranking_csv_output_path),
                    expected_paths["ranking_csv"],
                    "ASSESSMENT_PRIMARY_RANKING_CSV_MISMATCH",
                ),
                (
                    Path(numeric_pass_csv_output_path),
                    expected_paths["numeric_csv"],
                    "ASSESSMENT_NUMERIC_SHORTLIST_CSV_MISMATCH",
                ),
                (
                    Path(citation_not_mature_csv_output_path),
                    expected_paths["immature_csv"],
                    "ASSESSMENT_CITATION_NOT_MATURE_CSV_MISMATCH",
                ),
            )
            for actual_path, expected_path, issue in csv_comparisons:
                if actual_path.read_bytes() != expected_path.read_bytes():
                    return [issue]
            expected_summary = json.loads(
                expected_paths["summary"].read_text(encoding="utf-8")
            )
            if actual_summary != expected_summary:
                return ["ASSESSMENT_RUN_SUMMARY_OUTPUT_MISMATCH"]
    except (
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        pa.ArrowException,
    ):
        return ["ASSESSMENT_RECOMPUTE_FAILED"]
    return []
