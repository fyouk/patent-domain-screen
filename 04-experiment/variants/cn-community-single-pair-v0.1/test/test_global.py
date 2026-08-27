from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class GlobalNormalizationTests(unittest.TestCase):
    def test_builds_unique_grant_clock_and_best_stage_ipc(self):
        try:
            from cn_single_pair.global_tables import build_global_tables
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"global normalization feature is missing: {error}")

        observations = [
            {
                "source_record_id": "2021:1",
                "source_partition": "2021",
                "patent_type": "发明授权",
                "application_id": "CN202010000001.0",
                "filing_date": "2020-01-01",
                "publication_id": "CN112345678B",
                "publication_date": "2021-01-01",
                "grant_publication_id": "CN112345678B",
                "grant_publication_date": "2021-01-01",
                "ipc_symbols": "B22F9/08;C22C1/04",
                "primary_ipc_symbol": "B22F9/08",
                "title": "B-stage title",
                "forward_citation_count": None,
            },
            {
                "source_record_id": "2021:2",
                "source_partition": "2021",
                "patent_type": "发明申请",
                "application_id": "CN202010000001.0",
                "filing_date": "2020-01-01",
                "publication_id": "CN112345678B",
                "publication_date": "2021-01-01",
                "grant_publication_id": "CN112345678B",
                "grant_publication_date": "2021-01-01",
                "ipc_symbols": "B22F9/08;C22C1/04",
                "primary_ipc_symbol": "B22F9/08",
                "title": "duplicate B-stage title",
                "forward_citation_count": "2",
            },
            {
                "source_record_id": "2020:1",
                "source_partition": "2020",
                "patent_type": "发明申请",
                "application_id": "CN202010000001.0",
                "filing_date": "2020-01-01",
                "publication_id": "CN110000001A",
                "publication_date": "2020-07-01",
                "grant_publication_id": "CN112345678B",
                "grant_publication_date": "2021-01-01",
                "ipc_symbols": "A01B1/00;B22F9/08",
                "primary_ipc_symbol": "A01B1/00",
                "title": "A-stage title",
                "forward_citation_count": "1",
            },
            {
                "source_record_id": "2021:3",
                "source_partition": "2021",
                "patent_type": "实用新型",
                "application_id": "CN202020000003.0",
                "filing_date": "2020-01-03",
                "publication_id": "CN212345678U",
                "publication_date": "2021-01-03",
                "grant_publication_id": "CN212345678U",
                "grant_publication_date": "2021-01-03",
                "ipc_symbols": "B22F9/08;C22C1/04",
                "primary_ipc_symbol": "B22F9/08",
                "title": "utility",
                "forward_citation_count": "9",
            },
            {
                "source_record_id": "2021:4",
                "source_partition": "2021",
                "patent_type": "发明授权",
                "application_id": "CN201910000004.0",
                "filing_date": "2019-01-01",
                "publication_id": "CN112345680B",
                "publication_date": "2021-01-04",
                "grant_publication_id": "CN112345680B",
                "grant_publication_date": "2021-01-04",
                "ipc_symbols": "B22F9/08;C22C1/04",
                "primary_ipc_symbol": "B22F9/08",
                "title": "filing conflict one",
                "forward_citation_count": None,
            },
            {
                "source_record_id": "2021:5",
                "source_partition": "2021",
                "patent_type": "发明授权",
                "application_id": "CN201910000004.0",
                "filing_date": "2020-01-01",
                "publication_id": "CN112345680B",
                "publication_date": "2021-01-04",
                "grant_publication_id": "CN112345680B",
                "grant_publication_date": "2021-01-04",
                "ipc_symbols": "B22F9/08;C22C1/04",
                "primary_ipc_symbol": "B22F9/08",
                "title": "filing conflict two",
                "forward_citation_count": None,
            },
            {
                "source_record_id": "2021:6",
                "source_partition": "2021",
                "patent_type": "发明授权",
                "application_id": "CN201910000006.0",
                "filing_date": "2019-01-06",
                "publication_id": "CN112345681B",
                "publication_date": "2021-01-06",
                "grant_publication_id": "CN112345681B",
                "grant_publication_date": "2021-01-06",
                "ipc_symbols": "B22F9/08",
                "primary_ipc_symbol": "B22F9/08",
                "title": "invalid citation",
                "forward_citation_count": "-1",
            },
            {
                "source_record_id": "2021:7",
                "source_partition": "2021",
                "patent_type": "发明授权",
                "application_id": "CN201910000007.0",
                "filing_date": "2019-01-07",
                "publication_id": "CN112345682B",
                "publication_date": "2021-01-07",
                "grant_publication_id": "CN112345682B",
                "grant_publication_date": "2021-01-07",
                "ipc_symbols": "B22F9/08",
                "primary_ipc_symbol": "B22F9/08",
                "title": "decimal-form integer citation",
                "forward_citation_count": "2.0",
            },
        ]

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "observations.parquet"
            output = root / "global"
            pq.write_table(pa.Table.from_pylist(observations), source)

            result = build_global_tables(
                observation_paths=(source,), output_root=output
            )

            grants = pq.read_table(output / "canonical-grants.parquet").to_pylist()
            ipc = pq.read_table(output / "patent-ipc.parquet").to_pylist()
            self.assertEqual(result.canonical_grant_count, 3)
            self.assertEqual(len(grants), 3)
            grants_by_id = {row["patent_id"]: row for row in grants}
            self.assertEqual(
                grants_by_id["CN112345678B"]["forward_citation_count"], 2
            )
            self.assertEqual(grants_by_id["CN112345678B"]["source_row_count"], 3)
            self.assertIsNone(
                grants_by_id["CN112345681B"]["forward_citation_count"]
            )
            self.assertEqual(
                grants_by_id["CN112345682B"]["forward_citation_count"], 2
            )
            self.assertEqual(
                {row["ipc_main_group"] for row in ipc}, {"B22F9", "C22C1"}
            )
            self.assertEqual(result.patent_ipc_count, 4)
            self.assertEqual(result.held_identity_group_count, 1)
            self.assertEqual(result.invalid_citation_observation_count, 1)


if __name__ == "__main__":
    unittest.main()
