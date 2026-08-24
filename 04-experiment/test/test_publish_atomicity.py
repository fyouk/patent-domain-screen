import sys
import tempfile
import unittest
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.full_pipeline import _copy_parquet_set


class MultiOutputPublishTests(unittest.TestCase):
    def test_query_failure_keeps_every_previous_output_unchanged(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            first = directory / "first.parquet"
            second = directory / "second.parquet"
            pq.write_table(pa.table({"value": [1]}), first)
            pq.write_table(pa.table({"value": [2]}), second)
            before = (first.read_bytes(), second.read_bytes())

            con = duckdb.connect()
            try:
                with self.assertRaises(duckdb.Error):
                    _copy_parquet_set(
                        con,
                        (
                            ("SELECT 10 AS value", first),
                            ("SELECT * FROM table_that_does_not_exist", second),
                        ),
                    )
            finally:
                con.close()

            self.assertEqual((first.read_bytes(), second.read_bytes()), before)
            self.assertEqual(list(directory.glob(".*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
