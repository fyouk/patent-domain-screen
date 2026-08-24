# ruff: noqa: I001

import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import pyarrow.parquet as pq

import recency_test_bootstrap  # noqa: F401
from recency_domain import grant_clock
from recency_domain.grant_clock import (
    PATENT_SOURCE_COLUMNS,
    build_all_grant_clock,
    validate_all_grant_clock,
)


class AllGrantClockTests(unittest.TestCase):
    def test_keeps_all_patent_types_for_external_citing_grant_dates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "patents.zip"
            output = root / "clock.parquet"
            header = "\t".join(PATENT_SOURCE_COLUMNS)
            rows = [
                "u1\tutility\t2024-01-02\tUtility\tB2\t1\t0\tu.xml",
                "d1\tdesign\t2024-02-03\tDesign\tS1\t1\t0\td.xml",
                "bad\tplant\tbad-date\tPlant\tP2\t1\t0\tp.xml",
            ]
            with zipfile.ZipFile(archive, "w") as zipped:
                zipped.writestr("g_patent.tsv", header + "\n" + "\n".join(rows) + "\n")

            result = build_all_grant_clock(
                zip_path=archive,
                zip_member="g_patent.tsv",
                output_path=output,
                block_size=128,
            )

            self.assertEqual(result.source_row_count, 3)
            self.assertEqual(result.valid_grant_date_count, 2)
            self.assertEqual(result.invalid_or_missing_grant_date_count, 1)
            observed = {
                row["patent_id"]: row["patent_date"]
                for row in pq.read_table(output).to_pylist()
            }
            self.assertIsNotNone(observed["u1"])
            self.assertIsNotNone(observed["d1"])
            self.assertIsNone(observed["bad"])
            self.assertEqual(
                validate_all_grant_clock(
                    zip_path=archive,
                    zip_member="g_patent.tsv",
                    output_path=output,
                    block_size=128,
                ),
                [],
            )
            pq.write_table(pq.read_table(output).slice(0, 1), output)
            self.assertEqual(
                validate_all_grant_clock(
                    zip_path=archive,
                    zip_member="g_patent.tsv",
                    output_path=output,
                    block_size=128,
                ),
                ["GRANT_CLOCK_OUTPUT_MISMATCH"],
            )
            output.unlink()
            self.assertEqual(
                validate_all_grant_clock(
                    zip_path=archive,
                    zip_member="g_patent.tsv",
                    output_path=output,
                    block_size=128,
                ),
                ["GRANT_CLOCK_REQUIRED_INPUT_MISSING"],
            )

    def test_rejects_non_exact_source_header(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "patents.zip"
            with zipfile.ZipFile(archive, "w") as zipped:
                zipped.writestr("g_patent.tsv", "patent_id\tpatent_date\n")
            with self.assertRaises(ValueError):
                build_all_grant_clock(
                    zip_path=archive,
                    zip_member="g_patent.tsv",
                    output_path=root / "clock.parquet",
                )

    def test_publish_race_does_not_overwrite_concurrent_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "patents.zip"
            output = root / "clock.parquet"
            header = "\t".join(PATENT_SOURCE_COLUMNS)
            row = "u1\tutility\t2024-01-02\tUtility\tB2\t1\t0\tu.xml"
            with zipfile.ZipFile(archive, "w") as zipped:
                zipped.writestr("g_patent.tsv", f"{header}\n{row}\n")

            real_link = os.link

            def raced_link(source, target, *, follow_symlinks=False):
                Path(target).write_bytes(b"concurrent-output")
                return real_link(source, target, follow_symlinks=follow_symlinks)

            with (
                mock.patch.object(grant_clock.os, "link", side_effect=raced_link),
                self.assertRaises(FileExistsError),
            ):
                build_all_grant_clock(
                    zip_path=archive,
                    zip_member="g_patent.tsv",
                    output_path=output,
                    block_size=128,
                )
            self.assertEqual(output.read_bytes(), b"concurrent-output")


if __name__ == "__main__":
    unittest.main()
