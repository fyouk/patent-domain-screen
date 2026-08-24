import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.full_pipeline import build_candidate_citation_metrics


class CitationMetricsPipelineTests(unittest.TestCase):
    def test_builds_complete_window_metrics_with_zero_members_and_edge_qa(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            pairs_path = directory / "pairs.parquet"
            membership_path = directory / "membership.parquet"
            patent_path = directory / "patent.parquet"
            hits_path = directory / "hits.parquet"
            member_output = directory / "member_metrics.parquet"
            pair_output = directory / "pair_metrics.parquet"

            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "code_a": "A01K67",
                            "code_b": "H03M7",
                            "origin_date": date(2018, 1, 1),
                            "patent_count": 4,
                            "origin_patent_count": 1,
                            "follow_on_patent_count": 3,
                            "code_a_first_observed_date": date(2000, 1, 1),
                            "code_b_first_observed_date": date(2000, 1, 1),
                            "code_a_prior_patent_count": 100,
                            "code_b_prior_patent_count": 100,
                        }
                    ]
                ),
                pairs_path,
            )
            membership_rows = []
            for patent_id, grant_date in (
                ("F1", date(2020, 1, 1)),
                ("F2", date(2021, 12, 31)),
                ("F0", date(2020, 6, 30)),
                ("F_IMMATURE", date(2022, 1, 1)),
            ):
                membership_rows.append(
                    {
                        "code_a": "A01K67",
                        "code_b": "H03M7",
                        "patent_id": patent_id,
                        "filing_date": date(2019, 1, 1),
                        "patent_date": grant_date,
                        "patent_title": patent_id,
                        "wipo_kind": "B2",
                        "is_origin_patent": False,
                    }
                )
            pq.write_table(pa.Table.from_pylist(membership_rows), membership_path)

            patent_grants = {
                "C_INSIDE": "2021-01-01",
                "C_END": "2023-01-01",
                "C_LATE": "2023-01-02",
                "C_BEFORE": "2019-12-31",
                "C_EXTERNAL": "2024-12-31",
                "F1": "2020-01-01",
                "F2": "2021-12-31",
                "F0": "2020-06-30",
                "F_IMMATURE": "2022-01-01",
            }
            pq.write_table(
                pa.table(
                    {
                        "patent_id": list(patent_grants),
                        "patent_date": list(patent_grants.values()),
                    }
                ),
                patent_path,
            )
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {"patent_id": "C_INSIDE", "citation_patent_id": "F1"},
                        {"patent_id": "C_INSIDE", "citation_patent_id": "F1"},
                        {"patent_id": "C_END", "citation_patent_id": "F1"},
                        {"patent_id": "C_LATE", "citation_patent_id": "F1"},
                        {"patent_id": "C_BEFORE", "citation_patent_id": "F1"},
                        {"patent_id": "C_EXTERNAL", "citation_patent_id": "F2"},
                        {"patent_id": "UNKNOWN", "citation_patent_id": "F1"},
                        {"patent_id": "F1", "citation_patent_id": "X"},
                    ]
                ),
                hits_path,
            )

            result = build_candidate_citation_metrics(
                database_path=directory / "work.duckdb",
                source_patent_parquet=patent_path,
                candidate_pairs_parquet=pairs_path,
                candidate_membership_parquet=membership_path,
                citation_hits_parquet=hits_path,
                member_metrics_output=member_output,
                pair_metrics_output=pair_output,
                snapshot_date=date(2024, 12, 31),
                window_years=3,
            )

            pair = pq.read_table(pair_output).to_pylist()[0]
            self.assertEqual(pair["eligible_patent_count"], 3)
            self.assertEqual(pair["median_forward_citations_3y"], 1.0)
            self.assertEqual(pair["p90_forward_citations_3y"], 2)
            self.assertAlmostEqual(pair["zero_citation_share_3y"], 1 / 3)
            counts = {
                row["patent_id"]: row["forward_citations_3y"]
                for row in pq.read_table(member_output).to_pylist()
            }
            self.assertEqual(counts, {"F0": 0, "F1": 2, "F2": 1})
            self.assertEqual(result.duplicate_hit_rows, 1)
            self.assertEqual(result.missing_citing_grant_edges, 1)
            self.assertEqual(result.nonpositive_time_edges, 1)
            self.assertEqual(result.after_window_edges, 1)


if __name__ == "__main__":
    unittest.main()
