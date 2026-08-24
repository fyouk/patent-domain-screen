from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))

from cnipa_normalization_portable.adapter import AdapterError, build_source_contract  # noqa: E402
from cnipa_normalization_portable.audit import (  # noqa: E402
    build_release_audit,
    build_run_manifest,
)
from cnipa_normalization_portable.manifest import (  # noqa: E402
    ManifestError,
    build_membership_manifest,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PortableNormalizationContractTests(unittest.TestCase):
    def test_adapter_binds_a_and_b_sources_without_hardcoded_remote_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "source"
            root.mkdir()
            row = self._package_row(root, "A", "20240126")

            contract = build_source_contract(
                row,
                source_root=root,
                cutoff_digest="a" * 64,
                parser_schema_digest="b" * 64,
            )

            self.assertEqual(contract["product"], "A")
            self.assertTrue(contract["source_identity_bound"])
            self.assertEqual(contract["final_remote_identity_status"], "INHERITED_LOCAL_ONLY")
            self.assertEqual(contract["companion_volumes"][0]["basename"], "20240126.z01")

    def test_manifest_binds_membership_and_fails_closed_on_capacity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "source"
            root.mkdir()
            packages = []
            records = []
            for product, release_date in (("A", "20240126"), ("B", "20241227")):
                row = self._package_row(root, product, release_date)
                package = {
                    "product": product,
                    "release_date": release_date,
                    "acquisition_status": "PENDING",
                    "layout": {"required_companions": [f"{release_date}.z01"]},
                }
                packages.append(package)
                volume = row["companion_volumes"][0]
                records.append(
                    {
                        "product": product,
                        "release_date": release_date,
                        "remote_path": f"{product}/{release_date}/{release_date}.z01",
                        "remote_size": volume["remote_size"],
                        "remote_mdtm": "20260817000000.000",
                        "publication_status": "PUBLISHED_NO_REPLACE",
                        "companion_published_path": volume["companion_path"],
                        "final_volume_published_path": volume["final_volume_path"],
                        "companion_identity": volume["companion_identity"],
                    }
                )
            flags = {
                "xml_normalization_performed": False,
                "a_b_mapping_performed": False,
                "citation_resolution_complete": False,
                "screening_authorized": False,
                "candidate_domain_claimed": False,
            }
            layout = {
                "target_counts": {
                    "remaining_a_multipart": 1,
                    "remaining_b_multipart": 1,
                },
                "packages": packages,
                "flags": flags,
            }
            publish = {
                "incoming_empty": True,
                "local_sha256_bound": 2,
                "remote_identity_frozen": 2,
                "records": records,
                "flags": flags,
            }

            manifest = build_membership_manifest(
                layout=layout,
                publish_evidence=publish,
                source_root=root,
                expected_counts={"A": 1, "B": 1, "total": 2},
                available_bytes=20,
                estimated_output_bytes=2,
                max_scratch_bytes=4,
                reserve_bytes=10,
            )

            self.assertEqual(manifest["target_counts"], {"A": 1, "B": 1, "total": 2})
            self.assertTrue(manifest["capacity_gate"]["passed"])
            self.assertEqual(len(manifest["packages"]), 2)
            self.assertTrue(all(row["source_identity_bound"] for row in manifest["packages"]))

            with self.assertRaisesRegex(ManifestError, "capacity gate"):
                build_membership_manifest(
                    layout=layout,
                    publish_evidence=publish,
                    source_root=root,
                    expected_counts={"A": 1, "B": 1, "total": 2},
                    available_bytes=5,
                    estimated_output_bytes=2,
                    max_scratch_bytes=4,
                    reserve_bytes=10,
                )

    def test_audit_preserves_pass_with_limitations_without_release_acceptance(self):
        receipts = [
            {
                "product": "A",
                "release_date": "20240126",
                "status": "COMPLETE",
                "source_identity_bound": True,
                "planned_xml_count": 3,
                "parse_pass_count": 3,
                "record_hold_count": 0,
            },
            {
                "product": "A",
                "release_date": "20240412",
                "status": "COMPLETE",
                "source_identity_bound": True,
                "planned_xml_count": 2,
                "parse_pass_count": 2,
                "record_hold_count": 0,
            },
            {
                "product": "A",
                "release_date": "20240419",
                "status": "HOLD",
                "source_identity_bound": True,
                "error": "synthetic archive hold",
            },
        ]

        run = build_run_manifest(
            receipts=receipts,
            membership_digest="a" * 64,
            expected_counts={"A": 3, "B": 0, "total": 3},
        )
        audit = build_release_audit(run)

        self.assertEqual(audit["status"], "PASS_WITH_LIMITATIONS")
        self.assertFalse(audit["processing_complete"])
        self.assertFalse(audit["release_accepted"])
        self.assertEqual(len(audit["holds"]), 1)

    def _package_row(self, root: Path, product: str, release_date: str) -> dict[str, object]:
        bundle = root / product / release_date
        bundle.mkdir(parents=True)
        final = bundle / f"{release_date}.zip"
        companion = bundle / f"{release_date}.z01"
        final.write_bytes(f"final-{product}-{release_date}".encode())
        companion.write_bytes(f"companion-{product}-{release_date}".encode())
        stat_result = companion.stat()
        final_stat = final.stat()
        return {
            "product": product,
            "release_date": release_date,
            "companion_volumes": [
                {
                    "basename": companion.name,
                    "remote_path": f"{product}/{release_date}/{companion.name}",
                    "remote_size": stat_result.st_size,
                    "remote_mdtm": "20260817000000.000",
                    "companion_path": str(companion),
                    "companion_identity": {
                        "device": stat_result.st_dev,
                        "inode": stat_result.st_ino,
                        "size": stat_result.st_size,
                        "mtime_ns": stat_result.st_mtime_ns,
                        "ctime_ns": stat_result.st_ctime_ns,
                        "blocks": getattr(stat_result, "st_blocks", 0),
                        "sha256": _sha256(companion),
                    },
                    "final_volume_path": str(final),
                    "final_volume_identity": {
                        "device": final_stat.st_dev,
                        "inode": final_stat.st_ino,
                        "size": final_stat.st_size,
                        "mtime_ns": final_stat.st_mtime_ns,
                        "ctime_ns": final_stat.st_ctime_ns,
                        "blocks": getattr(final_stat, "st_blocks", 0),
                    },
                }
            ],
        }


if __name__ == "__main__":
    unittest.main()
