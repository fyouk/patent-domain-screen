from __future__ import annotations

import io
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow.parquet as pq


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class CommunityCSVStreamTests(unittest.TestCase):
    def test_streams_required_columns_and_drops_embedded_header(self):
        try:
            from cn_single_pair.source import stream_csv_observations
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"community CSV stream feature is missing: {error}")

        content = (
            "专利类型,申请号,申请日,公开公告号,公开公告日,授权公告号,授权公告日,"
            "IPC分类号,IPC主分类号,专利名称,被引证次数,其他\n"
            "专利类型,申请号,申请日,公开公告号,公开公告日,授权公告号,授权公告日,"
            "IPC分类号,IPC主分类号,专利名称,被引证次数,其他\n"
            "发明授权,CN202010000001.0,2020-01-01,CN112345678B,2021-01-01,"
            "CN112345678B,2021-01-01,B22F9/08;C22C1/04,B22F9/08,测试一,2,\n"
            "实用新型,CN202020000002.0,2020-01-02,CN212345678U,2021-01-02,"
            "CN212345678U,2021-01-02,B22F9/08,B22F9/08,测试二,,\n"
        ).encode("utf-8")

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "observations.parquet"
            result = stream_csv_observations(
                io.BytesIO(content),
                output_path=output,
                source_partition="2025",
            )

            rows = pq.read_table(output).to_pylist()
            self.assertEqual(result.source_row_count, 3)
            self.assertEqual(result.embedded_header_count, 1)
            self.assertEqual(result.output_row_count, 2)
            self.assertEqual(rows[0]["source_record_id"], "2025:2")
            self.assertEqual(rows[0]["grant_publication_id"], "CN112345678B")
            self.assertEqual(rows[0]["forward_citation_count"], "2")
            self.assertNotIn("其他", rows[0])

    def test_accepts_mixed_missing_and_present_vendor_tail_column(self):
        from cn_single_pair.source import stream_csv_observations

        header = (
            "专利类型,申请号,申请日,公开公告号,公开公告日,授权公告号,授权公告日,"
            "IPC分类号,IPC主分类号,专利名称,被引证次数,\n"
        )
        row_without_tail = (
            "发明授权,CN202010000001.0,2020-01-01,CN112345678B,2021-01-01,"
            "CN112345678B,2021-01-01,B22F9/08;C22C1/04,B22F9/08,无尾列,2\n"
        )
        row_with_tail = (
            "发明授权,CN202010000002.0,2020-01-02,CN112345679B,2021-01-02,"
            "CN112345679B,2021-01-02,B22F9/08;C22C1/04,B22F9/08,有尾列,3,"
            "数据来自供应商\n"
        )

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "observations.parquet"
            try:
                result = stream_csv_observations(
                    io.BytesIO(
                        (header + row_without_tail + row_with_tail).encode()
                    ),
                    output_path=output,
                    source_partition="2010",
                )
            except Exception as error:  # converted to an intentional RED failure
                self.fail(f"mixed vendor-tail rows are unsupported: {error}")

            self.assertEqual(result.source_row_count, 2)
            self.assertEqual(result.output_row_count, 2)
            self.assertEqual(pq.read_table(output).num_rows, 2)


if __name__ == "__main__":
    unittest.main()
