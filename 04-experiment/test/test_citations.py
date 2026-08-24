import unittest
from datetime import date
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

from patent_domain.citations import (
    CitationEdge,
    aggregate_citation_metrics,
    count_fixed_window_forward_citations,
)


class FixedWindowCitationTests(unittest.TestCase):
    def setUp(self):
        self.grant_dates = {
            "focal-1": date(2020, 1, 1),
            "focal-2": date(2021, 12, 31),
            "focal-zero": date(2020, 6, 30),
            "immature": date(2022, 1, 1),
            "citing-inside": date(2021, 1, 1),
            "citing-boundary": date(2023, 1, 1),
            "citing-outside": date(2023, 1, 2),
            "citing-earlier": date(2019, 12, 31),
            "citing-same-day": date(2020, 1, 1),
            "external-citing": date(2024, 12, 31),
        }

    def test_counts_directional_deduplicated_edges_in_closed_three_year_end(self):
        edges = [
            CitationEdge("citing-inside", "focal-1"),
            CitationEdge("citing-inside", "focal-1"),
            CitationEdge("citing-boundary", "focal-1"),
            CitationEdge("citing-outside", "focal-1"),
            CitationEdge("citing-earlier", "focal-1"),
            CitationEdge("citing-same-day", "focal-1"),
            CitationEdge("external-citing", "focal-2"),
            CitationEdge("focal-1", "citing-inside"),
            CitationEdge("missing-citing-date", "focal-1"),
            CitationEdge("citing-inside", "immature"),
        ]

        result = count_fixed_window_forward_citations(
            focal_patent_ids={"focal-1", "focal-2", "focal-zero", "immature"},
            patent_grant_dates=self.grant_dates,
            edges=edges,
            snapshot_date=date(2024, 12, 31),
            window_years=3,
        )

        self.assertEqual(
            result.counts_by_focal_patent,
            {"focal-1": 2, "focal-2": 1, "focal-zero": 0},
        )
        self.assertEqual(result.duplicate_edge_count, 1)
        self.assertEqual(result.nonpositive_time_edge_count, 2)
        self.assertEqual(result.after_window_edge_count, 1)
        self.assertEqual(result.missing_date_edge_count, 1)

    def test_excludes_focal_patents_without_a_complete_window(self):
        result = count_fixed_window_forward_citations(
            focal_patent_ids={"focal-2", "immature"},
            patent_grant_dates=self.grant_dates,
            edges=[],
            snapshot_date=date(2024, 12, 31),
            window_years=3,
        )

        self.assertEqual(result.counts_by_focal_patent, {"focal-2": 0})
        self.assertEqual(result.ineligible_focal_patent_ids, ("immature",))

    def test_domain_metrics_keep_zero_citation_patents_in_denominator(self):
        result = count_fixed_window_forward_citations(
            focal_patent_ids={"focal-1", "focal-2", "focal-zero"},
            patent_grant_dates=self.grant_dates,
            edges=[
                CitationEdge("citing-inside", "focal-1"),
                CitationEdge("citing-boundary", "focal-1"),
                CitationEdge("external-citing", "focal-2"),
            ],
            snapshot_date=date(2024, 12, 31),
            window_years=3,
        )

        metrics = aggregate_citation_metrics(result)
        self.assertEqual(metrics.eligible_patent_count, 3)
        self.assertEqual(metrics.median_forward_citations, 1.0)
        self.assertAlmostEqual(metrics.zero_citation_share, 1 / 3)


if __name__ == "__main__":
    unittest.main()
