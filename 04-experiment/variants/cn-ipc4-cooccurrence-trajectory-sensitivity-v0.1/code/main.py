#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import date
import json
import os
from pathlib import Path
import re
import shutil
import sys
from uuid import uuid4

import duckdb


CODE_ROOT = Path(__file__).resolve().parent
VARIANT_ROOT = CODE_ROOT.parent
PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(CODE_ROOT))

from cn_ipc4.bindings import (  # noqa: E402
    artifact_descriptor as _artifact_descriptor,
    canonical_digest as _digest,
    file_descriptor as _file_descriptor,
    sha256_file,
    validate_global_contract,
)
from cn_ipc4.gates import IPC4Thresholds  # noqa: E402
from cn_ipc4.screen import (  # noqa: E402
    IPC4RunSummary,
    OUTPUT_FILES,
    run_ipc4_screen,
)


METHOD = VARIANT_ROOT / "METHOD.md"
SCREENING_SPEC = VARIANT_ROOT / "screening-spec.json"


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Screen application-level structured IPC subclass co-occurrence "
            "trajectories"
        )
    )
    parser.add_argument("stage", choices=("screen",))
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument("--global-name", default="global-bound-v2")
    parser.add_argument(
        "--result-name",
        default="ipc4-cooccurrence-trajectory-strict-v0.1",
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--origin-start", type=_parse_date, default=date(2020, 1, 1))
    parser.add_argument("--origin-end", type=_parse_date, default=date(2024, 12, 31))
    parser.add_argument(
        "--recent-member-start", type=_parse_date, default=date(2020, 1, 1)
    )
    parser.add_argument(
        "--recent-member-end", type=_parse_date, default=date(2024, 12, 31)
    )
    parser.add_argument("--min-recent-share", type=float, default=0.50)
    parser.add_argument("--min-component-prior-years", type=int, default=3)
    parser.add_argument(
        "--min-component-prior-applications", type=int, default=30
    )
    parser.add_argument("--tier-a-total", type=int, default=1_000)
    parser.add_argument("--tier-a-follow-on", type=int, default=500)
    parser.add_argument("--tier-a-recent", type=int, default=500)
    parser.add_argument("--tier-b-total", type=int, default=500)
    parser.add_argument("--tier-b-follow-on", type=int, default=250)
    parser.add_argument("--tier-b-recent", type=int, default=250)
    parser.add_argument("--watchlist-total", type=int, default=200)
    parser.add_argument("--watchlist-follow-on", type=int, default=100)
    parser.add_argument("--watchlist-recent", type=int, default=100)
    parser.add_argument("--semantic-sample-per-stratum", type=int, default=5)
    parser.add_argument(
        "--max-subclasses-per-application", type=int, default=64
    )
    parser.add_argument(
        "--max-estimated-pair-memberships", type=int, default=50_000_000
    )
    parser.add_argument(
        "--max-estimated-grant-pair-memberships",
        type=int,
        default=50_000_000,
    )
    parser.add_argument("--duckdb-threads", type=int, default=6)
    parser.add_argument("--duckdb-memory-limit", default="8GB")
    parser.add_argument("--max-temp-directory-size", default="80GB")
    parser.add_argument("--post-hoc-reason")
    parser.add_argument(
        "--strict-result-name",
        default="ipc4-cooccurrence-trajectory-strict-v0.1",
    )
    return parser


def _thresholds_from_args(args: argparse.Namespace) -> IPC4Thresholds:
    thresholds = IPC4Thresholds(
        origin_start=args.origin_start,
        origin_end=args.origin_end,
        recent_member_start=args.recent_member_start,
        recent_member_end=args.recent_member_end,
        min_recent_share=args.min_recent_share,
        min_component_prior_years=args.min_component_prior_years,
        min_component_prior_applications=args.min_component_prior_applications,
        tier_a_total=args.tier_a_total,
        tier_a_follow_on=args.tier_a_follow_on,
        tier_a_recent=args.tier_a_recent,
        tier_b_total=args.tier_b_total,
        tier_b_follow_on=args.tier_b_follow_on,
        tier_b_recent=args.tier_b_recent,
        watchlist_total=args.watchlist_total,
        watchlist_follow_on=args.watchlist_follow_on,
        watchlist_recent=args.watchlist_recent,
    )
    if thresholds.origin_end < thresholds.origin_start:
        raise ValueError("origin end precedes origin start")
    if thresholds.recent_member_end < thresholds.recent_member_start:
        raise ValueError("recent member end precedes recent member start")
    if not 0 <= thresholds.min_recent_share <= 1:
        raise ValueError("min_recent_share must be between zero and one")
    if thresholds.min_component_prior_years < 0:
        raise ValueError("minimum component history years cannot be negative")
    if thresholds.min_component_prior_applications < 0:
        raise ValueError("minimum component prior applications cannot be negative")
    total_tiers = (
        thresholds.tier_a_total,
        thresholds.tier_b_total,
        thresholds.watchlist_total,
    )
    follow_on_tiers = (
        thresholds.tier_a_follow_on,
        thresholds.tier_b_follow_on,
        thresholds.watchlist_follow_on,
    )
    recent_tiers = (
        thresholds.tier_a_recent,
        thresholds.tier_b_recent,
        thresholds.watchlist_recent,
    )
    if any(value <= 0 for value in (*total_tiers, *follow_on_tiers, *recent_tiers)):
        raise ValueError("scale thresholds must be positive")
    if not (
        total_tiers[0] >= total_tiers[1] >= total_tiers[2]
        and follow_on_tiers[0] >= follow_on_tiers[1] >= follow_on_tiers[2]
        and recent_tiers[0] >= recent_tiers[1] >= recent_tiers[2]
    ):
        raise ValueError("scale tiers must be monotone")
    if not 1 <= args.semantic_sample_per_stratum <= 5:
        raise ValueError("semantic sample size must be between one and five")
    return thresholds


def _logical_descriptor(path: Path) -> dict[str, object]:
    resolved = Path(path).resolve(strict=True)
    return {
        "path": resolved.relative_to(PROJECT_ROOT).as_posix(),
        "bytes": resolved.stat().st_size,
        "sha256": sha256_file(resolved),
    }


def _code_binding() -> list[dict[str, object]]:
    paths = [
        Path(__file__),
        *sorted((CODE_ROOT / "cn_ipc4").glob("*.py")),
        METHOD,
        VARIANT_ROOT / "README.md",
        SCREENING_SPEC,
        PROJECT_ROOT / "pyproject.toml",
        PROJECT_ROOT / "uv.lock",
    ]
    return [_logical_descriptor(path) for path in paths]


def _threshold_payload(thresholds: IPC4Thresholds) -> dict[str, object]:
    return {
        key: value.isoformat() if isinstance(value, date) else value
        for key, value in asdict(thresholds).items()
    }


def _capacity_limits_from_args(args: argparse.Namespace) -> dict[str, int]:
    limits = {
        "max_subclasses_per_application": args.max_subclasses_per_application,
        "max_estimated_pair_memberships": args.max_estimated_pair_memberships,
        "max_estimated_grant_pair_memberships": (
            args.max_estimated_grant_pair_memberships
        ),
    }
    if any(value <= 0 for value in limits.values()):
        raise ValueError("capacity limits must be positive")
    return limits


def _execution_resources_from_args(args: argparse.Namespace) -> dict[str, object]:
    resources: dict[str, object] = {
        "duckdb_threads": args.duckdb_threads,
        "duckdb_memory_limit": args.duckdb_memory_limit,
        "max_temp_directory_size": args.max_temp_directory_size,
    }
    if args.duckdb_threads <= 0:
        raise ValueError("DuckDB threads must be positive")
    for name in ("duckdb_memory_limit", "max_temp_directory_size"):
        value = str(resources[name])
        if not re.fullmatch(r"[1-9][0-9]*(?:MB|GB)", value):
            raise ValueError(f"{name} must be a positive integer MB or GB value")
    return resources


def _json_no_replace(path: Path, payload: object) -> None:
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(
                payload,
                handle,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                default=str,
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path, follow_symlinks=False)
    finally:
        temporary.unlink(missing_ok=True)


def _result_receipt_payload(
    *,
    summary_path: Path,
    input_digest: str,
    artifact_descriptors: list[dict[str, object]],
    result_name: str,
    published_summary_path: Path | None = None,
) -> dict[str, object]:
    return {
        "schema_version": (
            "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/"
            "result-receipt-1"
        ),
        "result_name": result_name,
        "input_digest": input_digest,
        "run_summary": _file_descriptor(
            summary_path, published_path=published_summary_path
        ),
        "artifacts_digest": _digest(artifact_descriptors),
    }


def _recompute_summary(final_root: Path) -> IPC4RunSummary:
    final_root = Path(final_root).resolve(strict=True)
    connection = duckdb.connect()
    try:
        ledger = str((final_root / "pair-gate-ledger.parquet").resolve(strict=True))
        stats = str((final_root / "pair-stats.parquet").resolve(strict=True))
        members = str(
            (final_root / "application-members.parquet").resolve(strict=True)
        )
        holds = str((final_root / "application-holds.parquet").resolve(strict=True))
        parse_holds = str(
            (final_root / "ipc-parse-holds.parquet").resolve(strict=True)
        )
        sample = str(
            (final_root / "semantic-review-sample.parquet").resolve(strict=True)
        )
        capacity = str(
            (final_root / "capacity-preflight.parquet").resolve(strict=True)
        )
        row = connection.execute(
            """
            SELECT
                count(*)::BIGINT,
                count(*) FILTER (
                    WHERE pair_status = 'IPC4_TRAJECTORY_CANDIDATE_A'
                )::BIGINT,
                count(*) FILTER (
                    WHERE pair_status = 'IPC4_TRAJECTORY_CANDIDATE_B'
                )::BIGINT,
                count(*) FILTER (
                    WHERE pair_status = 'IPC4_TRAJECTORY_WATCHLIST'
                )::BIGINT,
                count(*) FILTER (
                    WHERE pair_status = 'EARLY_LARGE_TRAJECTORY_REFERENCE'
                )::BIGINT,
                count(*) FILTER (
                    WHERE pair_status =
                        'IPC4_TRAJECTORY_COMPONENT_HISTORY_HOLD'
                )::BIGINT,
                count(*) FILTER (
                    WHERE pair_status = 'IPC4_TRAJECTORY_MEMBER_RECENCY_FAIL'
                )::BIGINT,
                count(*) FILTER (
                    WHERE pair_status = 'IPC4_TRAJECTORY_RIGHT_CENSORED_HOLD'
                )::BIGINT,
                count(*) FILTER (
                    WHERE pair_status = 'IPC4_TRAJECTORY_SCALE_INSUFFICIENT'
                )::BIGINT
            FROM read_parquet(?)
            """,
            [ledger],
        ).fetchone()
        (
            pair_count,
            candidate_a,
            candidate_b,
            watchlist,
            early_reference,
            history_hold,
            recency_fail,
            right_censored,
            scale_insufficient,
        ) = (int(value) for value in row)
        stats_row = connection.execute(
            """
            SELECT
                coalesce(sum(application_count), 0)::BIGINT,
                coalesce(sum(cross_grant_union_only_application_count), 0)::BIGINT
            FROM read_parquet(?)
            """,
            [stats],
        ).fetchone()
        member_row = connection.execute(
            """
            SELECT count(*)::BIGINT, count(DISTINCT application_id)::BIGINT
            FROM read_parquet(?)
            """,
            [members],
        ).fetchone()
        hold_row = connection.execute(
            """
            SELECT
                count(*) FILTER (
                    WHERE disposition = 'APPLICATION_HOLD'
                )::BIGINT,
                count(*) FILTER (
                    WHERE disposition = 'NO_PAIR_AFTER_IPC4_DEDUP'
                )::BIGINT,
                count(*) FILTER (
                    WHERE disposition = 'IPC_COVERAGE_LIMIT'
                )::BIGINT
            FROM read_parquet(?)
            """,
            [holds],
        ).fetchone()
        held_application_count = int(hold_row[0])
        no_pair_application_count = int(hold_row[1])
        coverage_limit_application_count = int(hold_row[2])
        invalid_main_group_count = int(
            connection.execute(
                "SELECT count(*)::BIGINT FROM read_parquet(?)", [parse_holds]
            ).fetchone()[0]
        )
        semantic_review_sample_count = int(
            connection.execute(
                "SELECT count(*)::BIGINT FROM read_parquet(?)", [sample]
            ).fetchone()[0]
        )
        capacity_row = connection.execute(
            """
            SELECT
                eligible_application_count,
                application_subclass_membership_count,
                max_subclasses_per_application,
                estimated_pair_membership_count,
                estimated_grant_pair_membership_count,
                capacity_status
            FROM read_parquet(?)
            """,
            [capacity],
        ).fetchone()
        if capacity_row is None:
            raise ValueError("capacity preflight artifact is empty")
    finally:
        connection.close()
    run_status = (
        "IPC4_TARGET_POOLS_FOUND"
        if candidate_a or candidate_b
        else (
            "IPC4_WATCHLIST_ONLY_FOUND"
            if watchlist
            else "NO_IPC4_TARGET_POOL_PASSES"
        )
    )
    return IPC4RunSummary(
        run_status=run_status,
        pair_count=pair_count,
        pair_membership_count=int(stats_row[0]),
        eligible_application_count=int(capacity_row[0]),
        application_subclass_membership_count=int(capacity_row[1]),
        max_subclasses_per_application=int(capacity_row[2]),
        estimated_pair_membership_count=int(capacity_row[3]),
        estimated_grant_pair_membership_count=int(capacity_row[4]),
        capacity_status=str(capacity_row[5]),
        candidate_a_count=candidate_a,
        candidate_b_count=candidate_b,
        watchlist_count=watchlist,
        held_application_count=held_application_count,
        no_pair_application_count=no_pair_application_count,
        coverage_limit_application_count=coverage_limit_application_count,
        invalid_main_group_count=invalid_main_group_count,
        cross_grant_union_only_membership_count=int(stats_row[1]),
        selected_member_count=int(member_row[0]),
        selected_unique_application_count=int(member_row[1]),
        early_reference_count=early_reference,
        component_history_hold_count=history_hold,
        member_recency_fail_count=recency_fail,
        right_censored_hold_count=right_censored,
        scale_insufficient_count=scale_insufficient,
        semantic_review_sample_count=semantic_review_sample_count,
    )


def _validate_resume(
    *,
    final_root: Path,
    receipt_path: Path,
    expected_names: set[str],
    input_binding: dict[str, object],
    input_digest: str,
    threshold_payload: dict[str, object],
    semantic_sample_per_stratum: int,
    configuration_identity: str,
    threshold_changes: dict[str, object],
    result_name: str,
    global_name: str,
    capacity_limits: dict[str, int] | None = None,
    execution_resources: dict[str, object] | None = None,
) -> IPC4RunSummary:
    internal_receipt_path = final_root / "result-receipt.json"
    sibling_exists = receipt_path.is_file()
    internal_exists = internal_receipt_path.is_file()
    if not sibling_exists and not internal_exists:
        raise ValueError("IPC4 result receipt is missing")
    receipt_source = receipt_path if sibling_exists else internal_receipt_path
    receipt = json.loads(receipt_source.read_text(encoding="utf-8"))
    if sibling_exists and internal_exists:
        sibling_payload = receipt_path.read_bytes()
        internal_payload = internal_receipt_path.read_bytes()
        if sibling_payload != internal_payload:
            raise ValueError("IPC4 internal and sibling receipt drift")
    if (
        receipt.get("schema_version")
        != (
            "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/"
            "result-receipt-1"
        )
        or receipt.get("result_name") != result_name
        or receipt.get("input_digest") != input_digest
    ):
        raise ValueError("IPC4 result receipt drift")
    summary_path = final_root / "run-summary.json"
    if receipt.get("run_summary") != _file_descriptor(summary_path):
        raise ValueError("IPC4 run summary anchor drift")
    payload = json.loads(summary_path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != (
        "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/run-summary-1"
    ):
        raise ValueError("IPC4 run summary schema drift")
    if (
        payload.get("result_name") != result_name
        or payload.get("global_name") != global_name
        or payload.get("thresholds") != threshold_payload
        or payload.get("semantic_sample_per_stratum")
        != semantic_sample_per_stratum
        or payload.get("configuration_identity") != configuration_identity
        or payload.get("threshold_changes") != threshold_changes
        or (
            capacity_limits is not None
            and payload.get("capacity_limits") != capacity_limits
        )
        or (
            execution_resources is not None
            and payload.get("execution_resources") != execution_resources
        )
        or payload.get("input_binding") != input_binding
        or payload.get("input_digest") != input_digest
    ):
        raise ValueError("IPC4 run summary binding drift")
    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list) or len(artifacts) != len(expected_names):
        raise ValueError("IPC4 artifact set drift")
    by_name: dict[str, dict[str, object]] = {}
    for descriptor in artifacts:
        if not isinstance(descriptor, dict) or "path" not in descriptor:
            raise ValueError("IPC4 artifact descriptor drift")
        name = Path(str(descriptor["path"])).name
        if name in by_name:
            raise ValueError("IPC4 artifact descriptor duplicate")
        by_name[name] = descriptor
    if set(by_name) != expected_names:
        raise ValueError("IPC4 artifact set drift")
    for name in sorted(expected_names):
        expected = (final_root / name).resolve(strict=True)
        descriptor = by_name[name]
        if Path(str(descriptor["path"])).resolve() != expected:
            raise ValueError("IPC4 artifact path drift")
        if descriptor != _artifact_descriptor(expected):
            raise ValueError("IPC4 artifact metadata drift")
    if receipt.get("artifacts_digest") != _digest(artifacts):
        raise ValueError("IPC4 artifact receipt drift")
    recomputed = _recompute_summary(final_root)
    recorded = IPC4RunSummary(
        **{
            key: payload[key]
            for key in IPC4RunSummary.__dataclass_fields__
        }
    )
    if recorded != recomputed:
        raise ValueError("IPC4 run summary count drift")
    if not sibling_exists:
        try:
            os.link(internal_receipt_path, receipt_path, follow_symlinks=False)
        except FileExistsError:
            if receipt_path.read_bytes() != internal_receipt_path.read_bytes():
                raise ValueError("IPC4 sibling receipt recovery race drift") from None
    return recomputed


def _threshold_changes(
    thresholds: IPC4Thresholds,
) -> dict[str, dict[str, object]]:
    strict = _threshold_payload(IPC4Thresholds())
    actual = _threshold_payload(thresholds)
    return {
        key: {"strict": strict[key], "actual": value}
        for key, value in actual.items()
        if value != strict[key]
    }


def _configuration_binding(
    *,
    args: argparse.Namespace,
    runtime: Path,
    thresholds: IPC4Thresholds,
) -> tuple[str, dict[str, object], dict[str, object] | None]:
    changes: dict[str, object] = _threshold_changes(thresholds)
    if not changes:
        if args.post_hoc_reason:
            raise ValueError("post-hoc reason is invalid without threshold changes")
        return "STRICT_PRE_DATA", changes, None
    if not args.post_hoc_reason or not args.post_hoc_reason.strip():
        raise ValueError("threshold overrides require a post-hoc reason")
    if args.result_name == args.strict_result_name:
        raise ValueError("post-hoc overrides require a separate result name")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.strict_result_name):
        raise ValueError("strict result name must be one safe directory name")
    strict_root = runtime / args.strict_result_name
    strict_summary = strict_root / "run-summary.json"
    strict_receipt = runtime / f"{args.strict_result_name}.receipt.json"
    if not strict_summary.is_file() or not strict_receipt.is_file():
        raise ValueError("preserved strict result identity is missing")
    strict_payload = json.loads(strict_summary.read_text(encoding="utf-8"))
    if strict_payload.get("configuration_identity") != "STRICT_PRE_DATA":
        raise ValueError("strict parent identity is not STRICT_PRE_DATA")
    strict_thresholds = _threshold_payload(IPC4Thresholds())
    if (
        strict_payload.get("thresholds") != strict_thresholds
        or strict_payload.get("threshold_changes") != {}
        or strict_payload.get("result_name") != args.strict_result_name
        or not isinstance(strict_payload.get("input_binding"), dict)
        or not isinstance(strict_payload.get("input_digest"), str)
        or not isinstance(strict_payload.get("semantic_sample_per_stratum"), int)
        or not isinstance(strict_payload.get("global_name"), str)
    ):
        raise ValueError("strict parent contract is invalid")
    try:
        _validate_resume(
            final_root=strict_root,
            receipt_path=strict_receipt,
            expected_names=set(OUTPUT_FILES),
            input_binding=strict_payload["input_binding"],
            input_digest=strict_payload["input_digest"],
            threshold_payload=strict_thresholds,
            semantic_sample_per_stratum=strict_payload[
                "semantic_sample_per_stratum"
            ],
            configuration_identity="STRICT_PRE_DATA",
            threshold_changes={},
            result_name=args.strict_result_name,
            global_name=strict_payload["global_name"],
            capacity_limits=strict_payload.get("capacity_limits"),
            execution_resources=strict_payload.get("execution_resources"),
        )
    except (FileNotFoundError, KeyError, TypeError, ValueError) as error:
        raise ValueError(
            f"strict parent integrity validation failed: {error}"
        ) from error
    parent = {
        "result_name": args.strict_result_name,
        "run_summary": _file_descriptor(strict_summary),
        "receipt": _file_descriptor(strict_receipt),
        "input_digest": strict_payload["input_digest"],
        "global_name": strict_payload["global_name"],
        "global_input_digest": strict_payload["input_binding"].get(
            "global_input_digest"
        ),
        "canonical_grants": strict_payload["input_binding"].get(
            "canonical_grants"
        ),
        "patent_ipc": strict_payload["input_binding"].get("patent_ipc"),
    }
    return "POST_HOC_OVERRIDE", changes, parent


def _validate_strict_parent_compatibility(
    strict_parent: dict[str, object],
    *,
    global_name: str,
    global_input_digest: str,
    canonical_grants: dict[str, object],
    patent_ipc: dict[str, object],
) -> None:
    if (
        strict_parent.get("global_name") != global_name
        or strict_parent.get("global_input_digest") != global_input_digest
        or strict_parent.get("canonical_grants") != canonical_grants
        or strict_parent.get("patent_ipc") != patent_ipc
    ):
        raise ValueError("strict parent uses a different global input identity")


def _require_external_runtime(path: Path) -> Path:
    runtime = Path(path).expanduser().resolve()
    for ancestor in (runtime, *runtime.parents):
        git_marker = ancestor / ".git"
        if git_marker.exists() or git_marker.is_symlink():
            raise ValueError(
                f"runtime root must be outside every Git worktree: {runtime}"
            )
    return runtime


def _cleanup_owned_staging(*, staging: Path, runtime: Path) -> None:
    staging = Path(staging)
    runtime = Path(runtime).resolve(strict=True)
    if staging.parent.resolve() != runtime or not re.fullmatch(
        r"[.]ipc4-staging-[0-9a-f]{32}", staging.name
    ):
        raise ValueError("refusing to clean an unowned IPC4 staging path")
    if staging.exists():
        shutil.rmtree(staging)


def _screen(args: argparse.Namespace) -> IPC4RunSummary:
    runtime = _require_external_runtime(args.runtime_root)
    runtime.resolve(strict=True)
    for label, value in (
        ("result name", args.result_name),
        ("global name", args.global_name),
    ):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
            raise ValueError(f"{label} must be one safe directory name")
    thresholds = _thresholds_from_args(args)
    capacity_limits = _capacity_limits_from_args(args)
    execution_resources = _execution_resources_from_args(args)
    (
        configuration_identity,
        threshold_changes,
        strict_parent,
    ) = _configuration_binding(args=args, runtime=runtime, thresholds=thresholds)
    global_root = (runtime / args.global_name).resolve(strict=True)
    if not global_root.is_relative_to(runtime):
        raise ValueError("global runtime symlink escapes the external runtime root")
    global_summary_path = global_root / "global-build-summary.json"
    global_receipt_path = runtime / f"{args.global_name}.receipt.json"
    grants = global_root / "canonical-grants.parquet"
    patent_ipc = global_root / "patent-ipc.parquet"
    for required in (
        global_summary_path,
        global_receipt_path,
        grants,
        patent_ipc,
        METHOD,
        SCREENING_SPEC,
    ):
        required.resolve(strict=True)
    global_contract = validate_global_contract(
        runtime=runtime,
        global_root=global_root,
        global_name=args.global_name,
        project_root=PROJECT_ROOT,
    )
    global_artifacts = {
        Path(str(row["path"])).name: row
        for row in global_contract["artifacts"]
    }
    if strict_parent is not None:
        _validate_strict_parent_compatibility(
            strict_parent,
            global_name=args.global_name,
            global_input_digest=str(global_contract["input_digest"]),
            canonical_grants=global_artifacts["canonical-grants.parquet"],
            patent_ipc=global_artifacts["patent-ipc.parquet"],
        )
    threshold_payload = _threshold_payload(thresholds)

    def build_input_binding(
        contract: dict[str, object],
        artifacts_by_name: dict[str, dict[str, object]],
    ) -> dict[str, object]:
        contract_input = contract.get("input_binding")
        if not isinstance(contract_input, dict):
            raise ValueError("global input binding is missing after validation")
        return {
            "global_summary": _file_descriptor(global_summary_path),
            "global_receipt": _file_descriptor(global_receipt_path),
            "global_input_digest": contract["input_digest"],
            "upstream_code_binding": contract_input["code"],
            "canonical_grants": artifacts_by_name[
                "canonical-grants.parquet"
            ],
            "patent_ipc": artifacts_by_name["patent-ipc.parquet"],
            "method": _logical_descriptor(METHOD),
            "screening_spec": _logical_descriptor(SCREENING_SPEC),
            "code": _code_binding(),
            "thresholds": threshold_payload,
            "semantic_sample_per_stratum": args.semantic_sample_per_stratum,
            "configuration_identity": configuration_identity,
            "threshold_changes": threshold_changes,
            "capacity_limits": capacity_limits,
            "execution_resources": execution_resources,
            "post_hoc_reason": (
                args.post_hoc_reason.strip() if args.post_hoc_reason else None
            ),
            "strict_parent": strict_parent,
            "result_name": args.result_name,
            "global_name": args.global_name,
        }

    input_binding = build_input_binding(global_contract, global_artifacts)
    input_digest = _digest(input_binding)
    final_root = runtime / args.result_name
    summary_path = final_root / "run-summary.json"
    receipt_path = runtime / f"{args.result_name}.receipt.json"
    expected_names = set(OUTPUT_FILES)
    if summary_path.exists():
        if not args.resume:
            raise FileExistsError(summary_path)
        return _validate_resume(
            final_root=final_root,
            receipt_path=receipt_path,
            expected_names=expected_names,
            input_binding=input_binding,
            input_digest=input_digest,
            threshold_payload=threshold_payload,
            semantic_sample_per_stratum=args.semantic_sample_per_stratum,
            configuration_identity=configuration_identity,
            threshold_changes=threshold_changes,
            result_name=args.result_name,
            global_name=args.global_name,
            capacity_limits=capacity_limits,
            execution_resources=execution_resources,
        )
    if final_root.exists() or receipt_path.exists():
        raise FileExistsError(
            f"{args.result_name} result or receipt exists without bound summary"
        )
    stale_staging = sorted(runtime.glob(".ipc4-staging-*"))
    if stale_staging:
        raise RuntimeError(
            "stale IPC4 staging requires explicit inspection before rerun: "
            f"{stale_staging}"
        )
    staging = runtime / f".ipc4-staging-{uuid4().hex}"
    try:
        result = run_ipc4_screen(
            canonical_grants_path=grants,
            patent_ipc_path=patent_ipc,
            output_root=staging,
            thresholds=thresholds,
            semantic_sample_per_stratum=args.semantic_sample_per_stratum,
            max_subclasses_per_application=capacity_limits[
                "max_subclasses_per_application"
            ],
            max_estimated_pair_memberships=capacity_limits[
                "max_estimated_pair_memberships"
            ],
            max_estimated_grant_pair_memberships=capacity_limits[
                "max_estimated_grant_pair_memberships"
            ],
            duckdb_threads=int(execution_resources["duckdb_threads"]),
            duckdb_memory_limit=str(execution_resources["duckdb_memory_limit"]),
            max_temp_directory_size=str(
                execution_resources["max_temp_directory_size"]
            ),
        )
        post_contract = validate_global_contract(
            runtime=runtime,
            global_root=global_root,
            global_name=args.global_name,
            project_root=PROJECT_ROOT,
        )
        post_artifacts = {
            Path(str(row["path"])).name: row
            for row in post_contract["artifacts"]
        }
        if build_input_binding(post_contract, post_artifacts) != input_binding:
            raise ValueError("input binding changed during IPC4 aggregation")
        artifacts = [
            _artifact_descriptor(
                staging / name,
                published_path=final_root / name,
            )
            for name in sorted(expected_names)
        ]
        payload = {
            "schema_version": (
                "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/"
                "run-summary-1"
            ),
            **asdict(result),
            "configuration_identity": configuration_identity,
            "threshold_changes": threshold_changes,
            "capacity_limits": capacity_limits,
            "execution_resources": execution_resources,
            "post_hoc_reason": input_binding["post_hoc_reason"],
            "strict_parent": strict_parent,
            "thresholds": threshold_payload,
            "semantic_sample_per_stratum": args.semantic_sample_per_stratum,
            "result_name": args.result_name,
            "global_name": args.global_name,
            "input_digest": input_digest,
            "input_binding": input_binding,
            "artifacts": artifacts,
        }
        staged_summary = staging / "run-summary.json"
        _json_no_replace(staged_summary, payload)
        internal_receipt = staging / "result-receipt.json"
        _json_no_replace(
            internal_receipt,
            _result_receipt_payload(
                summary_path=staged_summary,
                published_summary_path=summary_path,
                input_digest=input_digest,
                artifact_descriptors=artifacts,
                result_name=args.result_name,
            ),
        )
        os.rename(staging, final_root)
        os.link(
            final_root / "result-receipt.json",
            receipt_path,
            follow_symlinks=False,
        )
        return result
    except BaseException:
        if staging.exists():
            _cleanup_owned_staging(staging=staging, runtime=runtime)
        raise


def main() -> int:
    args = _parser().parse_args()
    result = _screen(args)
    print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
