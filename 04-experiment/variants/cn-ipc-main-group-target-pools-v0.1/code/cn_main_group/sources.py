from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import hashlib
from pathlib import Path
import zipfile


WIPO_EDITION = "2025.01"
WIPO_EDITION_DATE = "20250101"
SOURCE_AUDIT_DATE = "2026-08-31"
MASTER_ROOT = (
    "https://www.wipo.int/classifications/data/ipc/"
    "ITSupport_and_download_area/20250101/MasterFiles"
)
VALIDITY_ROOT = (
    "https://www.wipo.int/classifications/data/ipc/"
    "ITSupport_and_download_area/20250101/validity_file"
)


@dataclass(frozen=True)
class WipoSourceSpec:
    source_id: str
    filename: str
    member: str
    expected_member_md5: str
    source_url: str


WIPO_SOURCE_SPECS = (
    WipoSourceSpec(
        source_id="scheme_en",
        filename="ipc_scheme_20250101.zip",
        member="EN_ipc_scheme_20250101.xml",
        expected_member_md5="bccfe2d5ac92b3dbfddcedddc41d69f2",
        source_url=f"{MASTER_ROOT}/ipc_scheme_20250101.zip",
    ),
    WipoSourceSpec(
        source_id="concordance",
        filename="ipc_concordancelist_20250101.zip",
        member="ipc_concordancelist_20250101.xml",
        expected_member_md5="0d301f2937ec67d8ec2f86ca5cdc175e",
        source_url=f"{MASTER_ROOT}/ipc_concordancelist_20250101.zip",
    ),
    WipoSourceSpec(
        source_id="warnings_en",
        filename="ipc_warnings_20250101.zip",
        member="EN_ipc_warnings_20250101.xml",
        expected_member_md5="0068bcce82c123250df2045528f2ff6f",
        source_url=f"{MASTER_ROOT}/ipc_warnings_20250101.zip",
    ),
    WipoSourceSpec(
        source_id="validity",
        filename="ipcr_validity_20250101_core_2025.zip",
        member="ipcr_validity_20250101_core_2025.xml",
        expected_member_md5="8070b38a1a758a9145529b632b3fc277",
        source_url=f"{VALIDITY_ROOT}/ipcr_validity_20250101_core_2025.zip",
    ),
)


def _sha256_file(path: Path) -> str:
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


def validate_wipo_bundle(
    *,
    source_root: Path,
    specs: Sequence[WipoSourceSpec] = WIPO_SOURCE_SPECS,
) -> tuple[list[str], dict[str, object]]:
    """Validate exact WIPO ZIP members and return provenance evidence."""

    root = Path(source_root)
    issues: list[str] = []
    sources: list[dict[str, object]] = []
    for spec in specs:
        path = root / spec.filename
        row: dict[str, object] = {
            "source_id": spec.source_id,
            "path": str(path),
            "filename": spec.filename,
            "member": spec.member,
            "expected_member_md5": spec.expected_member_md5,
            "actual_member_md5": None,
            "zip_sha256": None,
            "bytes": None,
            "source_url": spec.source_url,
        }
        sources.append(row)
        if not path.is_file():
            issues.append(f"WIPO_SOURCE_MISSING:{spec.source_id}")
            continue
        try:
            row["bytes"] = path.stat().st_size
            row["zip_sha256"] = _sha256_file(path)
            with zipfile.ZipFile(path) as archive:
                if spec.member not in archive.namelist():
                    issues.append(f"WIPO_MEMBER_MISSING:{spec.source_id}")
                    continue
                actual = _member_md5(archive, spec.member)
        except (OSError, RuntimeError, zipfile.BadZipFile, zipfile.LargeZipFile):
            issues.append(f"WIPO_ZIP_INVALID:{spec.source_id}")
            continue
        row["actual_member_md5"] = actual
        if actual != spec.expected_member_md5:
            issues.append(f"WIPO_MEMBER_MD5_MISMATCH:{spec.source_id}")

    return issues, {
        "schema_version": "cn-ipc-main-group-target-pools-v0.1/wipo-source-1",
        "edition": WIPO_EDITION,
        "edition_date": WIPO_EDITION_DATE,
        "source_audit_date": SOURCE_AUDIT_DATE,
        "status": "PASS" if not issues else "FAIL",
        "issues": list(issues),
        "sources": sources,
    }
