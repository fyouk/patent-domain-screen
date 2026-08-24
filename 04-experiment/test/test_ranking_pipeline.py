import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.full_pipeline import rank_pair_candidates


class RankingPipelineTests(unittest.TestCase):
    def test_midrank_ties_pass_and_singleton_year_is_not_evaluable(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / "pair_metrics.parquet"
            ranking = directory / "ranking.parquet"
            shortlist = directory / "shortlist.parquet"
            rows = []
            for code_b, origin, median, zero_share in (
                ("B1", date(2018, 1, 1), 0.0, 0.8),
                ("B2", date(2018, 2, 1), 0.0, 0.7),
                ("B3", date(2018, 3, 1), 2.0, 0.4),
                ("B4", date(2018, 4, 1), 4.0, 0.2),
                ("B5", date(2019, 1, 1), 0.0, 0.9),
                ("B6", date(2018, 5, 1), None, None),
            ):
                rows.append(
                    {
                        "code_a": "A",
                        "code_b": code_b,
                        "origin_date": origin,
                        "patent_count": 20 if code_b == "B1" else 30,
                        "origin_patent_count": 10,
                        "follow_on_patent_count": 20,
                        "code_a_first_observed_date": date(2000, 1, 1),
                        "code_b_first_observed_date": date(2000, 1, 1),
                        "code_a_prior_patent_count": 50,
                        "code_b_prior_patent_count": 50,
                        "eligible_patent_count": 14 if code_b == "B6" else 15,
                        "mean_forward_citations_3y": median,
                        "median_forward_citations_3y": median,
                        "p90_forward_citations_3y": (
                            int(median) if median is not None else None
                        ),
                        "zero_citation_share_3y": zero_share,
                    }
                )
            pq.write_table(pa.Table.from_pylist(rows), source)

            result = rank_pair_candidates(
                database_path=directory / "work.duckdb",
                pair_metrics_parquet=source,
                ranking_output=ranking,
                shortlist_output=shortlist,
                min_window_eligible_patents=15,
                max_median_forward_citations=1.0,
                min_zero_citation_share=0.5,
                low_percentile=0.25,
                min_primary_domain_patents=30,
            )

            ranked = {row["code_b"]: row for row in pq.read_table(ranking).to_pylist()}
            self.assertAlmostEqual(ranked["B2"]["low_citation_percentile"], 1 / 6)
            self.assertEqual(ranked["B1"]["numeric_status"], "REJECTED")
            self.assertIn("PRIMARY_DOMAIN_SCALE_TOO_SMALL", ranked["B1"]["numeric_reason_codes"])
            self.assertEqual(ranked["B2"]["numeric_status"], "NUMERIC_PASS")
            self.assertEqual(ranked["B5"]["origin_year_peer_count"], 1)
            self.assertEqual(ranked["B5"]["numeric_status"], "NOT_EVALUABLE")
            self.assertEqual(ranked["B6"]["numeric_status"], "REJECTED")
            self.assertIn(
                "CITATION_WINDOW_SAMPLE_TOO_SMALL",
                ranked["B6"]["numeric_reason_codes"],
            )
            self.assertIn(
                "MISSING_CITATION_METRICS",
                ranked["B6"]["numeric_reason_codes"],
            )
            self.assertEqual(pq.read_table(shortlist).num_rows, 1)
            self.assertEqual(result.numeric_pass_count, 1)


if __name__ == "__main__":
    unittest.main()
