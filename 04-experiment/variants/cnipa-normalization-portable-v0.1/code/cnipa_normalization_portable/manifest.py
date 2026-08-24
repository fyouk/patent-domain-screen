from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .adapter import AdapterError, build_source_contract


SCHEMA = "cnipa-normalization-portable-v0.1/membership-1"
FALSE_FLAGS = {
    "xml_normalization_performed": False,
    "a_b_mapping_performed": False,
    "citation_resolution_complete": False,
    "screening_authorized": False,
    "candidate_domain_claimed": False,
}


class ManifestError(RuntimeError):
    """Raised when normalization membership cannot be bound safely."""


def _sha256_payload(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _check_flags(payload: dict[str, Any], label: str) -> None:
    flags = payload.get("flags")
    if not isinstance(flags, dict):
        raise ManifestError(f"{label} flags are missing")
    for key, expected in FALSE_FLAGS.items():
        if flags.get(key) is not expected:
            raise ManifestError(f"{label} flag must remain false: {key}")


def build_membership_manifest(
    *,
    layout: dict[str, Any],
    publish_evidence: dict[str, Any],
    source_root: Path,
    expected_counts: dict[str, int],
    available_bytes: int,
    estimated_output_bytes: int,
    max_scratch_bytes: int,
    reserve_bytes: int,
) -> dict[str, Any]:
    """Bind payloads from the prior acquisition stage without real runtime files."""

    if set(expected_counts) != {"A", "B", "total"}:
        raise ManifestError("expected_counts must contain exactly A, B and total")
    if expected_counts["A"] + expected_counts["B"] != expected_counts["total"]:
        raise ManifestError("expected_counts total is inconsistent")
    if min(available_bytes, estimated_output_bytes, max_scratch_bytes, reserve_bytes) < 0:
        raise ManifestError("capacity values must be non-negative")
    _check_flags(layout, "layout")
    _check_flags(publish_evidence, "publish evidence")
    if publish_evidence.get("incoming_empty") is not True:
        raise ManifestError("incoming area is not marked empty")
    if publish_evidence.get("local_sha256_bound") != expected_counts["total"]:
        raise ManifestError("local SHA-256 count does not match target count")
    if publish_evidence.get("remote_identity_frozen") != expected_counts["total"]:
        raise ManifestError("remote identity count does not match target count")
    records = publish_evidence.get("records")
    packages = layout.get("packages")
    if not isinstance(records, list) or len(records) != expected_counts["total"]:
        raise ManifestError("publish evidence record count is not exact")
    if not isinstance(packages, list):
        raise ManifestError("layout packages are missing")
    records_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    for record in records:
        product = record.get("product")
        release_date = record.get("release_date")
        remote_path = record.get("remote_path")
        key = (str(product), str(release_date), Path(str(remote_path)).name)
        if key in records_by_key:
            raise ManifestError(f"duplicate publish evidence record: {key}")
        if record.get("publication_status") != "PUBLISHED_NO_REPLACE":
            raise ManifestError(f"publish record is not accepted: {key}")
        records_by_key[key] = record

    source_root = Path(source_root).resolve(strict=True)
    result_packages: list[dict[str, Any]] = []
    counts = {"A": 0, "B": 0}
    for package in packages:
        product = package.get("product")
        release_date = package.get("release_date")
        required = package.get("layout", {}).get("required_companions")
        if product not in {"A", "B"} or not isinstance(release_date, str):
            raise ManifestError("layout package has invalid product/date")
        if package.get("acquisition_status") == "IMPORTED_V0.7":
            continue
        if not isinstance(required, list) or not required:
            raise ManifestError(f"package has no required companions: {product}/{release_date}")
        row = {
            "product": product,
            "release_date": release_date,
            "companion_volumes": [],
        }
        for basename in required:
            key = (product, release_date, str(basename))
            record = records_by_key.get(key)
            if record is None:
                raise ManifestError(f"missing publish evidence record: {key}")
            row["companion_volumes"].append(
                {
                    "basename": basename,
                    "remote_path": record["remote_path"],
                    "remote_size": record["remote_size"],
                    "remote_mdtm": record["remote_mdtm"],
                    "companion_path": record["companion_published_path"],
                    "companion_identity": record["companion_identity"],
                    "final_volume_path": record["final_volume_published_path"],
                    "final_volume_identity": record.get("final_volume_identity"),
                }
            )
        try:
            contract = build_source_contract(
                row,
                source_root=source_root,
                cutoff_digest="0" * 64,
                parser_schema_digest="0" * 64,
            )
        except (AdapterError, KeyError, TypeError, ValueError) as error:
            raise ManifestError(str(error)) from error
        counts[product] += 1
        result_packages.append(
            {
                "product": product,
                "release_date": release_date,
                "source_contract": contract,
                "source_identity_bound": True,
                "normalization_status": "PENDING",
            }
        )

    if counts != {"A": expected_counts["A"], "B": expected_counts["B"]}:
        raise ManifestError(f"product counts mismatch: {counts}")
    headroom = available_bytes - estimated_output_bytes - max_scratch_bytes
    if headroom < reserve_bytes:
        raise ManifestError(
            f"normalization capacity gate failed: headroom={headroom} reserve={reserve_bytes}"
        )
    return {
        "schema_version": SCHEMA,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "layout_digest": _sha256_payload(layout),
        "publish_evidence_digest": _sha256_payload(publish_evidence),
        "target_counts": dict(expected_counts),
        "capacity_gate": {
            "available_bytes": available_bytes,
            "estimated_output_bytes": estimated_output_bytes,
            "max_scratch_bytes": max_scratch_bytes,
            "reserve_bytes": reserve_bytes,
            "headroom_bytes": headroom,
            "passed": True,
        },
        "packages": sorted(result_packages, key=lambda row: (row["product"], row["release_date"])),
        "flags": dict(FALSE_FLAGS),
        "non_goals": [
            "xml_normalization",
            "a_b_mapping",
            "citation_resolution",
            "family_priority_concordance",
            "screening",
            "candidate_domain_claim",
        ],
    }
