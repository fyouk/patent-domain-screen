"""Independent raw IPC source contract for fields omitted by pilot-v0.1."""

from __future__ import annotations

import csv
import hashlib
import json
import zipfile
from pathlib import Path


def _md5(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_ipc_source_contract(
    *, archive_path: Path, contract_path: Path
) -> list[str]:
    return validate_zip_source_contract(
        archive_path=archive_path,
        contract_path=contract_path,
        issue_prefix="IPC_SOURCE",
    )


def validate_zip_source_contract(
    *, archive_path: Path, contract_path: Path, issue_prefix: str
) -> list[str]:
    if not issue_prefix or not issue_prefix.replace("_", "").isalnum():
        raise ValueError("issue_prefix must contain only letters, digits, underscores")
    try:
        contract = json.loads(Path(contract_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return [f"{issue_prefix}_CONTRACT_INVALID"]
    path = Path(archive_path)
    if not path.is_file():
        return [f"{issue_prefix}_MISSING"]
    issues: list[str] = []
    if path.stat().st_size != contract.get("bytes"):
        issues.append(f"{issue_prefix}_SIZE_MISMATCH")
    if _md5(path) != contract.get("md5"):
        issues.append(f"{issue_prefix}_MD5_MISMATCH")
    member = contract.get("zip_member")
    expected_columns = tuple(contract.get("required_exact_columns", ()))
    try:
        with zipfile.ZipFile(path) as archive:
            if member not in archive.namelist():
                issues.append(f"{issue_prefix}_MEMBER_MISSING")
            else:
                with archive.open(member) as source:
                    line = source.readline().decode("utf-8-sig").rstrip("\r\n")
                header = tuple(next(csv.reader([line], delimiter="\t")))
                if header != expected_columns:
                    issues.append(f"{issue_prefix}_HEADER_MISMATCH")
    except (OSError, UnicodeDecodeError, ValueError, zipfile.BadZipFile):
        issues.append(f"{issue_prefix}_ZIP_INVALID")
    return issues
