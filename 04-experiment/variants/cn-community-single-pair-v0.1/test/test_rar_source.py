from __future__ import annotations

import sys
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class RARInventoryTests(unittest.TestCase):
    def test_requires_exactly_one_csv_for_every_year(self):
        try:
            from cn_single_pair.rar_source import parse_year_members
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"RAR inventory feature is missing: {error}")

        names = [
            f"分年份保存数据/中国全量专利数据库{year}年.csv"
            for year in range(1985, 2026)
        ]
        names.append("分年份保存数据")

        result = parse_year_members(names)

        self.assertEqual(tuple(result), tuple(range(1985, 2026)))
        self.assertTrue(result[1985].endswith("1985年.csv"))
        self.assertTrue(result[2025].endswith("2025年.csv"))

    def test_same_size_changed_source_cannot_resume(self):
        try:
            from cn_single_pair.rar_source import validate_source_file_identity
        except ImportError as error:
            self.fail(f"source identity resume validation is missing: {error}")

        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source.rar"
            source.write_bytes(b"abcd")
            stat = source.stat()
            manifest = {
                "archive_path": str(source.resolve()),
                "archive_bytes": stat.st_size,
                "archive_mtime_ns": stat.st_mtime_ns,
                "archive_sha256": hashlib.sha256(b"abcd").hexdigest(),
            }
            source.write_bytes(b"wxyz")
            os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))

            with self.assertRaisesRegex(ValueError, "SHA-256 drift"):
                validate_source_file_identity(source, manifest)

    def test_normalization_revalidates_source_after_year_workers(self):
        from cn_single_pair.rar_source import (
            YearNormalizationResult,
            normalize_archive_years,
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.rar"
            tool = root / "archive-tool"
            runtime = root / "runtime"
            runtime.mkdir()
            source.write_bytes(b"abcd")
            tool.write_text("tool", encoding="utf-8")
            stat = source.stat()
            members = {
                year: f"data/{year}年.csv" for year in range(1985, 2026)
            }
            manifest = {
                "archive_path": str(source.resolve()),
                "archive_bytes": stat.st_size,
                "archive_mtime_ns": stat.st_mtime_ns,
                "archive_sha256": hashlib.sha256(b"abcd").hexdigest(),
                "archive_tool": str(tool.resolve()),
                "archive_tool_version": "tool-v1",
                "year_members": {
                    str(year): member for year, member in members.items()
                },
            }
            (runtime / "source-manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )

            def fake_normalize_one_year(**kwargs):
                if kwargs["year"] == 1985:
                    source.write_bytes(b"wxyz")
                    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                return YearNormalizationResult(
                    schema_version="cn-community-single-pair-v0.1/year-1",
                    year=kwargs["year"],
                    member_name=kwargs["member_name"],
                    archive_sha256=kwargs["archive_sha256"],
                    archive_bytes=kwargs["archive_bytes"],
                    source_row_count=1,
                    embedded_header_count=0,
                    output_row_count=1,
                    output_bytes=1,
                    output_sha256="0" * 64,
                    output_path=str(runtime / f"{kwargs['year']}.parquet"),
                    status="PASS",
                )

            with (
                patch(
                    "cn_single_pair.rar_source.list_archive_members",
                    return_value=members,
                ),
                patch(
                    "cn_single_pair.rar_source._normalize_one_year",
                    side_effect=fake_normalize_one_year,
                ),
                patch(
                    "cn_single_pair.rar_source.archive_tool_version",
                    return_value="tool-v1",
                ),
                self.assertRaisesRegex(ValueError, "SHA-256 drift"),
            ):
                normalize_archive_years(
                    archive=source,
                    archive_tool=tool,
                    runtime_root=runtime,
                    workers=1,
                    resume=True,
                )

            poison = runtime / "normalization-source-drift.json"
            self.assertTrue(poison.is_file())
            self.assertEqual(
                json.loads(poison.read_text(encoding="utf-8"))["status"],
                "BLOCKED_SOURCE_DRIFT",
            )

            source.write_bytes(b"abcd")
            os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            with (
                patch(
                    "cn_single_pair.rar_source.list_archive_members",
                    return_value=members,
                ) as inventory,
                patch(
                    "cn_single_pair.rar_source._normalize_one_year",
                    side_effect=fake_normalize_one_year,
                ) as year_worker,
                patch(
                    "cn_single_pair.rar_source.archive_tool_version",
                    return_value="tool-v1",
                ),
                self.assertRaisesRegex(RuntimeError, "poisoned"),
            ):
                normalize_archive_years(
                    archive=source,
                    archive_tool=tool,
                    runtime_root=runtime,
                    workers=1,
                    resume=True,
                )
            inventory.assert_not_called()
            year_worker.assert_not_called()

    def test_worker_failure_still_poison_on_source_drift(self):
        from cn_single_pair.rar_source import (
            YearNormalizationResult,
            normalize_archive_years,
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.rar"
            tool = root / "archive-tool"
            runtime = root / "runtime"
            runtime.mkdir()
            source.write_bytes(b"abcd")
            tool.write_text("tool", encoding="utf-8")
            stat = source.stat()
            members = {
                year: f"data/{year}年.csv" for year in range(1985, 2026)
            }
            manifest = {
                "archive_path": str(source.resolve()),
                "archive_bytes": stat.st_size,
                "archive_mtime_ns": stat.st_mtime_ns,
                "archive_sha256": hashlib.sha256(b"abcd").hexdigest(),
                "archive_tool": str(tool.resolve()),
                "archive_tool_version": "tool-v1",
                "year_members": {
                    str(year): member for year, member in members.items()
                },
            }
            (runtime / "source-manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )

            def failing_worker(**kwargs):
                if kwargs["year"] == 1985:
                    source.write_bytes(b"wxyz")
                    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                if kwargs["year"] == 1986:
                    raise RuntimeError("injected year worker failure")
                return YearNormalizationResult(
                    schema_version="cn-community-single-pair-v0.1/year-1",
                    year=kwargs["year"],
                    member_name=kwargs["member_name"],
                    archive_sha256=kwargs["archive_sha256"],
                    archive_bytes=kwargs["archive_bytes"],
                    source_row_count=1,
                    embedded_header_count=0,
                    output_row_count=1,
                    output_bytes=1,
                    output_sha256="0" * 64,
                    output_path=str(runtime / f"{kwargs['year']}.parquet"),
                    status="PASS",
                )

            with (
                patch(
                    "cn_single_pair.rar_source.list_archive_members",
                    return_value=members,
                ),
                patch(
                    "cn_single_pair.rar_source._normalize_one_year",
                    side_effect=failing_worker,
                ),
                patch(
                    "cn_single_pair.rar_source.archive_tool_version",
                    return_value="tool-v1",
                ),
                self.assertRaisesRegex(ValueError, "SHA-256 drift"),
            ):
                normalize_archive_years(
                    archive=source,
                    archive_tool=tool,
                    runtime_root=runtime,
                    workers=1,
                    resume=True,
                )

            poison = runtime / "normalization-source-drift.json"
            self.assertTrue(poison.is_file())
            self.assertEqual(
                json.loads(poison.read_text(encoding="utf-8"))["status"],
                "BLOCKED_SOURCE_DRIFT",
            )


if __name__ == "__main__":
    unittest.main()
