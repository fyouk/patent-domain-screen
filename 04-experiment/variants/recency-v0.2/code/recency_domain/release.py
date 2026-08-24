"""Fail-closed publication and manifests for the sealed recency-v0.2 release."""

from __future__ import annotations

import csv
import ctypes
import errno
import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from recency_domain.provenance import (
    sealed_baseline_hashes_from_config,
    validate_sealed_baseline,
    validate_sealed_baseline_receipt,
)
from recency_domain.wipo_sources import (
    ACCESSED_ON,
    TARGET_EDITION,
    WIPO_SOURCE_SPECS,
)

SPEC_VERSION = "recency-v0.2"
NO_TARGET = "NO_RECENT_TARGET_FOUND_UNDER_RECENCY_V0.2"
REPORT_PATH = "05-writing/目标专利域识别报告-recency-v0.2.md"

RUN_ARTIFACT_FILES = (
    "structural_candidates.parquet",
    "structural_membership.parquet",
    "candidate_ipc_at_issue_detail.parquet",
    "version_component_audit.parquet",
    "version_pair_audit.parquet",
    "origin_role_audit.parquet",
    "citation_hits.parquet",
    "member_citation_windows.parquet",
    "pair_citation_windows.parquet",
    "primary_ranking.parquet",
    "candidate_assessment.parquet",
    "numeric_pass_shortlist.parquet",
    "citation_not_mature_candidates.parquet",
    "run-summary.json",
    "primary_ranking.csv",
    "numeric_pass_shortlist.csv",
    "citation_not_mature_candidates.csv",
)
RUN_STAGE_FILES = RUN_ARTIFACT_FILES + ("run-manifest.json",)
SELECTION_INPUT_FILES = RUN_STAGE_FILES + ("selection-summary.json",)
FINAL_OUTPUT_FILES = SELECTION_INPUT_FILES + ("selection-manifest.json",)

CORE_RECEIPT_STAGES = (
    "freeze-check",
    "raw-source-contracts",
    "validate-structure",
    "validate-ipc-detail",
    "validate-version-audit",
    "validate-grant-clock",
    "validate-citation",
    "validate-assessment",
)
RUN_MANIFEST_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "spec_version",
        "generated_at",
        "terminal",
        "definitions",
        "processed_inputs",
        "runtime_inputs",
        "raw_sources",
        "sealed_v01_input_anchor",
        "wipo_sources",
        "wipo_receipt",
        "core_receipts",
        "core_receipt_hashes",
        "outputs",
    }
)
SELECTION_MANIFEST_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "spec_version",
        "generated_at",
        "selection",
        "run_manifest",
        "selection_summary",
        "report",
    }
)

DEFINITION_PATHS = (
    "config/screening-recency-v0.2.toml",
    "config/screening-recency-v0.2.lock.json",
    "04-experiment/variants/recency-v0.2/METHOD.md",
    "04-experiment/variants/recency-v0.2/baseline-v0.1.json",
    "03-data/raw/patentsview-2024/source-manifest.json",
    "04-experiment/variants/recency-v0.2/source-contract.json",
    "04-experiment/variants/recency-v0.2/patent-source-contract.json",
    "04-experiment/variants/recency-v0.2/citation-source-contract.json",
    "04-experiment/sql/export-selected-target-recency-v0.2.sql",
    "uv.lock",
)
PROCESSED_INPUT_PATHS = (
    "03-data/processed/pv-2024-12-31/v1/source_application.parquet",
    "03-data/processed/pv-2024-12-31/v1/source_patent.parquet",
    "03-data/processed/pv-2024-12-31/v1/source_ipc_at_issue.parquet",
    "03-data/processed/pv-2024-12-31/v1/patent_clock.parquet",
    "03-data/processed/pv-2024-12-31/v1/patent_ipc_main_group.parquet",
    "03-data/processed/pv-2024-12-31/v1/pair_stats_basic.parquet",
)
RUNTIME_INPUT_PATHS = (
    "06-runtime/recency-v0.2/all_grant_clock.parquet",
    "06-runtime/recency-v0.2/structure-receipt.json",
    "06-runtime/recency-v0.2/ipc-detail-receipt.json",
)
RAW_CONTRACT_PATHS = (
    "04-experiment/variants/recency-v0.2/source-contract.json",
    "04-experiment/variants/recency-v0.2/patent-source-contract.json",
    "04-experiment/variants/recency-v0.2/citation-source-contract.json",
)
RAW_CONTRACT_FILENAMES = {
    "04-experiment/variants/recency-v0.2/source-contract.json": "g_ipc_at_issue.tsv.zip",
    "04-experiment/variants/recency-v0.2/patent-source-contract.json": "g_patent.tsv.zip",
    "04-experiment/variants/recency-v0.2/citation-source-contract.json": "g_us_patent_citation.tsv.zip",
}
CSV_PARQUET_PAIRS = (
    ("primary_ranking.csv", "primary_ranking.parquet"),
    ("numeric_pass_shortlist.csv", "numeric_pass_shortlist.parquet"),
    (
        "citation_not_mature_candidates.csv",
        "citation_not_mature_candidates.parquet",
    ),
)


class ReleaseValidationError(RuntimeError):
    """Raised when a release cannot be proven from its frozen evidence."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _descriptor(path: Path) -> dict[str, int | str]:
    path = Path(path)
    if path.is_symlink():
        raise ValueError(f"descriptor path must not be a symlink: {path}")
    result: dict[str, int | str] = {
        "bytes": path.stat().st_size,
        "sha256": _sha256(path),
    }
    if path.suffix == ".parquet":
        result["rows"] = pq.ParquetFile(path).metadata.num_rows
    return result


def _read_json(path: Path) -> object:
    with Path(path).open(encoding="utf-8") as source:
        return json.load(source)


def _canonical_json_sha256(payload: object) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _atomic_json(path: Path, payload: object) -> None:
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        _rename_noreplace(temporary, path)
    except BaseException:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        raise


def _exact_file_issues(
    directory: Path, expected: tuple[str, ...], *, prefix: str
) -> list[str]:
    directory = Path(directory)
    directory_symlink = directory.is_symlink()
    if not directory.is_dir():
        return [f"{prefix}_DIRECTORY_MISSING"]
    issues = [f"{prefix}_DIRECTORY_SYMLINK"] if directory_symlink else []
    observed = {path.name for path in directory.iterdir()}
    expected_set = set(expected)
    issues.extend(
        f"{prefix}_FILE_MISSING:{name}"
        for name in sorted(expected_set)
        if not (directory / name).is_file()
    )
    issues.extend(
        f"{prefix}_SYMLINK:{name}"
        for name in sorted(expected_set)
        if (directory / name).is_symlink()
    )
    issues.extend(
        f"{prefix}_UNEXPECTED_FILE:{name}" for name in sorted(observed - expected_set)
    )
    return issues


def create_release_staging(output_dir: Path) -> Path:
    """Create an empty sibling staging directory; never reuse a destination."""

    output_dir = Path(output_dir).absolute()
    if os.path.lexists(output_dir):
        if output_dir.is_symlink():
            raise ReleaseValidationError("OUTPUT_DESTINATION_SYMLINK")
        raise FileExistsError(output_dir)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    if output_dir.parent.is_symlink():
        raise ReleaseValidationError("OUTPUT_PARENT_SYMLINK")
    return Path(
        tempfile.mkdtemp(
            prefix=f".{output_dir.name}.staging-",
            dir=output_dir.parent,
        )
    )


def stage_run_artifacts(staging_dir: Path, source_files: Mapping[str, Path]) -> None:
    """Copy the exact 17 run artifacts into an empty release staging directory."""

    staging_dir = Path(staging_dir).resolve()
    if not staging_dir.is_dir():
        raise FileNotFoundError(staging_dir)
    observed = set(source_files)
    expected = set(RUN_ARTIFACT_FILES)
    if observed != expected:
        missing = ",".join(sorted(expected - observed))
        extra = ",".join(sorted(observed - expected))
        raise ReleaseValidationError(
            f"RUN_SOURCE_ALLOWLIST_MISMATCH:missing={missing}:extra={extra}"
        )
    if any(staging_dir.iterdir()):
        raise FileExistsError(f"staging directory is not empty: {staging_dir}")
    for name in RUN_ARTIFACT_FILES:
        source = Path(source_files[name])
        if not source.is_file():
            raise FileNotFoundError(source)
        destination = staging_dir / name
        if destination.exists():
            raise FileExistsError(destination)
        shutil.copyfile(source, destination)


def stage_selection_summary(staging_dir: Path, source_path: Path) -> Path:
    """Add the selection summary without mutating any existing staged file."""

    staging_dir = Path(staging_dir).resolve()
    source_path = Path(source_path)
    destination = staging_dir / "selection-summary.json"
    if destination.exists():
        raise FileExistsError(destination)
    if not source_path.is_file():
        raise FileNotFoundError(source_path)
    shutil.copyfile(source_path, destination)
    return destination


def _tree_descriptor(code_dir: Path) -> dict[str, object]:
    code_dir = Path(code_dir)
    files = {
        path.relative_to(code_dir).as_posix(): _descriptor(path)
        for path in sorted(code_dir.rglob("*.py"))
    }
    digest = hashlib.sha256()
    for relative, descriptor in files.items():
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(descriptor["sha256"]).encode("ascii"))
        digest.update(b"\0")
    return {"sha256": digest.hexdigest(), "files": files}


def _definition_binding(project_root: Path) -> tuple[dict[str, object], list[str]]:
    root = Path(project_root)
    issues: list[str] = []
    files: dict[str, object] = {}
    for relative in DEFINITION_PATHS:
        path = root / relative
        if not path.is_file():
            issues.append(f"DEFINITION_FILE_MISSING:{relative}")
            continue
        try:
            files[relative] = _descriptor(path)
        except (OSError, ValueError, pa.ArrowException):
            issues.append(f"DEFINITION_FILE_UNREADABLE:{relative}")

    config_path = root / "config/screening-recency-v0.2.toml"
    lock_path = root / "config/screening-recency-v0.2.lock.json"
    method_path = root / "04-experiment/variants/recency-v0.2/METHOD.md"
    try:
        lock = _read_json(lock_path)
        if not isinstance(lock, dict):
            raise TypeError
        if (
            lock.get("spec_version") != SPEC_VERSION
            or lock.get("state") != "FROZEN"
            or lock.get("config_sha256") != _sha256(config_path)
            or lock.get("method_sha256") != _sha256(method_path)
            or lock.get("method_path")
            != "04-experiment/variants/recency-v0.2/METHOD.md"
        ):
            issues.append("SPEC_LOCK_MISMATCH")
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        issues.append("SPEC_LOCK_INVALID")

    baseline_path = root / "04-experiment/variants/recency-v0.2/baseline-v0.1.json"
    baseline_hashes: dict[str, str] = {}
    try:
        baseline_hashes = sealed_baseline_hashes_from_config(config_path)
    except (KeyError, OSError, TypeError, ValueError):
        issues.append("SEALED_BASELINE_CONFIG_INVALID")
    else:
        _, receipt_issues = validate_sealed_baseline_receipt(
            baseline_path, baseline_hashes
        )
        issues.extend(receipt_issues)
        issues.extend(validate_sealed_baseline(root, baseline_hashes))

    code_dir = root / "04-experiment/variants/recency-v0.2/code"
    if not code_dir.is_dir():
        issues.append("VARIANT_CODE_TREE_MISSING")
        code_tree: dict[str, object] = {}
    else:
        code_tree = _tree_descriptor(code_dir)
    return (
        {
            "files": files,
            "variant_code_tree": code_tree,
            "sealed_baseline_hashes": baseline_hashes,
        },
        issues,
    )


def _path_map_binding(
    project_root: Path, paths: tuple[str, ...], *, prefix: str
) -> tuple[dict[str, object], list[str]]:
    root = Path(project_root)
    binding: dict[str, object] = {}
    issues: list[str] = []
    for relative in paths:
        path = root / relative
        if not path.is_file():
            issues.append(f"{prefix}_MISSING:{relative}")
            continue
        try:
            binding[relative] = _descriptor(path)
        except (OSError, ValueError, pa.ArrowException):
            issues.append(f"{prefix}_UNREADABLE:{relative}")
    return binding, issues


def _raw_binding(project_root: Path) -> tuple[dict[str, object], list[str]]:
    root = Path(project_root)
    issues: list[str] = []
    binding: dict[str, object] = {}
    source_manifest_path = root / "03-data/raw/patentsview-2024/source-manifest.json"
    try:
        source_manifest = _read_json(source_manifest_path)
        if not isinstance(source_manifest, dict):
            raise TypeError
        manifest_files = {
            item["name"]: item
            for item in source_manifest.get("files", [])
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        }
    except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError):
        return {}, ["RAW_SOURCE_MANIFEST_INVALID"]

    for relative in RAW_CONTRACT_PATHS:
        contract_path = root / relative
        try:
            contract = _read_json(contract_path)
            if not isinstance(contract, dict):
                raise TypeError
            filename = contract["filename"]
            if filename != RAW_CONTRACT_FILENAMES[relative]:
                issues.append(f"RAW_CONTRACT_PATH_INVALID:{relative}")
                continue
            expected = {key: contract[key] for key in ("bytes", "md5", "zip_member")}
            if (
                contract.get("spec_version") != SPEC_VERSION
                or contract.get("source_manifest")
                != "03-data/raw/patentsview-2024/source-manifest.json"
                or manifest_files.get(filename, {}).get("bytes") != expected["bytes"]
                or manifest_files.get(filename, {}).get("md5") != expected["md5"]
                or manifest_files.get(filename, {}).get("zip_member")
                != expected["zip_member"]
            ):
                issues.append(f"RAW_CONTRACT_MISMATCH:{relative}")
            raw_path = root / "03-data/raw/patentsview-2024" / filename
            actual_md5: str | None = None
            if not raw_path.is_file():
                issues.append(f"RAW_FILE_MISSING:{filename}")
            elif raw_path.stat().st_size != expected["bytes"]:
                issues.append(f"RAW_FILE_SIZE_MISMATCH:{filename}")
            else:
                actual_md5 = _md5(raw_path)
                if actual_md5 != expected["md5"]:
                    issues.append(f"RAW_FILE_MD5_MISMATCH:{filename}")
            binding[relative] = {
                "contract": _descriptor(contract_path),
                "raw_file": {
                    "path": raw_path.relative_to(root).as_posix(),
                    **expected,
                    "actual_md5": actual_md5,
                },
            }
        except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError):
            issues.append(f"RAW_CONTRACT_INVALID:{relative}")
    return binding, issues


def _sealed_v01_input_anchor(
    project_root: Path,
    processed: Mapping[str, object],
    raw: Mapping[str, object],
) -> tuple[dict[str, object], list[str]]:
    """Require v0.2's shared inputs to match the sealed pilot run receipt."""

    root = Path(project_root)
    pilot_manifest_path = root / "04-experiment/output/pilot-v0.1/run-manifest.json"
    issues: list[str] = []
    anchor: dict[str, object] = {
        "pilot_run_manifest_sha256": None,
        "source_manifest_sha256": None,
        "processed_inputs": {},
        "raw_sources": {},
    }
    try:
        pilot = _read_json(pilot_manifest_path)
        if (
            not isinstance(pilot, dict)
            or pilot.get("schema_version") != 1
            or pilot.get("spec_version") != "pilot-v0.1"
        ):
            raise TypeError
        identity = pilot.get("identity")
        pilot_inputs = pilot.get("inputs")
        pilot_contracts = pilot.get("source_contracts")
        if (
            not isinstance(identity, dict)
            or not isinstance(pilot_inputs, dict)
            or not isinstance(pilot_contracts, list)
        ):
            raise TypeError
        expected_source_manifest_sha = identity.get("source_manifest_sha256")
        if not isinstance(expected_source_manifest_sha, str):
            raise TypeError
        contracts_by_name = {
            item.get("name"): item
            for item in pilot_contracts
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        }
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return anchor, ["SEALED_V01_RUN_MANIFEST_INVALID"]

    anchor["pilot_run_manifest_sha256"] = _sha256(pilot_manifest_path)
    anchor["source_manifest_sha256"] = expected_source_manifest_sha
    source_manifest_path = root / "03-data/raw/patentsview-2024/source-manifest.json"
    try:
        observed_source_manifest_sha = _sha256(source_manifest_path)
    except OSError:
        issues.append("SEALED_V01_SOURCE_MANIFEST_MISMATCH")
    else:
        if observed_source_manifest_sha != expected_source_manifest_sha:
            issues.append("SEALED_V01_SOURCE_MANIFEST_MISMATCH")

    anchored_processed: dict[str, object] = {}
    for relative in PROCESSED_INPUT_PATHS:
        expected = pilot_inputs.get(relative)
        anchored_processed[relative] = expected
        if not isinstance(expected, dict) or processed.get(relative) != expected:
            issues.append(f"SEALED_V01_PROCESSED_INPUT_MISMATCH:{relative}")
    anchor["processed_inputs"] = anchored_processed

    anchored_raw: dict[str, object] = {}
    for contract_relative, filename in RAW_CONTRACT_FILENAMES.items():
        expected = contracts_by_name.get(filename)
        expected_descriptor = (
            {key: expected.get(key) for key in ("bytes", "md5", "zip_member")}
            if isinstance(expected, dict)
            else None
        )
        anchored_raw[filename] = expected_descriptor
        current_binding = raw.get(contract_relative)
        current_file = (
            current_binding.get("raw_file")
            if isinstance(current_binding, dict)
            else None
        )
        current_descriptor = (
            {key: current_file.get(key) for key in ("bytes", "md5", "zip_member")}
            if isinstance(current_file, dict)
            else None
        )
        if (
            expected_descriptor is None
            or current_descriptor != expected_descriptor
            or not isinstance(current_file, dict)
            or current_file.get("actual_md5") != expected_descriptor.get("md5")
        ):
            issues.append(f"SEALED_V01_RAW_SOURCE_MISMATCH:{filename}")
    anchor["raw_sources"] = anchored_raw
    return anchor, issues


def _validate_wipo_receipt(
    project_root: Path, receipt: object
) -> tuple[dict[str, object], list[str]]:
    root = Path(project_root)
    issues: list[str] = []
    binding: dict[str, object] = {}
    if not isinstance(receipt, dict):
        return {}, ["WIPO_RECEIPT_INVALID"]
    if (
        receipt.get("schema_version") != "wipo-source-receipt-v1"
        or receipt.get("status") != "PASS"
        or receipt.get("issues") != []
        or receipt.get("target_edition") != TARGET_EDITION
    ):
        issues.append("WIPO_RECEIPT_INVALID")
    sources = receipt.get("sources")
    if not isinstance(sources, list):
        return {}, issues + ["WIPO_RECEIPT_SOURCES_INVALID"]
    indexed = {
        item.get("source_id"): item
        for item in sources
        if isinstance(item, dict) and isinstance(item.get("source_id"), str)
    }
    specs = {spec.source_id: spec for spec in WIPO_SOURCE_SPECS}
    if len(sources) != len(specs) or set(indexed) != set(specs):
        issues.append("WIPO_RECEIPT_SOURCE_ALLOWLIST_MISMATCH")
    for source_id, spec in specs.items():
        item = indexed.get(source_id)
        if not isinstance(item, dict):
            continue
        relative = item.get("local_relative_path")
        if (
            not isinstance(relative, str)
            or relative != spec.local_relative_path
            or Path(relative).is_absolute()
            or ".." in Path(relative).parts
        ):
            issues.append(f"WIPO_SOURCE_PATH_INVALID:{source_id}")
            continue
        if item.get("member") != spec.member:
            issues.append(f"WIPO_SOURCE_MEMBER_MISMATCH:{source_id}")
        if item.get("source_url") != spec.source_url:
            issues.append(f"WIPO_SOURCE_URL_MISMATCH:{source_id}")
        if item.get("expected_md5") != spec.expected_md5:
            issues.append(f"WIPO_SOURCE_EXPECTED_MD5_MISMATCH:{source_id}")
        if item.get("accessed_on") != ACCESSED_ON:
            issues.append(f"WIPO_SOURCE_ACCESSED_ON_MISMATCH:{source_id}")
        wipo_root = (root / "06-runtime/recency-v0.2/wipo-2024.01").resolve()
        path = (root / relative).resolve()
        try:
            path.relative_to(wipo_root)
        except ValueError:
            issues.append(f"WIPO_SOURCE_PATH_INVALID:{source_id}")
            continue
        if not path.is_file():
            issues.append(f"WIPO_SOURCE_MISSING:{source_id}")
            continue
        try:
            actual = _descriptor(path)
        except (OSError, ValueError):
            issues.append(f"WIPO_SOURCE_UNREADABLE:{source_id}")
            continue
        try:
            with zipfile.ZipFile(path) as archive:
                if spec.member not in archive.namelist():
                    issues.append(f"WIPO_SOURCE_MEMBER_MISSING:{source_id}")
                    continue
                digest = hashlib.md5(usedforsecurity=False)
                with archive.open(spec.member) as source:
                    for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
                        digest.update(chunk)
                actual_md5 = digest.hexdigest()
        except (OSError, RuntimeError, zipfile.BadZipFile, zipfile.LargeZipFile):
            issues.append(f"WIPO_SOURCE_ZIP_INVALID:{source_id}")
            continue
        if (
            item.get("bytes") != actual["bytes"]
            or item.get("zip_sha256") != actual["sha256"]
            or item.get("actual_md5") != actual_md5
            or actual_md5 != spec.expected_md5
        ):
            issues.append(f"WIPO_SOURCE_MISMATCH:{source_id}")
        binding[source_id] = {
            "path": relative,
            "member": spec.member,
            "source_url": spec.source_url,
            "expected_md5": spec.expected_md5,
            "actual_md5": actual_md5,
            "accessed_on": ACCESSED_ON,
            **actual,
        }
    return binding, issues


def _core_receipt_issues(
    receipts: object, *, wipo_receipt: object | None = None
) -> list[str]:
    if not isinstance(receipts, dict):
        return ["CORE_RECEIPTS_INVALID"]
    expected = set(CORE_RECEIPT_STAGES)
    observed = set(receipts)
    issues = [f"CORE_RECEIPT_MISSING:{stage}" for stage in sorted(expected - observed)]
    issues.extend(
        f"CORE_RECEIPT_UNEXPECTED:{stage}" for stage in sorted(observed - expected)
    )
    for stage in sorted(expected & observed):
        receipt = receipts[stage]
        if not isinstance(receipt, dict) or (
            receipt.get("spec_version") != SPEC_VERSION
            or receipt.get("stage") != stage
            or receipt.get("status") != "PASS"
            or receipt.get("issues") != []
        ):
            issues.append(f"CORE_RECEIPT_INVALID:{stage}")
    if wipo_receipt is not None:
        version = receipts.get("validate-version-audit")
        if not isinstance(version, dict) or version.get("wipo_sources") != wipo_receipt:
            issues.append("CORE_RECEIPT_WIPO_MISMATCH:validate-version-audit")
    return issues


def _csv_companion_issues(directory: Path) -> list[str]:
    issues: list[str] = []
    for csv_name, parquet_name in CSV_PARQUET_PAIRS:
        csv_path = Path(directory) / csv_name
        parquet_path = Path(directory) / parquet_name
        try:
            table = pq.read_table(parquet_path)
            schema = table.schema
            expected_rows = [
                [_csv_value(row[name]) for name in schema.names]
                for row in table.to_pylist()
            ]
            with csv_path.open(encoding="utf-8", newline="") as source:
                reader = csv.reader(source)
                header = next(reader, None)
                actual_rows = list(reader)
        except (OSError, StopIteration, ValueError, pa.ArrowException):
            issues.append(f"CSV_COMPANION_UNREADABLE:{csv_name}")
            continue
        if header != schema.names:
            issues.append(f"CSV_HEADER_MISMATCH:{csv_name}")
        if len(actual_rows) != len(expected_rows):
            issues.append(f"CSV_ROWS_MISMATCH:{csv_name}")
        elif actual_rows != expected_rows:
            issues.append(f"CSV_CONTENT_MISMATCH:{csv_name}")
    return issues


def _csv_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _terminal_evidence(directory: Path) -> tuple[dict[str, object], list[str]]:
    directory = Path(directory)
    issues: list[str] = []
    try:
        assessment = pq.read_table(
            directory / "candidate_assessment.parquet",
            columns=[
                "code_a",
                "code_b",
                "numeric_gate_pass",
                "status",
                "semantic_audit_status",
            ],
        ).to_pylist()
        shortlist_rows = pq.ParquetFile(
            directory / "numeric_pass_shortlist.parquet"
        ).metadata.num_rows
        summary = _read_json(directory / "run-summary.json")
        if not isinstance(summary, dict):
            raise TypeError
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        pa.ArrowException,
        json.JSONDecodeError,
    ):
        return {}, ["TERMINAL_EVIDENCE_UNREADABLE"]

    numeric_rows = [row for row in assessment if row["numeric_gate_pass"] is True]
    selected_rows = [
        row
        for row in assessment
        if row["status"] == "RECENT_BOUNDARY_AUDITED_CANDIDATE"
    ]
    numeric_count = len(numeric_rows)
    if any(
        row["numeric_gate_pass"] is not False
        or row["status"]
        not in {"RECENT_STRUCTURAL_CANDIDATE", "RECENT_CITATION_NOT_MATURE"}
        or row["semantic_audit_status"] != "NOT_APPLICABLE_NO_NUMERIC_PASS"
        for row in assessment
    ):
        issues.append("ASSESSMENT_TERMINAL_STATE_CONTRADICTION")
    selected_pair = (
        {"code_a": selected_rows[0]["code_a"], "code_b": selected_rows[0]["code_b"]}
        if len(selected_rows) == 1
        else None
    )
    if numeric_count != 0 or shortlist_rows != 0:
        issues.append("FINAL_NUMERIC_PASS_QUEUE_NOT_EMPTY")
    if shortlist_rows != numeric_count:
        issues.append("NUMERIC_SHORTLIST_COUNT_MISMATCH")
    if selected_rows:
        issues.append("FINAL_SELECTED_PAIR_NOT_NULL")
    counts = summary.get("counts")
    if not isinstance(counts, dict):
        issues.append("RUN_SUMMARY_COUNTS_INVALID")
    else:
        if counts.get("numeric_pass_pairs") != numeric_count:
            issues.append("RUN_SUMMARY_NUMERIC_PASS_COUNT_MISMATCH")
        if counts.get("boundary_audited_candidates") != len(selected_rows):
            issues.append("RUN_SUMMARY_BOUNDARY_COUNT_MISMATCH")
    exhausted = summary.get("audit_queue_exhausted")
    if exhausted is True and numeric_count != 0:
        issues.append("AUDIT_QUEUE_EXHAUSTED_WITH_NONEMPTY_NUMERIC_QUEUE")
    if exhausted is not True:
        issues.append("FINAL_AUDIT_QUEUE_NOT_EXHAUSTED")
    if summary.get("selected_target") is not None or selected_pair is not None:
        issues.append("RUN_SUMMARY_FALSE_SELECTED_TARGET")
    if summary.get("run_status") != NO_TARGET:
        issues.append("RUN_SUMMARY_STATUS_MISMATCH")
    if summary.get("spec_version") != SPEC_VERSION:
        issues.append("RUN_SUMMARY_SPEC_MISMATCH")
    if summary.get("schema_version") != "recency-run-summary-v1":
        issues.append("RUN_SUMMARY_SCHEMA_MISMATCH")
    if summary.get("semantic_audit_reason") != "NUMERIC_PASS_QUEUE_EMPTY":
        issues.append("RUN_SUMMARY_SEMANTIC_REASON_MISMATCH")
    issues.extend(_csv_companion_issues(directory))
    return (
        {
            "run_status": NO_TARGET,
            "numeric_pass_count": numeric_count,
            "selected_pair": selected_pair,
            "audit_queue_exhausted": exhausted,
        },
        issues,
    )


def _build_run_context(
    project_root: Path, staging_dir: Path, core_receipts: object
) -> tuple[dict[str, object], list[str]]:
    root = Path(project_root).resolve()
    staging_dir = Path(staging_dir).resolve()
    issues = _exact_file_issues(staging_dir, RUN_ARTIFACT_FILES, prefix="RUN_STAGE")
    terminal, terminal_issues = _terminal_evidence(staging_dir)
    issues.extend(terminal_issues)
    definitions, definition_issues = _definition_binding(root)
    issues.extend(definition_issues)
    processed, processed_issues = _path_map_binding(
        root, PROCESSED_INPUT_PATHS, prefix="PROCESSED_INPUT"
    )
    issues.extend(processed_issues)
    runtime, runtime_issues = _path_map_binding(
        root, RUNTIME_INPUT_PATHS, prefix="RUNTIME_INPUT"
    )
    issues.extend(runtime_issues)
    raw, raw_issues = _raw_binding(root)
    issues.extend(raw_issues)
    sealed_anchor, sealed_anchor_issues = _sealed_v01_input_anchor(
        root,
        processed,
        raw,
    )
    issues.extend(sealed_anchor_issues)
    version_receipt = (
        core_receipts.get("validate-version-audit")
        if isinstance(core_receipts, dict)
        else None
    )
    wipo_receipt = (
        version_receipt.get("wipo_sources")
        if isinstance(version_receipt, dict)
        else None
    )
    wipo, wipo_issues = _validate_wipo_receipt(root, wipo_receipt)
    issues.extend(wipo_issues)
    issues.extend(_core_receipt_issues(core_receipts, wipo_receipt=wipo_receipt))
    try:
        receipts_copy = json.loads(json.dumps(core_receipts, sort_keys=True))
    except (TypeError, ValueError):
        receipts_copy = {}
        issues.append("CORE_RECEIPTS_NOT_JSON_SERIALIZABLE")
    receipt_hashes = {
        stage: _canonical_json_sha256(receipts_copy[stage])
        for stage in CORE_RECEIPT_STAGES
        if stage in receipts_copy
    }
    return (
        {
            "terminal": terminal,
            "definitions": definitions,
            "processed_inputs": processed,
            "runtime_inputs": runtime,
            "raw_sources": raw,
            "sealed_v01_input_anchor": sealed_anchor,
            "wipo_sources": wipo,
            "wipo_receipt": wipo_receipt,
            "core_receipts": receipts_copy,
            "core_receipt_hashes": receipt_hashes,
        },
        issues,
    )


def write_run_manifest(
    *, project_root: Path, staging_dir: Path, core_receipts: Mapping[str, object]
) -> Path:
    """Write the immutable core receipt after independently checking all evidence."""

    staging_dir = Path(staging_dir).resolve()
    manifest_path = staging_dir / "run-manifest.json"
    if manifest_path.exists():
        raise FileExistsError(manifest_path)
    context, issues = _build_run_context(project_root, staging_dir, core_receipts)
    if issues:
        raise ReleaseValidationError(";".join(issues))
    payload = {
        "schema_version": "recency-run-manifest-v1",
        "spec_version": SPEC_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        **context,
        "outputs": {
            name: _descriptor(staging_dir / name) for name in RUN_ARTIFACT_FILES
        },
    }
    _atomic_json(manifest_path, payload)
    return manifest_path


def _descriptor_map_issues(
    reported: object,
    expected_paths: Mapping[str, Path],
    *,
    prefix: str,
) -> list[str]:
    if not isinstance(reported, dict):
        return [f"{prefix}_MAP_INVALID"]
    issues: list[str] = []
    expected_names = set(expected_paths)
    reported_names = set(reported)
    issues.extend(
        f"{prefix}_MISSING:{name}" for name in sorted(expected_names - reported_names)
    )
    issues.extend(
        f"{prefix}_UNEXPECTED:{name}"
        for name in sorted(reported_names - expected_names)
    )
    for name in sorted(expected_names & reported_names):
        path = Path(expected_paths[name])
        if not path.is_file():
            continue
        try:
            actual = _descriptor(path)
        except (OSError, ValueError, pa.ArrowException):
            issues.append(f"{prefix}_UNREADABLE:{name}")
            continue
        item = reported[name]
        if not isinstance(item, dict):
            issues.append(f"{prefix}_DESCRIPTOR_INVALID:{name}")
            continue
        if item.get("bytes") != actual.get("bytes"):
            issues.append(f"{prefix}_SIZE_MISMATCH:{name}")
        if item.get("sha256") != actual.get("sha256"):
            issues.append(f"{prefix}_HASH_MISMATCH:{name}")
        if path.suffix == ".parquet" and item.get("rows") != actual.get("rows"):
            issues.append(f"{prefix}_ROWS_MISMATCH:{name}")
        if set(item) != set(actual):
            issues.append(f"{prefix}_DESCRIPTOR_FIELDS_MISMATCH:{name}")
    return issues


def validate_run_manifest(
    project_root: Path, output_dir: Path, *, stage: str = "run"
) -> list[str]:
    """Validate the core manifest at run, pre-selection, or final release stage."""

    expected_by_stage = {
        "run": RUN_STAGE_FILES,
        "selection": SELECTION_INPUT_FILES,
        "final": FINAL_OUTPUT_FILES,
    }
    if stage not in expected_by_stage:
        raise ValueError(f"unknown release stage: {stage}")
    root = Path(project_root).resolve()
    output_dir = Path(output_dir).absolute()
    issues = _exact_file_issues(
        output_dir, expected_by_stage[stage], prefix="RUN_STAGE"
    )
    manifest_path = output_dir / "run-manifest.json"
    try:
        manifest = _read_json(manifest_path)
        if not isinstance(manifest, dict):
            raise TypeError
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return issues + ["RUN_MANIFEST_UNREADABLE"]
    if manifest.get("schema_version") != "recency-run-manifest-v1":
        issues.append("RUN_MANIFEST_SCHEMA_MISMATCH")
    if manifest.get("spec_version") != SPEC_VERSION:
        issues.append("RUN_MANIFEST_SPEC_MISMATCH")
    if set(manifest) != RUN_MANIFEST_TOP_LEVEL_KEYS:
        issues.append("RUN_MANIFEST_TOP_LEVEL_KEYS_MISMATCH")
    expected_paths = {name: output_dir / name for name in RUN_ARTIFACT_FILES}
    issues.extend(
        _descriptor_map_issues(
            manifest.get("outputs"), expected_paths, prefix="RUN_OUTPUT"
        )
    )
    terminal, terminal_issues = _terminal_evidence(output_dir)
    issues.extend(terminal_issues)
    if manifest.get("terminal") != terminal:
        issues.append("RUN_MANIFEST_TERMINAL_MISMATCH")
    current_context, context_issues = _build_run_context(
        root, output_dir, manifest.get("core_receipts")
    )
    # The context helper expects only the 17 source files. At later stages its
    # allowlist finding is handled above and is not an identity failure.
    context_issues = [
        issue for issue in context_issues if not issue.startswith("RUN_STAGE_")
    ]
    issues.extend(context_issues)
    for key in (
        "definitions",
        "processed_inputs",
        "runtime_inputs",
        "raw_sources",
        "sealed_v01_input_anchor",
        "wipo_sources",
        "wipo_receipt",
    ):
        if manifest.get(key) != current_context.get(key):
            issues.append(f"RUN_MANIFEST_{key.upper()}_MISMATCH")
    if manifest.get("core_receipts") != current_context.get("core_receipts"):
        issues.append("RUN_MANIFEST_CORE_RECEIPTS_MISMATCH")
    reported_receipt_hashes = manifest.get("core_receipt_hashes")
    expected_receipt_hashes = current_context.get("core_receipt_hashes")
    if not isinstance(reported_receipt_hashes, dict):
        issues.append("CORE_RECEIPT_HASHES_INVALID")
    elif isinstance(expected_receipt_hashes, dict):
        for receipt_stage in CORE_RECEIPT_STAGES:
            if reported_receipt_hashes.get(
                receipt_stage
            ) != expected_receipt_hashes.get(receipt_stage):
                issues.append(f"CORE_RECEIPT_HASH_MISMATCH:{receipt_stage}")
        if set(reported_receipt_hashes) != set(CORE_RECEIPT_STAGES):
            issues.append("CORE_RECEIPT_HASH_ALLOWLIST_MISMATCH")
    return list(dict.fromkeys(issues))


def _selection_summary_issues(
    project_root: Path, output_dir: Path
) -> tuple[dict[str, object], list[str]]:
    output_dir = Path(output_dir)
    issues: list[str] = []
    try:
        summary = _read_json(output_dir / "selection-summary.json")
        if not isinstance(summary, dict):
            raise TypeError
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return {}, ["SELECTION_SUMMARY_UNREADABLE"]
    terminal, terminal_issues = _terminal_evidence(output_dir)
    issues.extend(terminal_issues)
    expected = {
        "schema_version": "recency-selection-summary-v1",
        "spec_version": SPEC_VERSION,
        "run_status": terminal.get("run_status"),
        "numeric_pass_count": terminal.get("numeric_pass_count"),
        "audit_queue_exhausted": terminal.get("audit_queue_exhausted"),
        "selected_pair": terminal.get("selected_pair"),
        "report_path": REPORT_PATH,
    }
    if summary != expected:
        issues.append("SELECTION_SUMMARY_SEMANTIC_MISMATCH")
    report = Path(project_root) / REPORT_PATH
    if not report.is_file():
        issues.append("SELECTION_REPORT_MISSING")
    return expected, issues


def write_selection_manifest(*, project_root: Path, staging_dir: Path) -> Path:
    """Bind the validated core receipt, null selection, and external report."""

    root = Path(project_root).resolve()
    staging_dir = Path(staging_dir).resolve()
    manifest_path = staging_dir / "selection-manifest.json"
    if manifest_path.exists():
        raise FileExistsError(manifest_path)
    issues = validate_run_manifest(root, staging_dir, stage="selection")
    selection, selection_issues = _selection_summary_issues(root, staging_dir)
    issues.extend(selection_issues)
    if issues:
        raise ReleaseValidationError(";".join(issues))
    payload = {
        "schema_version": "recency-selection-manifest-v1",
        "spec_version": SPEC_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "selection": selection,
        "run_manifest": _descriptor(staging_dir / "run-manifest.json"),
        "selection_summary": _descriptor(staging_dir / "selection-summary.json"),
        "report": {
            "path": REPORT_PATH,
            **_descriptor(root / REPORT_PATH),
        },
    }
    _atomic_json(manifest_path, payload)
    return manifest_path


def validate_selection_manifest(project_root: Path, output_dir: Path) -> list[str]:
    """Validate the exact 20-file release and its external report binding."""

    root = Path(project_root).resolve()
    output_dir = Path(output_dir).absolute()
    issues = validate_run_manifest(root, output_dir, stage="final")
    manifest_path = output_dir / "selection-manifest.json"
    try:
        manifest = _read_json(manifest_path)
        if not isinstance(manifest, dict):
            raise TypeError
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return list(dict.fromkeys(issues + ["SELECTION_MANIFEST_UNREADABLE"]))
    if manifest.get("schema_version") != "recency-selection-manifest-v1":
        issues.append("SELECTION_MANIFEST_SCHEMA_MISMATCH")
    if manifest.get("spec_version") != SPEC_VERSION:
        issues.append("SELECTION_MANIFEST_SPEC_MISMATCH")
    if set(manifest) != SELECTION_MANIFEST_TOP_LEVEL_KEYS:
        issues.append("SELECTION_MANIFEST_TOP_LEVEL_KEYS_MISMATCH")
    expected_selection, selection_issues = _selection_summary_issues(root, output_dir)
    issues.extend(selection_issues)
    if manifest.get("selection") != expected_selection:
        issues.append("SELECTION_MANIFEST_SEMANTIC_MISMATCH")
    descriptors = (
        ("run_manifest", output_dir / "run-manifest.json", "SELECTION_RUN_MANIFEST"),
        (
            "selection_summary",
            output_dir / "selection-summary.json",
            "SELECTION_SUMMARY",
        ),
    )
    for key, path, prefix in descriptors:
        try:
            descriptor = _descriptor(path)
        except (OSError, ValueError, pa.ArrowException):
            issues.append(f"{prefix}_DESCRIPTOR_UNREADABLE")
            continue
        if manifest.get(key) != descriptor:
            issues.append(f"{prefix}_DESCRIPTOR_MISMATCH")
    report = root / REPORT_PATH
    try:
        expected_report = (
            {"path": REPORT_PATH, **_descriptor(report)} if report.is_file() else None
        )
    except (OSError, ValueError, pa.ArrowException):
        expected_report = None
        issues.append("SELECTION_REPORT_DESCRIPTOR_UNREADABLE")
    if manifest.get("report") != expected_report:
        issues.append("SELECTION_REPORT_DESCRIPTOR_MISMATCH")
    return list(dict.fromkeys(issues))


def publish_staged_release(
    *, project_root: Path, staging_dir: Path, output_dir: Path
) -> Path:
    """Atomically rename a valid sibling staging tree to a new destination."""

    staging_dir = Path(staging_dir).absolute()
    output_dir = Path(output_dir).absolute()
    if os.path.lexists(output_dir):
        if output_dir.is_symlink():
            raise ReleaseValidationError("OUTPUT_DESTINATION_SYMLINK")
        raise FileExistsError(output_dir)
    if staging_dir.is_symlink():
        raise ReleaseValidationError("STAGING_DIRECTORY_SYMLINK")
    if output_dir.parent.is_symlink():
        raise ReleaseValidationError("OUTPUT_PARENT_SYMLINK")
    if staging_dir.parent.is_symlink():
        raise ReleaseValidationError("STAGING_PARENT_SYMLINK")
    if staging_dir.parent != output_dir.parent:
        raise ReleaseValidationError("STAGING_NOT_IN_OUTPUT_PARENT")
    if staging_dir.parent.resolve(strict=True) != output_dir.parent.resolve(
        strict=True
    ):
        raise ReleaseValidationError("STAGING_NOT_IN_RESOLVED_OUTPUT_PARENT")
    issues = validate_selection_manifest(project_root, staging_dir)
    if issues:
        raise ReleaseValidationError(";".join(issues))
    _rename_noreplace(staging_dir, output_dir)
    return output_dir


def _rename_noreplace(source: Path, destination: Path) -> None:
    """Atomically rename a directory while refusing a racing destination."""

    source_bytes = os.fsencode(source)
    destination_bytes = os.fsencode(destination)
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        rename = libc.renamex_np
        rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        result = rename(source_bytes, destination_bytes, 0x00000004)
    elif hasattr(libc, "renameat2"):
        rename = libc.renameat2
        rename.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        rename.restype = ctypes.c_int
        result = rename(-100, source_bytes, -100, destination_bytes, 1)
    else:  # Windows os.rename is no-replace; rare Unix lacks an atomic API.
        if os.name != "nt":
            raise ReleaseValidationError("ATOMIC_NOREPLACE_RENAME_UNAVAILABLE")
        os.rename(source, destination)
        return
    if result == 0:
        return
    error_number = ctypes.get_errno()
    if error_number in {errno.EEXIST, errno.ENOTEMPTY}:
        raise FileExistsError(error_number, os.strerror(error_number), destination)
    raise OSError(error_number, os.strerror(error_number), destination)
