"""Identity and sealed-baseline checks isolated from pilot-v0.1 code."""

from __future__ import annotations

import hashlib
import json
import tomllib
from collections.abc import Mapping
from pathlib import Path

BASELINE_PATHS = (
    "04-experiment/output/pilot-v0.1/run-manifest.json",
    "04-experiment/output/pilot-v0.1/selection-manifest.json",
    "05-writing/目标专利域识别报告.md",
    "config/screening.toml",
)
SEALED_BASELINE_CONFIG_PATHS = {
    "run_manifest_sha256": BASELINE_PATHS[0],
    "selection_manifest_sha256": BASELINE_PATHS[1],
    "report_sha256": BASELINE_PATHS[2],
    "screening_toml_sha256": BASELINE_PATHS[3],
}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_sha256(path: Path) -> str:
    root = Path(path)
    digest = hashlib.sha256()
    for item in sorted(root.rglob("*.py")):
        digest.update(item.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(item.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def current_run_identity(project_root: Path) -> dict[str, object]:
    root = Path(project_root)
    return {
        "spec_version": "recency-v0.2",
        "config_sha256": file_sha256(root / "config/screening-recency-v0.2.toml"),
        "variant_code_sha256": tree_sha256(
            root / "04-experiment/variants/recency-v0.2/code"
        ),
        "source_manifest_sha256": file_sha256(
            root / "03-data/raw/patentsview-2024/source-manifest.json"
        ),
        "uv_lock_sha256": file_sha256(root / "uv.lock"),
        "sealed_baseline_sha256": {
            relative: file_sha256(root / relative) for relative in BASELINE_PATHS
        },
    }


def sealed_baseline_hashes_from_config(config_path: Path) -> dict[str, str]:
    """Return the exact canonical v0.1 path/hash map frozen in v0.2 config."""

    with Path(config_path).open("rb") as source:
        payload = tomllib.load(source)
    section = payload.get("sealed_baseline")
    expected_keys = {"spec", *SEALED_BASELINE_CONFIG_PATHS}
    if (
        not isinstance(section, dict)
        or set(section) != expected_keys
        or section.get("spec") != "pilot-v0.1"
    ):
        raise ValueError("sealed_baseline must contain the exact pilot-v0.1 hash set")
    canonical: dict[str, str] = {}
    for config_key, relative in SEALED_BASELINE_CONFIG_PATHS.items():
        value = section.get(config_key)
        if (
            not isinstance(value, str)
            or len(value) != 64
            or any(character not in "0123456789abcdef" for character in value)
        ):
            raise ValueError(f"invalid sealed baseline hash: {config_key}")
        canonical[relative] = value
    return canonical


def validate_sealed_baseline_receipt(
    receipt_path: Path, expected_hashes: Mapping[str, str]
) -> tuple[dict[str, str], list[str]]:
    """Require the advisory v0.1 receipt to repeat the config trust root exactly."""

    issues: list[str] = []
    reported: dict[str, str] = {}
    try:
        with Path(receipt_path).open(encoding="utf-8") as source:
            receipt = json.load(source)
        if not isinstance(receipt, dict) or receipt.get("spec") != "pilot-v0.1":
            raise TypeError
        if receipt.get("final_validator") != {"status": "PASS", "issues": []}:
            issues.append("SEALED_BASELINE_FINAL_RECEIPT_INVALID")
        if receipt.get("selection_validator") != {"status": "PASS", "issues": []}:
            issues.append("SEALED_BASELINE_SELECTION_RECEIPT_INVALID")
        hashes = receipt.get("hashes")
        if not isinstance(hashes, dict):
            raise TypeError
        if set(hashes) != set(BASELINE_PATHS):
            issues.append("SEALED_BASELINE_HASH_ALLOWLIST_MISMATCH")
        for relative in BASELINE_PATHS:
            value = hashes.get(relative)
            if not isinstance(value, str):
                continue
            reported[relative] = value
            if value != expected_hashes.get(relative):
                issues.append(f"SEALED_BASELINE_RECEIPT_HASH_MISMATCH:{relative}")
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        issues.append("SEALED_BASELINE_RECEIPT_INVALID")
    return reported, issues


def validate_sealed_baseline(
    project_root: Path, expected_hashes: Mapping[str, str]
) -> list[str]:
    root = Path(project_root)
    issues: list[str] = []
    for relative in BASELINE_PATHS:
        expected = expected_hashes.get(relative)
        path = root / relative
        if expected is None:
            issues.append(f"SEALED_BASELINE_EXPECTATION_MISSING:{relative}")
        elif not path.is_file():
            issues.append(f"SEALED_BASELINE_FILE_MISSING:{relative}")
        elif file_sha256(path) != expected:
            issues.append(f"SEALED_BASELINE_HASH_MISMATCH:{relative}")
    return issues
