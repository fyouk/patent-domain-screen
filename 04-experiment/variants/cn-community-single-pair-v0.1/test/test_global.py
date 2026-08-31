from __future__ import annotations

from dataclasses import asdict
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
            primary_ipc = pq.read_table(
                output / "patent-primary-ipc.parquet"
            ).to_pylist()
            audit = pq.read_table(
                output / "global-audit-metrics.parquet"
            ).to_pylist()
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
            self.assertEqual(
                {
                    (row["patent_id"], row["primary_ipc_main_group"])
                    for row in primary_ipc
                },
                {
                    ("CN112345678B", "B22F9"),
                    ("CN112345681B", "B22F9"),
                    ("CN112345682B", "B22F9"),
                },
            )
            self.assertEqual(result.patent_ipc_count, 4)
            self.assertEqual(result.primary_ipc_count, 3)
            self.assertEqual(result.held_primary_ipc_count, 0)
            self.assertEqual(result.held_identity_group_count, 1)
            self.assertEqual(result.invalid_citation_observation_count, 1)
            self.assertEqual(audit, [asdict(result)])

    def test_holds_missing_or_ambiguous_primary_ipc_without_full_ipc_fallback(self):
        from cn_single_pair.global_tables import build_global_tables

        common = {
            "source_partition": "2022",
            "patent_type": "发明授权",
            "filing_date": "2021-01-01",
            "publication_date": "2022-01-01",
            "grant_publication_date": "2022-01-01",
            "ipc_symbols": "A01B1/00;C22C1/04",
            "title": "primary hold",
            "forward_citation_count": None,
        }
        observations = [
            {
                **common,
                "source_record_id": "2022:1",
                "application_id": "CN202110000001.0",
                "publication_id": "CN114000001B",
                "grant_publication_id": "CN114000001B",
                "primary_ipc_symbol": None,
            },
            {
                **common,
                "source_record_id": "2022:2",
                "application_id": "CN202110000002.0",
                "publication_id": "CN114000002B",
                "grant_publication_id": "CN114000002B",
                "primary_ipc_symbol": "A01B1/00;C22C1/04",
            },
            {
                **common,
                "source_record_id": "2022:3",
                "application_id": "CN202110000003.0",
                "publication_id": "CN114000003B",
                "grant_publication_id": "CN114000003B",
                "primary_ipc_symbol": "NOT-IPC",
            },
            {
                **common,
                "source_record_id": "2022:4",
                "application_id": "CN202110000004.0",
                "publication_id": "CN114000004B",
                "grant_publication_id": "CN114000004B",
                "primary_ipc_symbol": "A01B0/00",
            },
            {
                **common,
                "source_record_id": "2022:5",
                "application_id": "CN202110000005.0",
                "publication_id": "CN114000005B",
                "grant_publication_id": "CN114000005B",
                "primary_ipc_symbol": "A00B1/00",
            },
            {
                **common,
                "source_record_id": "2022:6",
                "application_id": "CN202110000006.0",
                "publication_id": "CN114000006B",
                "grant_publication_id": "CN114000006B",
                "primary_ipc_symbol": "A01B10000/00",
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

            self.assertEqual(
                pq.read_table(output / "patent-primary-ipc.parquet").num_rows,
                0,
            )
            conflicts = {
                row["patent_id"]: row["primary_ipc_status"]
                for row in pq.read_table(
                    output / "primary-ipc-conflicts.parquet"
                ).to_pylist()
            }
            self.assertEqual(
                conflicts,
                {
                    "CN114000001B": "MISSING",
                    "CN114000002B": "MULTIPLE_VALID",
                    "CN114000003B": "INVALID_TOKEN",
                    "CN114000004B": "INVALID_TOKEN",
                    "CN114000005B": "INVALID_TOKEN",
                    "CN114000006B": "INVALID_TOKEN",
                },
            )
            self.assertEqual(result.primary_ipc_count, 0)
            self.assertEqual(result.held_primary_ipc_count, 6)


if __name__ == "__main__":
    unittest.main()
