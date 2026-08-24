from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import pyarrow.parquet as pq

CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))

from cnipa_normalization_portable.xml_adapter import (  # noqa: E402
    XmlAdapterError,
    normalize_nested_archive,
)


class PortableXmlAdapterTests(unittest.TestCase):
    def test_normalizes_valid_and_held_xml_into_four_tables_with_bound_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = self._write_nested_archive(root / "20240126.zip")
            output = root / "normalized"

            receipt = normalize_nested_archive(
                source,
                output,
                product="A",
                package_date="20240126",
                expected_xml_count=2,
            )

            self.assertEqual(receipt["status"], "PASS_WITH_HOLDS")
            self.assertTrue(receipt["source_identity_bound"])
            self.assertFalse(receipt["release_accepted"])
            self.assertFalse(receipt["candidate_domain_claimed"])
            self.assertEqual(receipt["planned_xml_count"], 2)
            self.assertEqual(receipt["parse_pass_count"], 1)
            self.assertEqual(receipt["record_hold_count"], 1)
            self.assertEqual(
                pq.read_table(output / "documents.parquet").num_rows,
                1,
            )
            self.assertEqual(
                pq.read_table(output / "ipc_observations.parquet").num_rows,
                1,
            )
            self.assertEqual(
                pq.read_table(output / "record_status.parquet").num_rows,
                2,
            )
            self.assertEqual(
                pq.read_table(output / "citation_observations.parquet").num_rows,
                1,
            )
            self.assertEqual(
                json.loads((output / "normalization-receipt.json").read_text())["status"],
                "PASS_WITH_HOLDS",
            )

    def test_refuses_to_overwrite_published_tables(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = self._write_nested_archive(root / "20240126.zip")
            output = root / "normalized"
            normalize_nested_archive(
                source,
                output,
                product="A",
                package_date="20240126",
                expected_xml_count=2,
            )
            sentinel = (output / "documents.parquet").read_bytes()

            with self.assertRaises(FileExistsError):
                normalize_nested_archive(
                    source,
                    output,
                    product="A",
                    package_date="20240126",
                    expected_xml_count=2,
                )

            self.assertEqual((output / "documents.parquet").read_bytes(), sentinel)

    def test_rejects_xml_count_mismatch_before_writing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = self._write_nested_archive(root / "20240126.zip")
            output = root / "normalized"

            with self.assertRaisesRegex(XmlAdapterError, "XML count"):
                normalize_nested_archive(
                    source,
                    output,
                    product="A",
                    package_date="20240126",
                    expected_xml_count=3,
                )
            self.assertFalse(output.exists())

    def _write_nested_archive(self, outer_path: Path) -> Path:
        nested = io.BytesIO()
        with zipfile.ZipFile(nested, "w", zipfile.ZIP_DEFLATED) as shard:
            shard.writestr(
                "valid.xml",
                """<document source_record_id="R1" publication_id="CN123456789A"
application_id="APP1" publication_date="2024-01-01" filing_date="2023-01-01"
legal_type="invention" title="Synthetic document">
  <ipc main_group="A01K1" version_date="2024-01-01" role="MAIN" />
  <citation country="CN" document_number="123456789" kind="B" />
</document>""".encode(),
            )
            shard.writestr("held.xml", b"<document source_record_id='R2'>")
        with zipfile.ZipFile(outer_path, "w", zipfile.ZIP_DEFLATED) as outer:
            outer.writestr("20240126-shard.zip", nested.getvalue())
        return outer_path


if __name__ == "__main__":
    unittest.main()
