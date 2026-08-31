#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

import duckdb
import pyarrow.parquet as pq


CODE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[4]
RECENCY_CODE_ROOT = (
    PROJECT_ROOT / "04-experiment/variants/recency-v0.2/code"
)
sys.path.insert(0, str(CODE_ROOT))
sys.path.insert(0, str(RECENCY_CODE_ROOT))

from cn_main_group.gates import MainGroupThresholds  # noqa: E402
from cn_main_group.screen import (  # noqa: E402
    MainGroupRunSummary,
    OUTPUT_FILES,
    run_main_group_screen,
)
from cn_main_group.sources import (  # noqa: E402
    WIPO_SOURCE_SPECS,
    validate_wipo_bundle,
)
from cn_main_group.vintage import build_code_vintage_evidence  # noqa: E402
from recency_domain.wipo import (  # noqa: E402
    parse_scheme_zip,
    parse_validity_zip,
    parse_warning_symbols_zip,
)


SCREENING_SPEC = PROJECT_ROOT / (
    "04-experiment/variants/cn-ipc-main-group-target-pools-v0.1/"
    "screening-spec.json"
)

GLOBAL_OUTPUT_NAMES = {
    "canonical-grants.parquet",
    "global-audit-metrics.parquet",
    "identity-conflicts.parquet",
    "patent-clock.parquet",
    "patent-ipc.parquet",
    "patent-primary-ipc.parquet",
    "primary-ipc-conflicts.parquet",
}


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Screen classification-defined CN IPC main-group target pools"
    )
    parser.add_argument("stage", choices=("audit-wipo", "screen"))
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument("--wipo-root", type=Path, required=True)
    parser.add_argument("--result-name", default="main-group-results")
    parser.add_argument("--global-name", default="global")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--snapshot-date", type=_parse_date, default=date(2025, 1, 1))
    parser.add_argument(
        "--code-recent-start", type=_parse_date, default=date(2015, 1, 1)
    )
    parser.add_argument(
        "--code-very-recent-start", type=_parse_date, default=date(2020, 1, 1)
    )
    parser.add_argument(
        "--recent-member-start", type=_parse_date, default=date(2020, 1, 1)
    )
    parser.add_argument(
        "--recent-member-end", type=_parse_date, default=date(2024, 12, 31)
    )
    parser.add_argument("--min-recent-share", type=float, default=0.50)
    parser.add_argument("--max-legacy-pre-code-share", type=float, default=0.15)
    parser.add_argument("--warning-blocking", action="store_true")
    parser.add_argument("--tier-a-total", type=int, default=1_000)
    parser.add_argument("--tier-a-recent", type=int, default=500)
    parser.add_argument("--tier-b-total", type=int, default=500)
    parser.add_argument("--tier-b-recent", type=int, default=250)
    parser.add_argument("--watchlist-total", type=int, default=200)
    parser.add_argument("--watchlist-recent", type=int, default=100)
    return parser


def _thresholds_from_args(args: argparse.Namespace) -> MainGroupThresholds:
    if args.snapshot_date != date(2025, 1, 1):
        raise ValueError(
            "this variant is bound to WIPO 2025.01 at 2025-01-01"
        )
    thresholds = MainGroupThresholds(
        code_recent_start=args.code_recent_start,
        code_very_recent_start=args.code_very_recent_start,
        recent_member_start=args.recent_member_start,
        recent_member_end=args.recent_member_end,
        min_recent_share=args.min_recent_share,
        max_legacy_pre_code_share=args.max_legacy_pre_code_share,
        warning_blocks_code_vintage=args.warning_blocking,
        tier_a_total=args.tier_a_total,
        tier_a_recent=args.tier_a_recent,
        tier_b_total=args.tier_b_total,
        tier_b_recent=args.tier_b_recent,
        watchlist_total=args.watchlist_total,
        watchlist_recent=args.watchlist_recent,
    )
    if thresholds.code_very_recent_start < thresholds.code_recent_start:
        raise ValueError("very-recent code boundary precedes recent-code boundary")
    if thresholds.recent_member_end < thresholds.recent_member_start:
        raise ValueError("recent member end precedes recent member start")
    for name in (
        "min_recent_share",
        "max_legacy_pre_code_share",
    ):
        value = getattr(thresholds, name)
        if not 0 <= value <= 1:
            raise ValueError(f"{name} must be between zero and one")
    counts = (
        thresholds.tier_a_total,
        thresholds.tier_a_recent,
        thresholds.tier_b_total,
        thresholds.tier_b_recent,
        thresholds.watchlist_total,
        thresholds.watchlist_recent,
    )
    if any(value <= 0 for value in counts):
        raise ValueError("scale thresholds must be positive")
    if not (
        thresholds.tier_a_total >= thresholds.tier_b_total
        >= thresholds.watchlist_total
    ):
        raise ValueError("total scale tiers must be monotone")
    if not (
        thresholds.tier_a_recent >= thresholds.tier_b_recent
        >= thresholds.watchlist_recent
    ):
        raise ValueError("recent scale tiers must be monotone")
    return thresholds


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_no_replace(path: Path, payload: object) -> None:
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True, default=str)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path, follow_symlinks=False)
    finally:
        temporary.unlink(missing_ok=True)


def _descriptor(path: Path, *, published_path: Path | None = None) -> dict[str, object]:
    recorded_path = Path(published_path or path).resolve()
    return {
        "path": str(recorded_path),
        "bytes": path.stat().st_size,
        "sha256": _sha256_file(path),
    }


def _artifact_descriptor(
    path: Path, *, published_path: Path | None = None
) -> dict[str, object]:
    descriptor = _descriptor(path, published_path=published_path)
    if path.suffix == ".parquet":
        parquet = pq.ParquetFile(path)
        descriptor["rows"] = parquet.metadata.num_rows
        descriptor["schema"] = str(parquet.schema_arrow)
    return descriptor


def _code_binding() -> list[dict[str, object]]:
    paths = [
        Path(__file__),
        *sorted((CODE_ROOT / "cn_main_group").glob("*.py")),
        RECENCY_CODE_ROOT / "recency_domain/__init__.py",
        RECENCY_CODE_ROOT / "recency_domain/dates.py",
        RECENCY_CODE_ROOT / "recency_domain/wipo.py",
        PROJECT_ROOT / "uv.lock",
    ]
    return [
        *[_descriptor(path.resolve(strict=True)) for path in paths],
        *_upstream_code_binding(),
    ]


def _upstream_code_binding() -> list[dict[str, object]]:
    upstream = PROJECT_ROOT / (
        "04-experiment/variants/cn-community-single-pair-v0.1/code"
    )
    paths = [
        upstream / "main.py",
        *sorted((upstream / "cn_single_pair").glob("*.py")),
        PROJECT_ROOT / "pyproject.toml",
        PROJECT_ROOT / "uv.lock",
    ]
    return [_descriptor(path.resolve(strict=True)) for path in paths]


def _digest(payload: object) -> str:
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(data.encode()).hexdigest()


def _upstream_digest(payload: object) -> str:
    data = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _validate_global_contract(
    *, runtime: Path, global_root: Path, global_name: str
) -> dict[str, object]:
    summary_path = global_root / "global-build-summary.json"
    receipt_path = runtime / f"{global_name}.receipt.json"
    if not summary_path.is_file() or not receipt_path.is_file():
        raise ValueError("code-bound global summary or receipt is missing")
    payload = json.loads(summary_path.read_text(encoding="utf-8"))
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != (
        "cn-community-single-pair-v0.1/global-summary-4"
    ):
        raise ValueError("global summary schema drift")
    if payload.get("global_name") != global_name:
        raise ValueError("global summary name drift")
    input_binding = payload.get("input_binding")
    if not isinstance(input_binding, dict):
        raise ValueError("global input binding is missing")
    if (
        input_binding.get("global_name") != global_name
        or input_binding.get("code") != _upstream_code_binding()
        or payload.get("input_digest") != _upstream_digest(input_binding)
    ):
        raise ValueError("global input binding drift")
    input_digest = str(payload["input_digest"])
    if (
        receipt.get("schema_version")
        != "cn-community-single-pair-v0.1/global-receipt-1"
        or receipt.get("global_name") != global_name
        or receipt.get("input_digest") != input_digest
        or receipt.get("global_summary")
        != _descriptor(summary_path.resolve(strict=True))
    ):
        raise ValueError("global receipt drift")
    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list) or len(artifacts) != len(GLOBAL_OUTPUT_NAMES):
        raise ValueError("global artifact set drift")
    by_name: dict[str, dict[str, object]] = {}
    for descriptor in artifacts:
        if not isinstance(descriptor, dict) or "path" not in descriptor:
            raise ValueError("global artifact descriptor drift")
        name = Path(str(descriptor["path"])).name
        if name in by_name:
            raise ValueError("global artifact descriptor duplicate")
        by_name[name] = descriptor
    if set(by_name) != GLOBAL_OUTPUT_NAMES:
        raise ValueError("global artifact set drift")
    for name in sorted(GLOBAL_OUTPUT_NAMES):
        expected = (global_root / name).resolve()
        descriptor = by_name[name]
        if Path(str(descriptor["path"])).resolve() != expected:
            raise ValueError("global artifact path drift")
        if descriptor != _artifact_descriptor(expected.resolve(strict=True)):
            raise ValueError("global artifact metadata drift")
    if receipt.get("artifacts_digest") != _upstream_digest(artifacts):
        raise ValueError("global artifact receipt drift")
    audit_rows = pq.read_table(
        global_root / "global-audit-metrics.parquet"
    ).to_pylist()
    if len(audit_rows) != 1:
        raise ValueError("global audit metrics drift")
    for key, value in audit_rows[0].items():
        if payload.get(key) != value:
            raise ValueError("global summary count drift")
    return payload


def _result_receipt_payload(
    *,
    summary_path: Path,
    input_digest: str,
    artifact_descriptors: list[dict[str, object]],
    result_name: str,
    published_summary_path: Path | None = None,
) -> dict[str, object]:
    return {
        "schema_version": "cn-ipc-main-group-target-pools-v0.1/result-receipt-1",
        "result_name": result_name,
        "input_digest": input_digest,
        "run_summary": _descriptor(
            summary_path, published_path=published_summary_path
        ),
        "artifacts_digest": _digest(artifact_descriptors),
    }


def _recompute_summary(final_root: Path) -> MainGroupRunSummary:
    connection = duckdb.connect()
    ledger = str((final_root / "main-group-gate-ledger.parquet").resolve(strict=True))
    holds = str(
        (final_root / "application-primary-ipc-holds.parquet").resolve(strict=True)
    )
    try:
        row = connection.execute(
            """
            SELECT
                count(*)::BIGINT AS code_count,
                count(*) FILTER (
                    WHERE pool_status = 'IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_A'
                )::BIGINT AS candidate_a_count,
                count(*) FILTER (
                    WHERE pool_status = 'IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_B'
                )::BIGINT AS candidate_b_count,
                count(*) FILTER (
                    WHERE pool_status = 'IPC_MAIN_GROUP_TARGET_POOL_WATCHLIST'
                )::BIGINT AS watchlist_count,
                count(*) FILTER (WHERE code_vintage_status <> 'PASS')::BIGINT
                    AS code_vintage_hold_count,
                count(*) FILTER (WHERE lineage_status <> 'PASS')::BIGINT
                    AS lineage_hold_count,
                count(*) FILTER (WHERE member_recency_status <> 'PASS')::BIGINT
                    AS member_recency_fail_count,
                count(*) FILTER (WHERE scale_tier IS NULL)::BIGINT
                    AS scale_insufficient_count
            FROM read_parquet(?)
            """,
            [ledger],
        ).fetchone()
        held = connection.execute(
            "SELECT count(*)::BIGINT FROM read_parquet(?)", [holds]
        ).fetchone()[0]
    finally:
        connection.close()
    (
        code_count,
        candidate_a,
        candidate_b,
        watchlist,
        code_holds,
        lineage_holds,
        member_fails,
        scale_fails,
    ) = (int(value) for value in row)
    run_status = (
        "TARGET_POOLS_FOUND"
        if candidate_a or candidate_b
        else (
            "WATCHLIST_ONLY_TARGET_POOLS_FOUND"
            if watchlist
            else "NO_TARGET_POOL_PASSES_D1"
        )
    )
    return MainGroupRunSummary(
        run_status=run_status,
        code_count=code_count,
        candidate_a_count=candidate_a,
        candidate_b_count=candidate_b,
        watchlist_count=watchlist,
        code_vintage_hold_count=code_holds,
        lineage_hold_count=lineage_holds,
        member_recency_fail_count=member_fails,
        scale_insufficient_count=scale_fails,
        held_application_count=int(held),
    )


def _validate_resume(
    *,
    final_root: Path,
    receipt_path: Path,
    expected_names: set[str],
    input_binding: dict[str, object],
    input_digest: str,
    threshold_payload: dict[str, object],
    result_name: str,
    global_name: str,
) -> MainGroupRunSummary:
    if not receipt_path.is_file():
        raise ValueError("main-group result receipt is missing")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if (
        receipt.get("schema_version")
        != "cn-ipc-main-group-target-pools-v0.1/result-receipt-1"
        or receipt.get("result_name") != result_name
        or receipt.get("input_digest") != input_digest
    ):
        raise ValueError("main-group result receipt drift")
    summary_path = final_root / "run-summary.json"
    current_summary = _descriptor(summary_path.resolve(strict=True))
    if receipt.get("run_summary") != current_summary:
        raise ValueError("main-group run summary anchor drift")
    payload = json.loads(summary_path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != (
        "cn-ipc-main-group-target-pools-v0.1/run-summary-2"
    ):
        raise ValueError("main-group run summary schema drift")
    if (
        payload.get("result_name") != result_name
        or payload.get("global_name") != global_name
        or payload.get("thresholds") != threshold_payload
        or payload.get("input_binding") != input_binding
        or payload.get("input_digest") != input_digest
        or payload.get("wipo_snapshot_date") != "2025-01-01"
    ):
        raise ValueError("main-group run summary binding drift")
    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list) or len(artifacts) != len(expected_names):
        raise ValueError("main-group screen artifact set drift")
    by_name: dict[str, dict[str, object]] = {}
    for descriptor in artifacts:
        if not isinstance(descriptor, dict) or "path" not in descriptor:
            raise ValueError("main-group screen artifact descriptor drift")
        name = Path(str(descriptor["path"])).name
        if name in by_name:
            raise ValueError("main-group screen artifact descriptor duplicate")
        by_name[name] = descriptor
    if set(by_name) != expected_names:
        raise ValueError("main-group screen artifact set drift")
    for name in sorted(expected_names):
        expected_path = (final_root / name).resolve()
        descriptor = by_name[name]
        if Path(str(descriptor["path"])).resolve() != expected_path:
            raise ValueError("main-group screen artifact path drift")
        if descriptor != _artifact_descriptor(expected_path.resolve(strict=True)):
            raise ValueError("main-group screen artifact metadata drift")
    if receipt.get("artifacts_digest") != _digest(artifacts):
        raise ValueError("main-group screen artifact receipt drift")
    recomputed = _recompute_summary(final_root)
    recorded = MainGroupRunSummary(
        **{
            key: payload[key]
            for key in MainGroupRunSummary.__dataclass_fields__
        }
    )
    if recorded != recomputed:
        raise ValueError("main-group run summary count drift")
    return recomputed


def _load_wipo(source_root: Path):
    issues, receipt = validate_wipo_bundle(source_root=source_root)
    if issues:
        raise ValueError(f"WIPO source bundle failed validation: {issues}")
    by_id = {spec.source_id: spec for spec in WIPO_SOURCE_SPECS}
    scheme_spec = by_id["scheme_en"]
    validity_spec = by_id["validity"]
    warning_spec = by_id["warnings_en"]
    return (
        receipt,
        parse_scheme_zip(source_root / scheme_spec.filename, scheme_spec.member),
        parse_validity_zip(
            source_root / validity_spec.filename, validity_spec.member
        ),
        parse_warning_symbols_zip(
            source_root / warning_spec.filename, warning_spec.member
        ),
    )


def _distinct_codes(primary_path: Path) -> tuple[str, ...]:
    connection = duckdb.connect()
    escaped = str(primary_path.resolve(strict=True)).replace("'", "''")
    try:
        return tuple(
            row[0]
            for row in connection.execute(
                f"""
                SELECT DISTINCT primary_ipc_main_group
                FROM read_parquet('{escaped}')
                WHERE primary_ipc_main_group IS NOT NULL
                ORDER BY primary_ipc_main_group
                """
            ).fetchall()
        )
    finally:
        connection.close()


def _screen(args: argparse.Namespace) -> MainGroupRunSummary:
    runtime = args.runtime_root.expanduser().resolve()
    wipo_root = args.wipo_root.expanduser().resolve(strict=True)
    if runtime.is_relative_to(PROJECT_ROOT.resolve()):
        raise ValueError("runtime root must be outside the Git worktree")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.result_name):
        raise ValueError("result name must be one safe directory name")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.global_name):
        raise ValueError("global name must be one safe directory name")
    thresholds = _thresholds_from_args(args)
    global_root = runtime / args.global_name
    grants = global_root / "canonical-grants.parquet"
    primary = global_root / "patent-primary-ipc.parquet"
    global_summary = global_root / "global-build-summary.json"
    for required in (grants, primary, global_summary, SCREENING_SPEC):
        required.resolve(strict=True)
    global_contract = _validate_global_contract(
        runtime=runtime,
        global_root=global_root,
        global_name=args.global_name,
    )
    receipt, scheme, validity, warnings = _load_wipo(wipo_root)
    codes = _distinct_codes(primary)
    vintage = build_code_vintage_evidence(
        codes=codes,
        snapshot_date=args.snapshot_date,
        scheme_entries=scheme,
        validity_records=validity,
        warning_symbols=warnings,
    )
    threshold_payload = {
        key: value.isoformat() if isinstance(value, date) else value
        for key, value in asdict(thresholds).items()
    }
    input_binding = {
        "global_summary": _descriptor(global_summary),
        "global_receipt": _descriptor(
            runtime / f"{args.global_name}.receipt.json"
        ),
        "global_input_digest": global_contract["input_digest"],
        "canonical_grants": _descriptor(grants),
        "patent_primary_ipc": _descriptor(primary),
        "screening_spec": _descriptor(SCREENING_SPEC),
        "code": _code_binding(),
        "wipo_sources": receipt,
        "wipo_snapshot_date": args.snapshot_date.isoformat(),
        "result_name": args.result_name,
        "global_name": args.global_name,
        "thresholds": threshold_payload,
    }
    input_digest = _digest(input_binding)
    final_root = runtime / args.result_name
    summary_path = final_root / "run-summary.json"
    receipt_path = runtime / f"{args.result_name}.receipt.json"
    expected_names = set(OUTPUT_FILES) | {"wipo-source-receipt.json"}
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
            result_name=args.result_name,
            global_name=args.global_name,
        )
    if final_root.exists() or receipt_path.exists():
        raise FileExistsError(
            f"{args.result_name} result or receipt exists without bound summary"
        )
    staging = runtime / f".main-group-staging-{uuid4().hex}"
    result = run_main_group_screen(
        canonical_grants_path=grants,
        patent_primary_ipc_path=primary,
        output_root=staging,
        code_vintage_evidence=vintage,
        thresholds=thresholds,
    )
    _json_no_replace(staging / "wipo-source-receipt.json", receipt)
    payload = {
        "schema_version": "cn-ipc-main-group-target-pools-v0.1/run-summary-2",
        **asdict(result),
        "thresholds": threshold_payload,
        "wipo_snapshot_date": args.snapshot_date.isoformat(),
        "result_name": args.result_name,
        "global_name": args.global_name,
        "input_digest": input_digest,
        "input_binding": input_binding,
        "artifacts": [
            _artifact_descriptor(
                staging / name, published_path=final_root / name
            )
            for name in sorted(expected_names)
        ],
    }
    staged_summary = staging / "run-summary.json"
    _json_no_replace(staged_summary, payload)
    receipt_staging = runtime / f".{args.result_name}.receipt-{uuid4().hex}.json"
    _json_no_replace(
        receipt_staging,
        _result_receipt_payload(
            summary_path=staged_summary,
            published_summary_path=summary_path,
            input_digest=input_digest,
            artifact_descriptors=payload["artifacts"],
            result_name=args.result_name,
        ),
    )
    os.rename(staging, final_root)
    os.rename(receipt_staging, receipt_path)
    return result


def main() -> int:
    args = _parser().parse_args()
    if args.stage == "audit-wipo":
        issues, receipt = validate_wipo_bundle(
            source_root=args.wipo_root.expanduser().resolve()
        )
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
        return 1 if issues else 0
    result = _screen(args)
    print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
