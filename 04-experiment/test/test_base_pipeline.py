import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.full_pipeline import build_patent_clock, build_patent_ipc


class PatentClockPipelineTests(unittest.TestCase):
    def test_filters_universe_and_uses_earliest_valid_filing_without_fallback(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            patent_path = directory / "patent.parquet"
            application_path = directory / "application.parquet"
            output_path = directory / "patent_clock.parquet"
            database_path = directory / "work.duckdb"

            pq.write_table(
                pa.table(
                    {
                        "patent_id": ["P1", "P2", "P3", "P4", "P5", "P6"],
                        "patent_type": [
                            "utility",
                            "design",
                            "utility",
                            "utility",
                            "utility",
                            "utility",
                        ],
                        "patent_date": [
                            "2018-01-01",
                            "2018-01-01",
                            "2018-01-01",
                            None,
                            "2019-01-01",
                            "2020-01-01",
                        ],
                        "patent_title": ["one", "two", "three", "four", "five", "six"],
                        "wipo_kind": ["B2"] * 6,
                        "withdrawn": [0, 0, 1, 0, 0, 0],
                    }
                ),
                patent_path,
            )
            pq.write_table(
                pa.table(
                    {
                        "application_id": ["A0", "A1", "A2", "A3", "A5", "A6a", "A6b"],
                        "patent_id": ["P1", "P1", "P2", "P3", "P5", "P6", "P6"],
                        "filing_date": [
                            "1074-08-14",
                            "2015-01-02",
                            "2014-01-01",
                            "2013-01-01",
                            "bad-date",
                            "2017-01-01",
                            "2016-01-01",
                        ],
                    }
                ),
                application_path,
            )

            result = build_patent_clock(
                database_path=database_path,
                patent_parquet=patent_path,
                application_parquet=application_path,
                output_parquet=output_path,
                earliest_date=date(1790, 1, 1),
                snapshot_date=date(2024, 12, 31),
            )

            rows = pq.read_table(output_path).to_pylist()
            self.assertEqual([row["patent_id"] for row in rows], ["P1", "P6"])
            self.assertEqual(rows[0]["filing_date"], date(2015, 1, 2))
            self.assertEqual(rows[1]["filing_date"], date(2016, 1, 1))
            self.assertEqual(result.invalid_application_date_rows, 2)
            self.assertEqual(result.missing_valid_filing_patents, 1)
            self.assertEqual(result.output_patent_count, 2)


class PatentIPCPipelineTests(unittest.TestCase):
    def test_canonicalizes_deduplicates_and_limits_to_clock_universe(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            clock_path = directory / "clock.parquet"
            ipc_path = directory / "ipc.parquet"
            output_path = directory / "patent_ipc.parquet"
            database_path = directory / "work.duckdb"

            pq.write_table(
                pa.table(
                    {
                        "patent_id": ["P1", "P2"],
                        "filing_date": [
                            pa.scalar(date(2018, 1, 1)),
                            pa.scalar(date(2019, 1, 1)),
                        ],
                        "patent_date": [
                            pa.scalar(date(2020, 1, 1)),
                            pa.scalar(date(2021, 1, 1)),
                        ],
                        "patent_title": ["one", "two"],
                        "wipo_kind": ["B2", "B2"],
                    }
                ),
                clock_path,
            )
            pq.write_table(
                pa.table(
                    {
                        "patent_id": [
                            "P1",
                            "P1",
                            "P1",
                            "P2",
                            "P1",
                            "P2",
                            "P2",
                            "P3",
                        ],
                        "section": ["g", "G", "Y", "H", "G", "G", "G", "A"],
                        "ipc_class": ["6", "06", "02", "3", "06", "00", "06", "01"],
                        "subclass": ["n", "N", "E", "m", None, "N", "N", "K"],
                        "main_group": ["020", "20", "10", "007", "20", "20", None, "67"],
                        "classification_value": ["I", "N", "I", "I", "I", "I", "I", "I"],
                        "classification_level": [None, "A", None, None, None, None, None, None],
                        "action_date": [None] * 8,
                        "ipc_version_indicator": [None] * 8,
                    }
                ),
                ipc_path,
            )

            result = build_patent_ipc(
                database_path=database_path,
                ipc_parquet=ipc_path,
                patent_clock_parquet=clock_path,
                output_parquet=output_path,
            )

            rows = pq.read_table(output_path).to_pylist()
            self.assertEqual(
                [(row["patent_id"], row["ipc_main_group"]) for row in rows],
                [("P1", "G06N20"), ("P2", "H03M7")],
            )
            self.assertTrue(rows[0]["has_inventive"])
            self.assertTrue(rows[0]["has_additional"])
            self.assertEqual(result.invalid_universe_ipc_rows, 4)
            self.assertEqual(result.duplicate_valid_rows_removed, 1)
            self.assertEqual(result.output_rows, 2)


if __name__ == "__main__":
    unittest.main()
