"""Content-addressed run manifests for the published pilot output set."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq


RUN_OUTPUT_FILES = (
    "candidate_pairs_pre_citation.parquet",
    "candidate_membership_pre_citation.parquet",
    "candidate_member_citation_metrics.parquet",
    "candidate_pair_citation_metrics.parquet",
    "candidate_ranking.parquet",
    "numeric_shortlist.parquet",
)

RUN_INPUT_PATHS = (
    "03-data/processed/pv-2024-12-31/v1/source_application.parquet",
    "03-data/processed/pv-2024-12-31/v1/source_patent.parquet",
    "03-data/processed/pv-2024-12-31/v1/source_ipc_at_issue.parquet",
    "03-data/processed/pv-2024-12-31/v1/patent_clock.parquet",
    "03-data/processed/pv-2024-12-31/v1/patent_ipc_main_group.parquet",
    "03-data/processed/pv-2024-12-31/v1/pair_stats_basic.parquet",
    "06-runtime/pilot-v0.1/candidate_citation_hits.parquet",
)
DEFAULT_SOURCE_MANIFEST = Path(
    "03-data/raw/patentsview-2024/source-manifest.json"
)


class RunIdentityMismatchError(RuntimeError):
    """Raised when an immutable run directory belongs to another specification."""


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _code_tree_sha256(code_dir: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(Path(code_dir).rglob("*.py")):
        digest.update(path.relative_to(code_dir).as_posix().encode("utf-8"))
        digest.update(b"\0")
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        digest.update(b"\0")
    return digest.hexdigest()


def _resolve_source_manifest(
    project_root: Path, source_manifest_path: Path | None
) -> Path:
    candidate = DEFAULT_SOURCE_MANIFEST if source_manifest_path is None else Path(
        source_manifest_path
    )
    return candidate if candidate.is_absolute() else Path(project_root) / candidate


def current_run_identity(
    project_root: Path,
    source_manifest_path: Path | None = None,
) -> dict[str, str]:
    """Return hashes for every mutable definition that controls this run."""

    project_root = Path(project_root)
    return {
        "screening_toml_sha256": _file_sha256(
            project_root / "config/screening.toml"
        ),
        "source_manifest_sha256": _file_sha256(
            _resolve_source_manifest(project_root, source_manifest_path)
        ),
        "code_sha256": _code_tree_sha256(project_root / "04-experiment/code"),
        "uv_lock_sha256": _file_sha256(project_root / "uv.lock"),
    }


def assert_run_identity_compatible(
    *,
    project_root: Path,
    output_dir: Path,
    source_manifest_path: Path | None = None,
) -> None:
    """Refuse to relabel an existing run directory under changed definitions."""

    manifest_path = Path(output_dir) / "run-manifest.json"
    if not manifest_path.is_file():
        return
    try:
        with manifest_path.open(encoding="utf-8") as source:
            manifest = json.load(source)
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise RunIdentityMismatchError(
            f"existing run manifest is unreadable: {manifest_path}"
        ) from exc
    if manifest.get("identity") != current_run_identity(
        Path(project_root), source_manifest_path
    ):
        raise RunIdentityMismatchError(
            "existing pilot-v0.1 manifest has a different config/source/code/lock "
            "identity; publish changed specifications to a new version directory"
        )


def _parquet_descriptor(path: Path) -> dict[str, int | str]:
    return {
        "bytes": path.stat().st_size,
        "sha256": _file_sha256(path),
        "rows": pq.ParquetFile(path).metadata.num_rows,
    }


def write_run_manifest(
    *,
    project_root: Path,
    output_dir: Path,
    overwrite: bool = False,
    include_inputs: bool = True,
    source_manifest_path: Path | None = None,
) -> Path:
    """Atomically publish a manifest after every required output is complete."""

    project_root = Path(project_root)
    output_dir = Path(output_dir)
    manifest_path = output_dir / "run-manifest.json"
    if manifest_path.exists() and not overwrite:
        raise FileExistsError(manifest_path)

    missing = [
        filename
        for filename in RUN_OUTPUT_FILES
        if not (output_dir / filename).is_file()
    ]
    if missing:
        raise FileNotFoundError(
            f"cannot publish run manifest; missing outputs: {', '.join(missing)}"
        )

    with _resolve_source_manifest(project_root, source_manifest_path).open(
        encoding="utf-8"
    ) as source:
        source_contract = json.load(source)

    inputs = {}
    for relative in RUN_INPUT_PATHS if include_inputs else ():
        path = project_root / relative
        if not path.is_file():
            raise FileNotFoundError(
                f"cannot publish run manifest; missing input: {relative}"
            )
        inputs[relative] = _parquet_descriptor(path)

    payload = {
        "schema_version": 1,
        "spec_version": "pilot-v0.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "identity": current_run_identity(project_root, source_manifest_path),
        "source_contracts": [
            {
                key: item[key]
                for key in ("name", "bytes", "md5", "zip_member")
            }
            for item in source_contract["files"]
        ],
        "inputs": inputs,
        "outputs": {
            filename: _parquet_descriptor(output_dir / filename)
            for filename in RUN_OUTPUT_FILES
        },
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix=f".{manifest_path.name}.",
        suffix=".tmp",
        dir=output_dir,
        delete=False,
    )
    temporary_path = Path(handle.name)
    try:
        with handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, manifest_path)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise
    return manifest_path


def validate_run_manifest(
    *,
    output_dir: Path,
    project_root: Path | None = None,
    source_manifest_path: Path | None = None,
) -> list[str]:
    """Verify current files against the manifest; return stable issue codes."""

    output_dir = Path(output_dir)
    manifest_path = output_dir / "run-manifest.json"
    if not manifest_path.is_file():
        return ["MISSING_OUTPUT:run-manifest.json"]
    try:
        with manifest_path.open(encoding="utf-8") as source:
            manifest = json.load(source)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return ["RUN_MANIFEST_UNREADABLE"]

    issues: list[str] = []
    if manifest.get("schema_version") != 1:
        issues.append("RUN_MANIFEST_SCHEMA_MISMATCH")
    if manifest.get("spec_version") != "pilot-v0.1":
        issues.append("RUN_MANIFEST_SPEC_MISMATCH")
    if project_root is not None:
        if manifest.get("identity") != current_run_identity(
            Path(project_root), source_manifest_path
        ):
            issues.append("RUN_MANIFEST_IDENTITY_MISMATCH")

    reported_outputs = manifest.get("outputs")
    if not isinstance(reported_outputs, dict):
        return issues + ["RUN_MANIFEST_OUTPUTS_INVALID"]
    for filename in RUN_OUTPUT_FILES:
        path = output_dir / filename
        reported = reported_outputs.get(filename)
        if not path.is_file() or not isinstance(reported, dict):
            issues.append(f"RUN_MANIFEST_OUTPUT_MISSING:{filename}")
            continue
        actual = _parquet_descriptor(path)
        if reported.get("bytes") != actual["bytes"]:
            issues.append(f"RUN_MANIFEST_OUTPUT_SIZE_MISMATCH:{filename}")
        if reported.get("sha256") != actual["sha256"]:
            issues.append(f"RUN_MANIFEST_OUTPUT_HASH_MISMATCH:{filename}")
        if reported.get("rows") != actual["rows"]:
            issues.append(f"RUN_MANIFEST_OUTPUT_ROWS_MISMATCH:{filename}")

    reported_inputs = manifest.get("inputs")
    if not isinstance(reported_inputs, dict):
        issues.append("RUN_MANIFEST_INPUTS_INVALID")
    elif project_root is not None:
        required_inputs = set(RUN_INPUT_PATHS)
        reported_input_paths = set(reported_inputs)
        if required_inputs - reported_input_paths:
            issues.append("RUN_MANIFEST_REQUIRED_INPUTS_MISSING")
        if reported_input_paths - required_inputs:
            issues.append("RUN_MANIFEST_UNEXPECTED_INPUTS")
        for relative, reported in reported_inputs.items():
            path = Path(project_root) / relative
            if not path.is_file():
                issues.append(f"RUN_MANIFEST_INPUT_MISSING:{relative}")
                continue
            if reported != _parquet_descriptor(path):
                issues.append(f"RUN_MANIFEST_INPUT_MISMATCH:{relative}")
    return issues
