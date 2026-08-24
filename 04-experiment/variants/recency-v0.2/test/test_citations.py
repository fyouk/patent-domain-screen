import unittest
from datetime import date

import recency_test_bootstrap  # noqa: F401
from recency_domain.citations import (
    CitationEdge,
    aggregate_window_metrics,
    count_forward_citations_by_window,
)


class MultiWindowCitationTests(unittest.TestCase):
    def setUp(self):
        self.grant_dates = {
            "focal-a": date(2021, 12, 31),
            "focal-zero": date(2023, 12, 31),
            "immature-1y": date(2024, 1, 1),
            "same-day": date(2021, 12, 31),
            "inside-1y": date(2022, 1, 1),
            "boundary-1y": date(2022, 12, 31),
            "inside-2y": date(2023, 6, 30),
            "boundary-3y": date(2024, 12, 31),
            "missing-focal-edge-citer": date(2022, 6, 1),
        }

    def test_counts_distinct_directional_edges_for_each_complete_window(self):
        edges = [
            CitationEdge("inside-1y", "focal-a"),
            CitationEdge("inside-1y", "focal-a"),
            CitationEdge("boundary-1y", "focal-a"),
            CitationEdge("inside-2y", "focal-a"),
            CitationEdge("boundary-3y", "focal-a"),
            CitationEdge("same-day", "focal-a"),
            CitationEdge("missing-date", "focal-a"),
            CitationEdge("focal-a", "inside-1y"),
        ]

        result = count_forward_citations_by_window(
            focal_patent_ids={"focal-a", "focal-zero", "immature-1y"},
            patent_grant_dates=self.grant_dates,
            edges=edges,
            snapshot_date=date(2024, 12, 31),
            window_years=(1, 2, 3),
        )

        self.assertEqual(result.counts_by_window[1], {"focal-a": 2, "focal-zero": 0})
        self.assertEqual(result.counts_by_window[2], {"focal-a": 3})
        self.assertEqual(result.counts_by_window[3], {"focal-a": 4})
        self.assertEqual(result.duplicate_edge_count, 1)
        self.assertIn("immature-1y", result.ineligible_by_window[1])
        self.assertEqual(result.missing_date_edge_count, 1)

    def test_zero_citation_members_remain_in_each_eligible_denominator(self):
        result = count_forward_citations_by_window(
            focal_patent_ids={"focal-a", "focal-zero"},
            patent_grant_dates=self.grant_dates,
            edges=[CitationEdge("inside-1y", "focal-a")],
            snapshot_date=date(2024, 12, 31),
            window_years=(1,),
        )
        metrics = aggregate_window_metrics(result.counts_by_window[1])
        self.assertEqual(metrics.eligible_patent_count, 2)
        self.assertEqual(metrics.median_forward_citations, 0.5)
        self.assertEqual(metrics.zero_citation_share, 0.5)


if __name__ == "__main__":
    unittest.main()
