import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import recency_test_bootstrap  # noqa: F401
from recency_domain.wipo_sources import (
    ACCESSED_ON,
    TARGET_EDITION,
    WIPO_SOURCE_SPECS,
    WipoSourceSpec,
    validate_wipo_source_bundle,
)


def md5(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class WipoSourceBundleTests(unittest.TestCase):
    def test_frozen_2024_01_contract_has_exact_members_and_member_md5s(self):
        self.assertEqual(TARGET_EDITION, "2024.01")
        self.assertEqual(ACCESSED_ON, "2026-08-09")
        self.assertEqual(
            [
                (
                    spec.source_id,
                    spec.member,
                    spec.expected_md5,
                )
                for spec in WIPO_SOURCE_SPECS
            ],
            [
                (
                    "scheme_en",
                    "EN_ipc_scheme_20240101.xml",
                    "1d3693542e205debe423e3892cbee0b3",
                ),
                (
                    "concordance",
                    "ipc_concordancelist_20240101.xml",
                    "78d5ad340b5fa42639dd8ca0f164e6d4",
                ),
                (
                    "warnings_en",
                    "EN_ipc_warnings_20240101.xml",
                    "7b299434a854ec95300ef4a054c03085",
                ),
                (
                    "validity",
                    "ipcr_validity_20240101_core_2024.xml",
                    "d215098be46b3dff3ee134c9311aa3f3",
                ),
            ],
        )

    def test_valid_bundle_returns_stable_empty_issues_and_serializable_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            specs = self._write_bundle(root)

            issues, receipt = validate_wipo_source_bundle(
                project_root=root,
                specs=specs,
            )

            self.assertEqual(issues, [])
            self.assertEqual(receipt["status"], "PASS")
            self.assertEqual(receipt["target_edition"], "2024.01")
            self.assertEqual(receipt["issues"], [])
            self.assertEqual(
                [source["source_id"] for source in receipt["sources"]],
                [spec.source_id for spec in specs],
            )
            first = receipt["sources"][0]
            first_path = root / specs[0].local_relative_path
            self.assertEqual(first["local_relative_path"], "sources/scheme.zip")
            self.assertEqual(first["member"], "scheme.xml")
            self.assertEqual(first["expected_md5"], specs[0].expected_md5)
            self.assertEqual(first["actual_md5"], specs[0].expected_md5)
            self.assertEqual(first["zip_sha256"], sha256(first_path))
            self.assertEqual(first["bytes"], first_path.stat().st_size)
            self.assertEqual(first["source_url"], specs[0].source_url)
            self.assertEqual(first["accessed_on"], "2026-08-09")
            self.assertTrue(
                all(
                    source["accessed_on"] == ACCESSED_ON
                    for source in receipt["sources"]
                )
            )
            json.dumps(receipt, sort_keys=True)

    def test_wrong_member_content_reports_md5_mismatch_with_actual_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            specs = list(self._write_bundle(root))
            wrong = b"wrong scheme bytes"
            archive_path = root / specs[0].local_relative_path
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(specs[0].member, wrong)

            issues, receipt = validate_wipo_source_bundle(
                project_root=root,
                specs=tuple(specs),
            )

            self.assertEqual(
                issues,
                ["WIPO_SOURCE_MEMBER_MD5_MISMATCH:scheme_en"],
            )
            self.assertEqual(receipt["status"], "FAIL")
            self.assertEqual(receipt["issues"], issues)
            self.assertEqual(receipt["sources"][0]["actual_md5"], md5(wrong))

    def test_similarly_named_member_does_not_satisfy_exact_member_contract(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            specs = list(self._write_bundle(root))
            archive_path = root / specs[2].local_relative_path
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(f"{specs[2].member}.backup", b"warnings")

            issues, receipt = validate_wipo_source_bundle(
                project_root=root,
                specs=tuple(specs),
            )

            self.assertEqual(
                issues,
                ["WIPO_SOURCE_MEMBER_MISSING:warnings_en"],
            )
            self.assertEqual(receipt["sources"][2]["actual_md5"], None)
            self.assertEqual(
                receipt["sources"][2]["member"],
                specs[2].member,
            )

    def _write_bundle(self, root: Path) -> tuple[WipoSourceSpec, ...]:
        source_rows = (
            ("scheme_en", "scheme.zip", "scheme.xml", b"scheme"),
            ("concordance", "concordance.zip", "concordance.xml", b"rcl"),
            ("warnings_en", "warnings.zip", "warnings.xml", b"warnings"),
            ("validity", "validity.zip", "validity.xml", b"validity"),
        )
        specs = []
        for source_id, filename, member, content in source_rows:
            relative = f"sources/{filename}"
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(member, content)
            specs.append(
                WipoSourceSpec(
                    source_id=source_id,
                    local_relative_path=relative,
                    member=member,
                    expected_md5=md5(content),
                    source_url=f"https://example.invalid/{filename}",
                )
            )
        return tuple(specs)


if __name__ == "__main__":
    unittest.main()
