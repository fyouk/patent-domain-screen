# ruff: noqa: I001

import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq

import recency_test_bootstrap  # noqa: F401
from recency_domain import ipc_detail
from recency_domain.ipc_detail import (
    IPC_DETAIL_COLUMNS,
    stream_candidate_ipc_detail,
    validate_candidate_ipc_detail,
)
from recency_domain.ipc_symbols import (
    canonical_full_symbol,
    canonical_main_group,
    rollup_component_role,
)


class IpcDetailExtractionTests(unittest.TestCase):
    def test_canonicalizes_full_symbol_and_keeps_unknown_distinct_from_n(self):
        self.assertEqual(canonical_main_group("A", "1", "B", "1"), "A01B1")
        self.assertEqual(
            canonical_full_symbol("A", "1", "B", "1", "2"),
            "A01B0001000002",
        )
        role = rollup_component_role(
            [
                {
                    "classification_value": "I",
                    "classification_status": "B",
                    "classification_data_source": "H",
                    "full_symbol": "A01B0001000002",
                },
                {
                    "classification_value": None,
                    "classification_status": None,
                    "classification_data_source": None,
                    "full_symbol": "A01B0001000004",
                },
            ]
        )
        self.assertEqual(role.role, "I_WITH_UNKNOWN")
        self.assertTrue(role.has_strong_basic_human_inventive)
        self.assertTrue(role.has_unknown)
        self.assertFalse(role.has_non_inventive)

        invalid_exact_symbol = rollup_component_role(
            [
                {
                    "classification_value": "I",
                    "classification_status": "B",
                    "classification_data_source": "H",
                    "full_symbol": "A01B0001000002",
                },
                {
                    "classification_value": "I",
                    "classification_status": "B",
                    "classification_data_source": "H",
                    "full_symbol": None,
                },
            ]
        )
        self.assertEqual(invalid_exact_symbol.exact_symbol_count, 1)

    def test_preserves_full_symbol_and_st8_audit_fields_for_candidates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_zip = root / "ipc.zip"
            membership = root / "membership.parquet"
            output = root / "detail.parquet"
            pq.write_table(pa.table({"patent_id": ["keep"]}), membership)
            rows = [
                [
                    "keep",
                    "1",
                    "A",
                    "A",
                    "01",
                    "B",
                    "1",
                    "02",
                    "I",
                    "B",
                    "H",
                    "2023-01-03",
                    "20230101",
                ],
                [
                    "drop",
                    "1",
                    "A",
                    "C",
                    "02",
                    "D",
                    "3",
                    "04",
                    "N",
                    "B",
                    "H",
                    "2023-01-03",
                    "20230101",
                ],
            ]
            body = "\t".join(IPC_DETAIL_COLUMNS) + "\n"
            body += "\n".join("\t".join(row) for row in rows) + "\n"
            with zipfile.ZipFile(source_zip, "w") as archive:
                archive.writestr("ipc.tsv", body)

            result = stream_candidate_ipc_detail(
                zip_path=source_zip,
                zip_member="ipc.tsv",
                membership_path=membership,
                output_path=output,
                block_size=128,
            )

            self.assertEqual(result.source_row_count, 2)
            self.assertEqual(result.candidate_row_count, 1)
            selected = pq.read_table(output).to_pylist()[0]
            self.assertEqual(selected["subgroup"], "02")
            self.assertEqual(selected["classification_status"], "B")
            self.assertEqual(selected["classification_data_source"], "H")
            self.assertEqual(selected["ipc_sequence"], "1")
            self.assertEqual(
                validate_candidate_ipc_detail(
                    zip_path=source_zip,
                    zip_member="ipc.tsv",
                    membership_path=membership,
                    output_path=output,
                    block_size=128,
                ),
                [],
            )

            pq.write_table(pq.read_table(output).slice(0, 0), output)
            self.assertEqual(
                validate_candidate_ipc_detail(
                    zip_path=source_zip,
                    zip_member="ipc.tsv",
                    membership_path=membership,
                    output_path=output,
                    block_size=128,
                ),
                ["IPC_DETAIL_OUTPUT_MISMATCH"],
            )

    def test_header_must_match_complete_v02_contract(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_zip = root / "ipc.zip"
            membership = root / "membership.parquet"
            pq.write_table(pa.table({"patent_id": ["keep"]}), membership)
            with zipfile.ZipFile(source_zip, "w") as archive:
                archive.writestr("ipc.tsv", "patent_id\tsection\nkeep\tA\n")
            with self.assertRaises(ValueError):
                stream_candidate_ipc_detail(
                    zip_path=source_zip,
                    zip_member="ipc.tsv",
                    membership_path=membership,
                    output_path=root / "detail.parquet",
                )

    def test_publish_race_does_not_overwrite_concurrent_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_zip = root / "ipc.zip"
            membership = root / "membership.parquet"
            output = root / "detail.parquet"
            pq.write_table(pa.table({"patent_id": ["keep"]}), membership)
            row = [
                "keep",
                "1",
                "A",
                "A",
                "01",
                "B",
                "1",
                "02",
                "I",
                "B",
                "H",
                "2023-01-03",
                "20230101",
            ]
            body = "\t".join(IPC_DETAIL_COLUMNS) + "\n" + "\t".join(row) + "\n"
            with zipfile.ZipFile(source_zip, "w") as archive:
                archive.writestr("ipc.tsv", body)

            real_link = os.link

            def raced_link(source, target, *, follow_symlinks=False):
                Path(target).write_bytes(b"concurrent-output")
                return real_link(source, target, follow_symlinks=follow_symlinks)

            with (
                mock.patch.object(ipc_detail.os, "link", side_effect=raced_link),
                self.assertRaises(FileExistsError),
            ):
                stream_candidate_ipc_detail(
                    zip_path=source_zip,
                    zip_member="ipc.tsv",
                    membership_path=membership,
                    output_path=output,
                    block_size=128,
                )
            self.assertEqual(output.read_bytes(), b"concurrent-output")


if __name__ == "__main__":
    unittest.main()
