import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.full_pipeline import screen_pair_candidates


class PairScreenPipelineTests(unittest.TestCase):
    def test_uses_full_history_and_requires_both_components_to_be_mature(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            clock_path = directory / "clock.parquet"
            ipc_path = directory / "patent_ipc.parquet"
            pair_stats_path = directory / "pair_stats.parquet"
            candidate_path = directory / "candidate_pairs.parquet"
            membership_path = directory / "candidate_membership.parquet"

            clock_rows = []
            ipc_rows = []

            def add_patent(patent_id, filing_date, codes):
                clock_rows.append(
                    {
                        "patent_id": patent_id,
                        "filing_date": filing_date,
                        "patent_date": filing_date,
                        "patent_title": patent_id,
                        "wipo_kind": "B2",
                    }
                )
                for code in codes:
                    ipc_rows.append(
                        {
                            "patent_id": patent_id,
                            "ipc_main_group": code,
                            "has_inventive": True,
                            "has_additional": False,
                        }
                    )

            for code, count, first_date in (
                ("A01K67", 50, date(2010, 1, 1)),
                ("H03M7", 50, date(2010, 1, 1)),
                ("C07H21", 50, date(2009, 1, 1)),
                ("G06T5", 49, date(2009, 1, 1)),
            ):
                for index in range(count):
                    add_patent(f"prior-{code}-{index}", first_date, (code,))

            for index in range(10):
                add_patent(f"ab-origin-{index}", date(2015, 1, 1), ("A01K67", "H03M7"))
            for index in range(20):
                add_patent(
                    f"ab-follow-{index}",
                    date(2015, 1, 2) + timedelta(days=index),
                    ("A01K67", "H03M7"),
                )

            add_patent("ac-old-origin", date(2014, 12, 31), ("A01K67", "C07H21"))
            for index in range(29):
                add_patent(
                    f"ac-follow-{index}",
                    date(2015, 2, 1) + timedelta(days=index),
                    ("A01K67", "C07H21"),
                )

            for index in range(10):
                add_patent(f"ad-origin-{index}", date(2015, 1, 1), ("A01K67", "G06T5"))
            for index in range(20):
                add_patent(
                    f"ad-follow-{index}",
                    date(2015, 3, 1) + timedelta(days=index),
                    ("A01K67", "G06T5"),
                )

            pq.write_table(pa.Table.from_pylist(clock_rows), clock_path)
            pq.write_table(pa.Table.from_pylist(ipc_rows), ipc_path)

            result = screen_pair_candidates(
                database_path=directory / "work.duckdb",
                patent_clock_parquet=clock_path,
                patent_ipc_parquet=ipc_path,
                pair_stats_output=pair_stats_path,
                candidate_pairs_output=candidate_path,
                candidate_membership_output=membership_path,
                origin_start=date(2015, 1, 1),
                origin_end=date(2019, 12, 31),
                min_domain_patents=30,
                min_follow_on_patents=20,
                min_component_prior_years=5,
                min_component_prior_patents=50,
            )

            candidates = pq.read_table(candidate_path).to_pylist()
            self.assertEqual(len(candidates), 1)
            self.assertEqual(
                (candidates[0]["code_a"], candidates[0]["code_b"]),
                ("A01K67", "H03M7"),
            )
            self.assertEqual(candidates[0]["origin_patent_count"], 10)
            self.assertEqual(candidates[0]["follow_on_patent_count"], 20)
            self.assertEqual(candidates[0]["code_b_prior_patent_count"], 50)
            self.assertEqual(pq.read_table(membership_path).num_rows, 30)
            self.assertEqual(result.final_candidate_pair_count, 1)


if __name__ == "__main__":
    unittest.main()
