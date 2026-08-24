"""Read-only provenance checks for the frozen WIPO IPC 2024.01 bundle."""

from __future__ import annotations

import hashlib
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

TARGET_EDITION = "2024.01"
ACCESSED_ON = "2026-08-09"
_LOCAL_SOURCE_ROOT = "06-runtime/recency-v0.2/wipo-2024.01"
_MASTER_FILE_URL = (
    "https://www.wipo.int/classifications/data/ipc/"
    "ITSupport_and_download_area/20240101/MasterFiles"
)
_VALIDITY_FILE_URL = (
    "https://www.wipo.int/classifications/data/ipc/"
    "ITSupport_and_download_area/20240101/validity_file"
)


@dataclass(frozen=True)
class WipoSourceSpec:
    source_id: str
    local_relative_path: str
    member: str
    expected_md5: str
    source_url: str


WIPO_SOURCE_SPECS = (
    WipoSourceSpec(
        source_id="scheme_en",
        local_relative_path=f"{_LOCAL_SOURCE_ROOT}/ipc_scheme_20240101.zip",
        member="EN_ipc_scheme_20240101.xml",
        expected_md5="1d3693542e205debe423e3892cbee0b3",
        source_url=f"{_MASTER_FILE_URL}/ipc_scheme_20240101.zip",
    ),
    WipoSourceSpec(
        source_id="concordance",
        local_relative_path=(f"{_LOCAL_SOURCE_ROOT}/ipc_concordancelist_20240101.zip"),
        member="ipc_concordancelist_20240101.xml",
        expected_md5="78d5ad340b5fa42639dd8ca0f164e6d4",
        source_url=f"{_MASTER_FILE_URL}/ipc_concordancelist_20240101.zip",
    ),
    WipoSourceSpec(
        source_id="warnings_en",
        local_relative_path=f"{_LOCAL_SOURCE_ROOT}/ipc_warnings_20240101.zip",
        member="EN_ipc_warnings_20240101.xml",
        expected_md5="7b299434a854ec95300ef4a054c03085",
        source_url=f"{_MASTER_FILE_URL}/ipc_warnings_20240101.zip",
    ),
    WipoSourceSpec(
        source_id="validity",
        local_relative_path=(
            f"{_LOCAL_SOURCE_ROOT}/ipcr_validity_20240101_core_2024.zip"
        ),
        member="ipcr_validity_20240101_core_2024.xml",
        expected_md5="d215098be46b3dff3ee134c9311aa3f3",
        source_url=(f"{_VALIDITY_FILE_URL}/ipcr_validity_20240101_core_2024.zip"),
    ),
)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _member_md5(archive: zipfile.ZipFile, member: str) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with archive.open(member) as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_wipo_source_bundle(
    *,
    project_root: Path,
    specs: Sequence[WipoSourceSpec] = WIPO_SOURCE_SPECS,
) -> tuple[list[str], dict[str, object]]:
    """Validate exact ZIP members and return deterministic JSON-safe evidence."""

    root = Path(project_root)
    issues: list[str] = []
    sources: list[dict[str, object]] = []

    for spec in specs:
        relative_path = Path(spec.local_relative_path).as_posix()
        archive_path = root / relative_path
        source_receipt: dict[str, object] = {
            "source_id": spec.source_id,
            "local_relative_path": relative_path,
            "member": spec.member,
            "expected_md5": spec.expected_md5,
            "actual_md5": None,
            "zip_sha256": None,
            "bytes": None,
            "source_url": spec.source_url,
            "accessed_on": ACCESSED_ON,
        }
        sources.append(source_receipt)

        if not archive_path.is_file():
            issues.append(f"WIPO_SOURCE_ARCHIVE_MISSING:{spec.source_id}")
            continue

        try:
            source_receipt["bytes"] = archive_path.stat().st_size
            source_receipt["zip_sha256"] = _file_sha256(archive_path)
        except OSError:
            issues.append(f"WIPO_SOURCE_ARCHIVE_READ_ERROR:{spec.source_id}")
            continue

        try:
            with zipfile.ZipFile(archive_path) as archive:
                if spec.member not in archive.namelist():
                    issues.append(f"WIPO_SOURCE_MEMBER_MISSING:{spec.source_id}")
                    continue
                actual_md5 = _member_md5(archive, spec.member)
        except (OSError, RuntimeError, zipfile.BadZipFile, zipfile.LargeZipFile):
            issues.append(f"WIPO_SOURCE_ZIP_INVALID:{spec.source_id}")
            continue

        source_receipt["actual_md5"] = actual_md5
        if actual_md5 != spec.expected_md5:
            issues.append(f"WIPO_SOURCE_MEMBER_MD5_MISMATCH:{spec.source_id}")

    receipt: dict[str, object] = {
        "schema_version": "wipo-source-receipt-v1",
        "target_edition": TARGET_EDITION,
        "status": "PASS" if not issues else "FAIL",
        "issues": list(issues),
        "sources": sources,
    }
    return issues, receipt
