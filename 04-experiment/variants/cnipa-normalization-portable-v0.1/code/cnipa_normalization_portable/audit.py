from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any


class AuditError(RuntimeError):
    """Raised when terminal receipt aggregation is incomplete or inconsistent."""


def _sha256_payload(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def build_run_manifest(
    *,
    receipts: list[dict[str, Any]],
    membership_digest: str,
    expected_counts: dict[str, int],
) -> dict[str, Any]:
    if len(membership_digest) != 64:
        raise AuditError("membership digest must be SHA-256")
    if set(expected_counts) != {"A", "B", "total"}:
        raise AuditError("expected counts must contain A, B and total")
    if len(receipts) != expected_counts["total"]:
        raise AuditError("terminal receipt count is not exact")
    rows: list[dict[str, Any]] = []
    for receipt in receipts:
        if receipt.get("product") not in {"A", "B"}:
            raise AuditError("receipt product is invalid")
        if receipt.get("status") not in {"COMPLETE", "HOLD"}:
            raise AuditError("receipt status is not terminal")
        if receipt.get("source_identity_bound") is not True:
            raise AuditError("receipt source identity is not bound")
        rows.append(
            {
                "product": receipt["product"],
                "release_date": receipt.get("release_date"),
                "status": receipt["status"],
                "run_id": receipt.get("run_id"),
                "planned_xml_count": receipt.get("planned_xml_count", 0),
                "parse_pass_count": receipt.get("parse_pass_count", 0),
                "record_hold_count": receipt.get("record_hold_count", 0),
                "error": receipt.get("error"),
                "source_identity_bound": True,
            }
        )
    product_counts = {product: sum(row["product"] == product for row in rows) for product in ("A", "B")}
    if product_counts != {"A": expected_counts["A"], "B": expected_counts["B"]}:
        raise AuditError(f"product receipt counts differ: {product_counts}")
    counts = {
        "complete": sum(row["status"] == "COMPLETE" for row in rows),
        "hold": sum(row["status"] == "HOLD" for row in rows),
        "total": len(rows),
    }
    return {
        "schema_version": "cnipa-normalization-portable-v0.1/run-manifest-1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "membership_digest": membership_digest,
        "expected_counts": dict(expected_counts),
        "counts": counts,
        "product_counts": product_counts,
        "receipts": sorted(rows, key=lambda row: (row["product"], row["release_date"] or "")),
        "flags": {
            "xml_normalization_performed": False,
            "a_b_mapping_performed": False,
            "citation_resolution_complete": False,
            "screening_authorized": False,
            "candidate_domain_claimed": False,
        },
    }


def build_release_audit(run_manifest: dict[str, Any]) -> dict[str, Any]:
    counts = run_manifest.get("counts", {})
    total = counts.get("total")
    complete = counts.get("complete")
    holds = [row for row in run_manifest.get("receipts", []) if row.get("status") == "HOLD"]
    if complete == total and total:
        status = "PASS"
    elif complete is not None and holds and complete + len(holds) == total:
        status = "PASS_WITH_LIMITATIONS"
    else:
        status = "CONTINUE"
    return {
        "schema_version": "cnipa-normalization-portable-v0.1/release-audit-1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "processing_complete": status == "PASS",
        "release_accepted": status == "PASS",
        "target_counts": run_manifest.get("expected_counts"),
        "receipt_counts": counts,
        "holds": holds,
        "flags": {
            "xml_normalization_performed": False,
            "a_b_mapping_performed": False,
            "citation_resolution_complete": False,
            "screening_authorized": False,
            "candidate_domain_claimed": False,
        },
        "run_manifest_digest": _sha256_payload(run_manifest),
    }
