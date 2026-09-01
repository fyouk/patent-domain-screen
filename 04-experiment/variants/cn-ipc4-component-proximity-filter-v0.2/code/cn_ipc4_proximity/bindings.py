from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

import pyarrow.parquet as pq


PARENT_ARTIFACT_NAMES = {
    "annual-trajectory.parquet",
    "application-holds.parquet",
    "application-members.parquet",
    "capacity-preflight.parquet",
    "early-large-trajectory-reference.parquet",
    "ipc-parse-holds.parquet",
    "pair-gate-ledger.parquet",
    "pair-stats.parquet",
    "pair-support-audit.parquet",
    "selected-pairs-a.parquet",
    "selected-pairs-b.parquet",
    "selected-pairs-watchlist.parquet",
    "semantic-review-sample.parquet",
}


def canonical_digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_descriptor(
    path: Path, *, published_path: Path | None = None
) -> dict[str, object]:
    path = Path(path).resolve(strict=True)
    return {
        "path": str(Path(published_path or path).resolve()),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def artifact_descriptor(
    path: Path, *, published_path: Path | None = None
) -> dict[str, object]:
    descriptor = file_descriptor(path, published_path=published_path)
    parquet = pq.ParquetFile(path)
    descriptor["rows"] = parquet.metadata.num_rows
    descriptor["schema"] = str(parquet.schema_arrow)
    return descriptor


def current_parent_code_binding(project_root: Path) -> list[dict[str, object]]:
    project_root = Path(project_root).resolve(strict=True)
    variant = project_root / (
        "04-experiment/variants/"
        "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1"
    )
    paths = [
        variant / "code/main.py",
        *sorted((variant / "code/cn_ipc4").glob("*.py")),
        variant / "METHOD.md",
        variant / "README.md",
        variant / "screening-spec.json",
        project_root / "pyproject.toml",
        project_root / "uv.lock",
    ]
    return [
        {
            "path": path.resolve(strict=True).relative_to(project_root).as_posix(),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
        for path in paths
    ]


def _logical_path(path_text: object) -> str:
    if not isinstance(path_text, str) or not path_text:
        raise ValueError("parent code binding path is invalid")
    path = Path(path_text)
    parts = path.parts
    try:
        marker = parts.index("04-experiment")
    except ValueError:
        if path.name in {"pyproject.toml", "uv.lock"}:
            return path.name
        raise ValueError("parent code binding path is not recognisable") from None
    return Path(*parts[marker:]).as_posix()


def _logical_code_map(payload: object) -> dict[str, dict[str, object]]:
    if not isinstance(payload, list) or not payload:
        raise ValueError("parent code binding is missing")
    rows: dict[str, dict[str, object]] = {}
    for descriptor in payload:
        if not isinstance(descriptor, dict):
            raise ValueError("parent code binding descriptor is invalid")
        logical_path = _logical_path(descriptor.get("path"))
        if logical_path in rows:
            raise ValueError("parent code binding contains duplicate paths")
        rows[logical_path] = {
            "path": logical_path,
            "bytes": descriptor.get("bytes"),
            "sha256": descriptor.get("sha256"),
        }
    return rows


def _safe_name(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
        raise ValueError("source result name must be one safe directory name")
    return value


def _regular_file_within(path: Path, root: Path, label: str) -> Path:
    path = Path(path)
    root = Path(root).resolve(strict=True)
    if path.is_symlink():
        raise ValueError(f"{label} must not be a symlink")
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError(f"{label} escapes its declared root")
    return resolved


def validate_parent_result(
    *,
    runtime: Path,
    source_result_name: str,
    project_root: Path,
    expected_identity: dict[str, object],
) -> dict[str, object]:
    source_result_name = _safe_name(source_result_name)
    runtime = Path(runtime).resolve(strict=True)
    root = (runtime / source_result_name).resolve(strict=True)
    if not root.is_relative_to(runtime):
        raise ValueError("parent result symlink escapes runtime root")
    summary_path = root / "run-summary.json"
    internal_receipt_path = root / "result-receipt.json"
    sibling_receipt_path = runtime / f"{source_result_name}.receipt.json"
    summary_path = _regular_file_within(
        summary_path, root, "parent run summary"
    )
    internal_receipt_path = _regular_file_within(
        internal_receipt_path, root, "parent internal receipt"
    )
    sibling_receipt_path = _regular_file_within(
        sibling_receipt_path, runtime, "parent sibling receipt"
    )
    if internal_receipt_path.read_bytes() != sibling_receipt_path.read_bytes():
        raise ValueError("parent internal and sibling receipt drift")
    internal_stat = internal_receipt_path.stat()
    sibling_stat = sibling_receipt_path.stat()
    if (
        internal_stat.st_dev != sibling_stat.st_dev
        or internal_stat.st_ino != sibling_stat.st_ino
    ):
        raise ValueError("parent internal and sibling receipt are not one hard link")
    payload = json.loads(summary_path.read_text(encoding="utf-8"))
    receipt = json.loads(internal_receipt_path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != (
        "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/run-summary-1"
    ):
        raise ValueError("parent run summary schema drift")
    if (
        payload.get("result_name") != source_result_name
        or payload.get("configuration_identity") != "STRICT_PRE_DATA"
        or payload.get("run_status") != "NO_IPC4_TARGET_POOL_PASSES"
        or payload.get("input_digest")
        != canonical_digest(payload.get("input_binding"))
    ):
        raise ValueError("parent run summary identity drift")
    if (
        receipt.get("schema_version")
        != (
            "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/"
            "result-receipt-1"
        )
        or receipt.get("result_name") != source_result_name
        or receipt.get("input_digest") != payload.get("input_digest")
        or receipt.get("run_summary") != file_descriptor(summary_path)
    ):
        raise ValueError("parent result receipt drift")
    if expected_identity.get("source_result_name") != source_result_name:
        raise ValueError("pinned parent result name drift")
    expected_summary = expected_identity.get("run_summary")
    expected_internal = expected_identity.get("internal_receipt")
    expected_sibling = expected_identity.get("sibling_receipt")
    if not all(
        isinstance(value, dict)
        for value in (expected_summary, expected_internal, expected_sibling)
    ):
        raise ValueError("pinned parent identity is incomplete")
    summary_descriptor = file_descriptor(summary_path)
    internal_descriptor = file_descriptor(internal_receipt_path)
    sibling_descriptor = file_descriptor(sibling_receipt_path)
    if (
        summary_descriptor["bytes"] != expected_summary.get("expected_bytes")
        or summary_descriptor["sha256"]
        != expected_summary.get("expected_sha256")
        or payload.get("schema_version")
        != expected_summary.get("expected_schema_version")
        or payload.get("result_name")
        != expected_summary.get("expected_result_name")
        or payload.get("configuration_identity")
        != expected_summary.get("expected_configuration_identity")
        or payload.get("run_status")
        != expected_summary.get("expected_run_status")
        or payload.get("input_digest")
        != expected_summary.get("expected_input_digest")
        or receipt.get("artifacts_digest")
        != expected_summary.get("expected_artifacts_digest")
        or internal_descriptor["bytes"]
        != expected_internal.get("expected_bytes")
        or internal_descriptor["sha256"]
        != expected_internal.get("expected_sha256")
        or sibling_descriptor["bytes"]
        != expected_sibling.get("expected_bytes")
        or sibling_descriptor["sha256"]
        != expected_sibling.get("expected_sha256")
    ):
        raise ValueError("pinned parent identity drift")
    input_binding = payload.get("input_binding")
    if not isinstance(input_binding, dict):
        raise ValueError("parent input binding is missing")
    recorded_code = _logical_code_map(input_binding.get("code"))
    current_code = _logical_code_map(
        current_parent_code_binding(Path(project_root))
    )
    if recorded_code != current_code:
        raise ValueError("parent code binding drift")

    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list) or len(artifacts) != len(
        PARENT_ARTIFACT_NAMES
    ):
        raise ValueError("parent artifact set drift")
    by_name: dict[str, dict[str, object]] = {}
    for descriptor in artifacts:
        if not isinstance(descriptor, dict) or "path" not in descriptor:
            raise ValueError("parent artifact descriptor drift")
        name = Path(str(descriptor["path"])).name
        if name in by_name:
            raise ValueError("parent artifact descriptor duplicate")
        by_name[name] = descriptor
    if set(by_name) != PARENT_ARTIFACT_NAMES:
        raise ValueError("parent artifact set drift")
    if (
        expected_identity.get("required_parent_artifact_count")
        != len(PARENT_ARTIFACT_NAMES)
        or set(expected_identity.get("required_parent_artifact_names", []))
        != PARENT_ARTIFACT_NAMES
    ):
        raise ValueError("pinned parent artifact set drift")
    for name in sorted(PARENT_ARTIFACT_NAMES):
        path = _regular_file_within(
            root / name, root, f"parent artifact {name}"
        )
        if Path(str(by_name[name]["path"])).resolve() != path:
            raise ValueError("parent artifact path drift")
        if by_name[name] != artifact_descriptor(path):
            raise ValueError("parent artifact metadata drift")
    if receipt.get("artifacts_digest") != canonical_digest(artifacts):
        raise ValueError("parent artifact receipt drift")
    scientific_inputs = expected_identity.get("scientific_row_inputs")
    if not isinstance(scientific_inputs, dict):
        raise ValueError("pinned parent scientific inputs are missing")
    for source_id, name in (
        ("pair_gate_ledger", "pair-gate-ledger.parquet"),
        ("semantic_review_sample", "semantic-review-sample.parquet"),
    ):
        expected_source = scientific_inputs.get(source_id)
        if not isinstance(expected_source, dict):
            raise ValueError(f"pinned parent source is missing: {source_id}")
        if (
            by_name[name].get("rows") != expected_source.get("expected_rows")
            or by_name[name].get("sha256")
            != expected_source.get("expected_sha256")
        ):
            raise ValueError(f"pinned parent source identity drift: {source_id}")

    row_expectations = {
        "pair-gate-ledger.parquet": payload.get("pair_count"),
        "semantic-review-sample.parquet": payload.get(
            "semantic_review_sample_count"
        ),
        "early-large-trajectory-reference.parquet": payload.get(
            "early_reference_count"
        ),
        "selected-pairs-a.parquet": payload.get("candidate_a_count"),
        "selected-pairs-b.parquet": payload.get("candidate_b_count"),
        "selected-pairs-watchlist.parquet": payload.get("watchlist_count"),
    }
    for name, expected in row_expectations.items():
        if not isinstance(expected, int):
            raise ValueError(f"parent summary count is missing: {name}")
        if pq.ParquetFile(root / name).metadata.num_rows != expected:
            raise ValueError(f"parent summary row count drift: {name}")
    thresholds = payload.get("thresholds")
    if (
        not isinstance(thresholds, dict)
        or not isinstance(thresholds.get("origin_start"), str)
        or not isinstance(thresholds.get("origin_end"), str)
    ):
        raise ValueError("parent strict origin thresholds are missing")
    return payload
