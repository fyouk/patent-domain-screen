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

CODE_ROOT = Path(__file__).resolve().parent
VARIANT_ROOT = CODE_ROOT.parent
PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(CODE_ROOT))

import cn_ipc4_proximity.bindings as bindings  # noqa: E402
from cn_ipc4_proximity.filter import (  # noqa: E402
    OUTPUT_FILES,
    ProximityFilterSummary,
    recompute_summary_from_outputs,
    run_proximity_filter,
)


METHOD = VARIANT_ROOT / "METHOD.md"
README = VARIANT_ROOT / "README.md"
FILTERING_SPEC = VARIANT_ROOT / "filtering-spec.json"
EXPECTED_SOURCE_RESULT = "ipc4-cooccurrence-trajectory-strict-v0.2"
_FILTERING_SPEC_PAYLOAD = json.loads(FILTERING_SPEC.read_text(encoding="utf-8"))
PARENT_EXPECTATIONS = {
    **_FILTERING_SPEC_PAYLOAD["parent_binding"],
    "scientific_row_inputs": _FILTERING_SPEC_PAYLOAD[
        "scientific_row_inputs"
    ],
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Filter a bound IPC4 pair ledger by IPC hierarchy proximity"
    )
    parser.add_argument("stage", choices=("filter",))
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument(
        "--source-result-name",
        default=EXPECTED_SOURCE_RESULT,
    )
    parser.add_argument(
        "--result-name",
        default="ipc4-component-proximity-filter-v0.2",
    )
    parser.add_argument("--resume", action="store_true")
    return parser


def _safe_name(value: str, label: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
        raise ValueError(f"{label} must be one safe directory name")
    return value


def _require_external_runtime(path: Path) -> Path:
    runtime = Path(path).expanduser().resolve(strict=True)
    for ancestor in (runtime, *runtime.parents):
        marker = ancestor / ".git"
        if marker.exists() or marker.is_symlink():
            raise ValueError("runtime root must be outside every Git worktree")
    return runtime


def _regular_file_within(path: Path, root: Path, label: str) -> Path:
    path = Path(path)
    root = Path(root).resolve(strict=True)
    if path.is_symlink():
        raise ValueError(f"{label} must not be a symlink")
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError(f"{label} escapes its declared root")
    return resolved


def _logical_descriptor(path: Path) -> dict[str, object]:
    resolved = Path(path).resolve(strict=True)
    return {
        "path": resolved.relative_to(PROJECT_ROOT).as_posix(),
        "bytes": resolved.stat().st_size,
        "sha256": bindings.sha256_file(resolved),
    }


def _code_binding() -> list[dict[str, object]]:
    paths = [
        Path(__file__),
        *sorted((CODE_ROOT / "cn_ipc4_proximity").glob("*.py")),
        METHOD,
        README,
        FILTERING_SPEC,
        PROJECT_ROOT / "pyproject.toml",
        PROJECT_ROOT / "uv.lock",
    ]
    return [_logical_descriptor(path) for path in paths]


def _json_no_replace(path: Path, payload: object) -> None:
    if path.exists():
        raise FileExistsError(path)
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


def _receipt_payload(
    *,
    summary_path: Path,
    published_summary_path: Path,
    result_name: str,
    input_digest: str,
    artifacts: list[dict[str, object]],
) -> dict[str, object]:
    return {
        "schema_version": (
            "cn-ipc4-component-proximity-filter-v0.2/result-receipt-1"
        ),
        "result_name": result_name,
        "input_digest": input_digest,
        "run_summary": bindings.file_descriptor(
            summary_path, published_path=published_summary_path
        ),
        "artifacts_digest": bindings.canonical_digest(artifacts),
    }


def _validate_resume(
    *,
    runtime: Path,
    final_root: Path,
    receipt_path: Path,
    result_name: str,
    source_result_name: str,
    source_root: Path,
    strict_origin_start: date,
    strict_origin_end: date,
    input_binding: dict[str, object],
    input_digest: str,
) -> ProximityFilterSummary:
    final_root = Path(final_root)
    runtime = Path(runtime).resolve(strict=True)
    if final_root.is_symlink():
        raise ValueError("proximity result root must not be a symlink")
    final_root = final_root.resolve(strict=True)
    if not final_root.is_relative_to(runtime):
        raise ValueError("proximity result root escapes runtime")
    if not (final_root / "result-receipt.json").is_file():
        raise ValueError("authoritative internal receipt is missing or invalid")
    internal = _regular_file_within(
        final_root / "result-receipt.json",
        final_root,
        "authoritative internal receipt",
    )
    if receipt_path.is_symlink():
        raise ValueError("proximity sibling receipt must not be a symlink")
    sibling_exists = receipt_path.is_file()
    if sibling_exists:
        _regular_file_within(
            receipt_path, runtime, "proximity sibling receipt"
        )
    receipt = json.loads(internal.read_text(encoding="utf-8"))
    if sibling_exists:
        if internal.read_bytes() != receipt_path.read_bytes():
            raise ValueError("proximity internal and sibling receipt drift")
        internal_stat = internal.stat()
        sibling_stat = receipt_path.stat()
        if (
            internal_stat.st_dev != sibling_stat.st_dev
            or internal_stat.st_ino != sibling_stat.st_ino
        ):
            raise ValueError(
                "proximity internal and sibling receipt are not one hard link"
            )
    if (
        receipt.get("schema_version")
        != "cn-ipc4-component-proximity-filter-v0.2/result-receipt-1"
        or receipt.get("result_name") != result_name
        or receipt.get("input_digest") != input_digest
    ):
        raise ValueError("proximity result receipt drift")
    summary_path = _regular_file_within(
        final_root / "run-summary.json", final_root, "proximity run summary"
    )
    if receipt.get("run_summary") != bindings.file_descriptor(summary_path):
        raise ValueError("proximity run summary anchor drift")
    payload = json.loads(summary_path.read_text(encoding="utf-8"))
    if (
        payload.get("schema_version")
        != "cn-ipc4-component-proximity-filter-v0.2/run-summary-1"
        or payload.get("result_name") != result_name
        or payload.get("source_result_name") != source_result_name
        or payload.get("input_binding") != input_binding
        or payload.get("input_digest") != input_digest
    ):
        raise ValueError("proximity run summary binding drift")
    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list) or len(artifacts) != len(OUTPUT_FILES):
        raise ValueError("proximity artifact set drift")
    by_name = {
        Path(str(descriptor["path"])).name: descriptor
        for descriptor in artifacts
        if isinstance(descriptor, dict) and "path" in descriptor
    }
    if set(by_name) != set(OUTPUT_FILES):
        raise ValueError("proximity artifact set drift")
    for name in OUTPUT_FILES:
        path = _regular_file_within(
            final_root / name, final_root, f"proximity artifact {name}"
        )
        if Path(str(by_name[name]["path"])).resolve() != path:
            raise ValueError("proximity artifact path drift")
        if by_name[name] != bindings.artifact_descriptor(path):
            raise ValueError("proximity artifact metadata drift")
    if receipt.get("artifacts_digest") != bindings.canonical_digest(artifacts):
        raise ValueError("proximity artifact receipt drift")
    recomputed = recompute_summary_from_outputs(
        final_root,
        strict_origin_start=strict_origin_start,
        strict_origin_end=strict_origin_end,
        parent_pair_ledger_path=source_root / "pair-gate-ledger.parquet",
        parent_semantic_sample_path=source_root / "semantic-review-sample.parquet",
    )
    recorded = ProximityFilterSummary(
        **{
            key: payload[key]
            for key in ProximityFilterSummary.__dataclass_fields__
        }
    )
    if recomputed != recorded:
        raise ValueError("proximity run summary count drift")
    if not sibling_exists:
        os.link(internal, receipt_path, follow_symlinks=False)
    return recomputed


def _cleanup_owned_staging(staging: Path, runtime: Path) -> None:
    runtime = runtime.resolve(strict=True)
    if staging.parent.resolve() != runtime or not re.fullmatch(
        r"[.]proximity-filter-staging-[0-9a-f]{32}", staging.name
    ):
        raise ValueError("refusing to clean unowned proximity staging")
    if staging.exists():
        shutil.rmtree(staging)


def _filter_result(args: argparse.Namespace) -> ProximityFilterSummary:
    runtime = _require_external_runtime(args.runtime_root)
    source_result_name = _safe_name(args.source_result_name, "source result name")
    result_name = _safe_name(args.result_name, "result name")
    if source_result_name != EXPECTED_SOURCE_RESULT:
        raise ValueError(
            f"this variant is bound to parent {EXPECTED_SOURCE_RESULT}"
        )
    if result_name == source_result_name:
        raise ValueError("result name must differ from the parent result name")
    parent_payload = bindings.validate_parent_result(
        runtime=runtime,
        source_result_name=source_result_name,
        project_root=PROJECT_ROOT,
        expected_identity=PARENT_EXPECTATIONS,
    )
    source_root = (runtime / source_result_name).resolve(strict=True)
    source_summary = source_root / "run-summary.json"
    source_internal_receipt = source_root / "result-receipt.json"
    source_sibling_receipt = runtime / f"{source_result_name}.receipt.json"
    parent_artifacts = {
        Path(str(row["path"])).name: row
        for row in parent_payload["artifacts"]
    }
    thresholds = parent_payload["thresholds"]
    origin_start = date.fromisoformat(str(thresholds["origin_start"]))
    origin_end = date.fromisoformat(str(thresholds["origin_end"]))

    def build_input_binding(payload: dict[str, object]) -> dict[str, object]:
        return {
            "parent_summary": bindings.file_descriptor(source_summary),
            "parent_internal_receipt": bindings.file_descriptor(
                source_internal_receipt
            ),
            "parent_sibling_receipt": bindings.file_descriptor(
                source_sibling_receipt
            ),
            "parent_input_digest": payload["input_digest"],
            "parent_artifacts": payload["artifacts"],
            "pair_gate_ledger": parent_artifacts[
                "pair-gate-ledger.parquet"
            ],
            "semantic_review_sample": parent_artifacts[
                "semantic-review-sample.parquet"
            ],
            "strict_origin_start": origin_start.isoformat(),
            "strict_origin_end": origin_end.isoformat(),
            "method": _logical_descriptor(METHOD),
            "readme": _logical_descriptor(README),
            "filtering_spec": _logical_descriptor(FILTERING_SPEC),
            "code": _code_binding(),
            "source_result_name": source_result_name,
            "result_name": result_name,
            "rule_identity": "EXCLUDE_EXACT_SAME_IPC_CLASS",
        }

    input_binding = build_input_binding(parent_payload)
    input_digest = bindings.canonical_digest(input_binding)
    final_root = runtime / result_name
    if final_root.is_symlink():
        raise ValueError("proximity result root must not be a symlink")
    if final_root.exists() and not final_root.resolve().is_relative_to(runtime):
        raise ValueError("proximity result root escapes runtime")
    summary_path = final_root / "run-summary.json"
    receipt_path = runtime / f"{result_name}.receipt.json"
    if summary_path.exists():
        if not args.resume:
            raise FileExistsError(summary_path)
        return _validate_resume(
            runtime=runtime,
            final_root=final_root,
            receipt_path=receipt_path,
            result_name=result_name,
            source_result_name=source_result_name,
            source_root=source_root,
            strict_origin_start=origin_start,
            strict_origin_end=origin_end,
            input_binding=input_binding,
            input_digest=input_digest,
        )
    if final_root.exists() or receipt_path.exists():
        raise FileExistsError(
            "proximity result or receipt exists without a bound summary"
        )
    stale = sorted(runtime.glob(".proximity-filter-staging-*"))
    if stale:
        raise RuntimeError(f"stale proximity staging requires inspection: {stale}")
    staging = runtime / f".proximity-filter-staging-{uuid4().hex}"
    try:
        result = run_proximity_filter(
            pair_ledger_path=source_root / "pair-gate-ledger.parquet",
            semantic_sample_path=source_root / "semantic-review-sample.parquet",
            output_root=staging,
            strict_origin_start=origin_start,
            strict_origin_end=origin_end,
        )
        post_parent = bindings.validate_parent_result(
            runtime=runtime,
            source_result_name=source_result_name,
            project_root=PROJECT_ROOT,
            expected_identity=PARENT_EXPECTATIONS,
        )
        if build_input_binding(post_parent) != input_binding:
            raise ValueError("parent or code binding changed during filtering")
        artifacts = [
            bindings.artifact_descriptor(
                staging / name,
                published_path=final_root / name,
            )
            for name in sorted(OUTPUT_FILES)
        ]
        summary = {
            "schema_version": (
                "cn-ipc4-component-proximity-filter-v0.2/run-summary-1"
            ),
            **asdict(result),
            "source_result_name": source_result_name,
            "result_name": result_name,
            "strict_origin_start": origin_start.isoformat(),
            "strict_origin_end": origin_end.isoformat(),
            "input_binding": input_binding,
            "input_digest": input_digest,
            "artifacts": artifacts,
        }
        staged_summary = staging / "run-summary.json"
        _json_no_replace(staged_summary, summary)
        internal_receipt = staging / "result-receipt.json"
        _json_no_replace(
            internal_receipt,
            _receipt_payload(
                summary_path=staged_summary,
                published_summary_path=summary_path,
                result_name=result_name,
                input_digest=input_digest,
                artifacts=artifacts,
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
            _cleanup_owned_staging(staging, runtime)
        raise


def main() -> int:
    args = _parser().parse_args()
    result = _filter_result(args)
    print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
