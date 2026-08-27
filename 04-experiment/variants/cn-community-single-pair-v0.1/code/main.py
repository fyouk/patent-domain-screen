#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import date
import json
import os
from pathlib import Path
import sys
from uuid import uuid4


CODE_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(CODE_ROOT))

from cn_single_pair.gates import RunSummary, ScreeningThresholds  # noqa: E402
from cn_single_pair.bindings import (  # noqa: E402
    canonical_digest,
    require_input_digest,
)
from cn_single_pair.global_tables import (  # noqa: E402
    GlobalBuildResult,
    build_global_tables,
)
from cn_single_pair.rar_source import (  # noqa: E402
    archive_tool_version,
    list_archive_members,
    normalize_archive_years,
    require_unpoisoned_runtime,
    sha256_file,
    validate_archive_snapshot,
)
from cn_single_pair.screen import OUTPUT_FILES, run_single_pair_screen  # noqa: E402


PROJECT_ROOT = Path(__file__).resolve().parents[4]
SCREENING_SPEC = PROJECT_ROOT / (
    "04-experiment/variants/cn-community-single-pair-v0.1/screening-spec.json"
)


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


def _validated_paths(args: argparse.Namespace) -> tuple[Path, Path, Path]:
    archive = args.source_archive.expanduser().resolve(strict=True)
    tool = args.archive_tool.expanduser().resolve(strict=True)
    runtime = args.runtime_root.expanduser().resolve()
    if runtime.is_relative_to(PROJECT_ROOT.resolve()):
        raise ValueError("runtime root must be outside the Git worktree")
    if runtime.is_relative_to(archive.parent):
        raise ValueError("runtime root must be outside the source archive directory")
    return archive, runtime, tool


def _source_manifest(archive: Path, runtime: Path, tool: Path, resume: bool) -> dict[str, object]:
    target = runtime / "source-manifest.json"
    stat = archive.stat()
    if target.exists():
        if not resume:
            raise FileExistsError(target)
        payload = json.loads(target.read_text(encoding="utf-8"))
        validate_archive_snapshot(archive, tool, payload)
        return payload
    members = list_archive_members(archive, tool)
    tool_version = archive_tool_version(tool)
    payload = {
        "schema_version": "cn-community-single-pair-v0.1/source-1",
        "archive_path": str(archive),
        "archive_bytes": stat.st_size,
        "archive_mtime_ns": stat.st_mtime_ns,
        "archive_sha256": sha256_file(archive),
        "archive_tool": str(tool),
        "archive_tool_version": tool_version,
        "year_members": {str(year): member for year, member in members.items()},
    }
    runtime.mkdir(parents=True, exist_ok=True)
    _json_no_replace(target, payload)
    return payload


def _normalize(archive: Path, runtime: Path, tool: Path, workers: int, resume: bool):
    results = normalize_archive_years(
        archive=archive,
        archive_tool=tool,
        runtime_root=runtime,
        workers=workers,
        resume=resume,
    )
    summary = {
        "schema_version": "cn-community-single-pair-v0.1/normalization-summary-1",
        "status": "PASS",
        "year_count": len(results),
        "source_rows": sum(row.source_row_count for row in results),
        "embedded_headers": sum(row.embedded_header_count for row in results),
        "output_rows": sum(row.output_row_count for row in results),
        "output_bytes": sum(row.output_bytes for row in results),
        "source_manifest_sha256": sha256_file(runtime / "source-manifest.json"),
        "year_receipts_digest": canonical_digest(
            [asdict(row) for row in results]
        ),
    }
    path = runtime / "normalization-summary.json"
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != summary:
            raise ValueError("normalization summary drift")
    else:
        _json_no_replace(path, summary)
    return summary


def _file_descriptor(
    path: Path, *, published_path: Path | None = None
) -> dict[str, object]:
    return {
        "path": str(published_path or path),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _global(runtime: Path, resume: bool):
    final_root = runtime / "global"
    summary_path = final_root / "global-build-summary.json"
    paths = tuple(
        runtime / "normalized" / f"year={year}" / "observations.parquet"
        for year in range(1985, 2026)
    )
    input_binding = {
        "source_manifest": _file_descriptor(runtime / "source-manifest.json"),
        "normalization_summary": _file_descriptor(
            runtime / "normalization-summary.json"
        ),
        "screening_spec": _file_descriptor(SCREENING_SPEC),
        "normalized_inputs": [_file_descriptor(path) for path in paths],
    }
    input_digest = canonical_digest(input_binding)
    expected_names = {
        "canonical-grants.parquet",
        "identity-conflicts.parquet",
        "patent-clock.parquet",
        "patent-ipc.parquet",
    }
    if summary_path.exists():
        if not resume:
            raise FileExistsError(summary_path)
        payload = json.loads(summary_path.read_text(encoding="utf-8"))
        if payload.get("schema_version") != "cn-community-single-pair-v0.1/global-summary-1":
            raise ValueError("global resume summary schema drift")
        require_input_digest(payload, input_digest)
        artifacts = payload.get("artifacts")
        if not isinstance(artifacts, list) or {
            Path(row["path"]).name for row in artifacts
        } != expected_names:
            raise ValueError("global resume artifact set drift")
        for descriptor in artifacts:
            path = Path(descriptor["path"])
            if not path.is_file() or sha256_file(path) != descriptor["sha256"]:
                raise ValueError("global resume artifact drift")
        return GlobalBuildResult(
            **{
                key: value
                for key, value in payload.items()
                if key
                not in {"schema_version", "input_digest", "input_binding", "artifacts"}
            }
        )
    if final_root.exists():
        raise FileExistsError("global directory exists without a bound summary")
    staging = runtime / f".global-staging-{uuid4().hex}"
    result = build_global_tables(observation_paths=paths, output_root=staging)
    payload = {
        "schema_version": "cn-community-single-pair-v0.1/global-summary-1",
        **asdict(result),
        "input_digest": input_digest,
        "input_binding": input_binding,
        "artifacts": [
            _file_descriptor(
                staging / name, published_path=final_root / name
            )
            for name in sorted(expected_names)
        ],
    }
    _json_no_replace(staging / "global-build-summary.json", payload)
    os.rename(staging, final_root)
    return result


def _screen(runtime: Path, resume: bool):
    thresholds = ScreeningThresholds(
        origin_start=date(2020, 1, 1),
        min_component_prior_years=3,
        min_component_prior_grants=30,
        min_pair_grants=1000,
        watchlist_pair_grants=500,
        origin_end=date(2025, 11, 18),
    )
    threshold_payload = {
        key: value.isoformat() if isinstance(value, date) else value
        for key, value in asdict(thresholds).items()
    }
    summary_path = runtime / "results" / "run-summary.json"
    input_binding = {
        "global_summary": _file_descriptor(
            runtime / "global" / "global-build-summary.json"
        ),
        "patent_clock": _file_descriptor(
            runtime / "global" / "patent-clock.parquet"
        ),
        "patent_ipc": _file_descriptor(runtime / "global" / "patent-ipc.parquet"),
        "screening_spec": _file_descriptor(SCREENING_SPEC),
        "thresholds": threshold_payload,
    }
    input_digest = canonical_digest(input_binding)
    expected_names = set(OUTPUT_FILES)
    if summary_path.exists():
        if not resume:
            raise FileExistsError(summary_path)
        payload = json.loads(summary_path.read_text(encoding="utf-8"))
        if payload.get("schema_version") != "cn-community-single-pair-v0.1/screen-summary-1":
            raise ValueError("screen resume summary schema drift")
        require_input_digest(payload, input_digest)
        if payload.get("thresholds") != threshold_payload:
            raise ValueError("screen resume threshold drift")
        artifacts = payload.get("artifacts")
        if not isinstance(artifacts, list) or {
            Path(row["path"]).name for row in artifacts
        } != expected_names:
            raise ValueError("screen resume artifact set drift")
        for descriptor in artifacts:
            path = Path(descriptor["path"])
            if not path.is_file() or sha256_file(path) != descriptor["sha256"]:
                raise ValueError("screen resume artifact drift")
        return RunSummary(
            **{
                key: payload[key]
                for key in (
                    "run_status",
                    "young_candidate_count",
                    "recent_history_hold_count",
                    "early_mature_count",
                    "watchlist_count",
                )
            }
        )
    final_root = runtime / "results"
    if final_root.exists():
        raise FileExistsError("results directory exists without a bound summary")
    staging = runtime / f".screen-staging-{uuid4().hex}"
    result = run_single_pair_screen(
        patent_clock_path=runtime / "global" / "patent-clock.parquet",
        patent_ipc_path=runtime / "global" / "patent-ipc.parquet",
        output_root=staging,
        thresholds=thresholds,
    )
    payload = {
        "schema_version": "cn-community-single-pair-v0.1/screen-summary-1",
        **asdict(result),
        "thresholds": threshold_payload,
        "input_digest": input_digest,
        "input_binding": input_binding,
        "artifacts": [
            _file_descriptor(
                staging / name, published_path=final_root / name
            )
            for name in sorted(expected_names)
        ],
    }
    _json_no_replace(staging / "run-summary.json", payload)
    os.rename(staging, final_root)
    return result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the community CN single-pair screen")
    parser.add_argument("stage", choices=("inventory", "normalize", "global", "screen", "all"))
    parser.add_argument("--source-archive", type=Path, required=True)
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument("--archive-tool", type=Path, default=Path("/usr/bin/bsdtar"))
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--resume", action="store_true")
    return parser


def main() -> int:
    args = _parser().parse_args()
    archive, runtime, tool = _validated_paths(args)
    require_unpoisoned_runtime(runtime)
    payload: object
    payload = _source_manifest(archive, runtime, tool, args.resume)
    if args.stage == "inventory":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    if args.stage in {"normalize", "all"}:
        payload = _normalize(archive, runtime, tool, args.workers, args.resume)
        if args.stage == "normalize":
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
    if args.stage in {"global", "all"}:
        payload = asdict(_global(runtime, args.resume))
        if args.stage == "global":
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
    payload = asdict(_screen(runtime, args.resume))
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
