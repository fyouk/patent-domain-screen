import unittest
from datetime import date, timedelta

import recency_test_bootstrap  # noqa: F401
from recency_domain.semantic import (
    evaluate_boundary_labels,
    select_equidistant_follow_on_sample,
)


class SemanticBoundaryProtocolTests(unittest.TestCase):
    def test_selects_twelve_equidistant_follow_ons_including_endpoints(self):
        rows = [
            {
                "patent_id": "origin",
                "filing_date": date(2020, 1, 1),
                "is_origin_patent": True,
            }
        ]
        rows.extend(
            {
                "patent_id": f"p{index:02d}",
                "filing_date": date(2020, 1, 2) + timedelta(days=index),
                "is_origin_patent": False,
            }
            for index in range(30)
        )

        sample = select_equidistant_follow_on_sample(rows, sample_size=12)

        self.assertTrue(sample.complete)
        self.assertEqual(
            [row["patent_id"] for row in sample.rows],
            [
                "p00",
                "p03",
                "p05",
                "p08",
                "p11",
                "p13",
                "p16",
                "p18",
                "p21",
                "p24",
                "p26",
                "p29",
            ],
        )

    def test_fewer_than_twelve_follow_ons_is_incomplete_not_padded(self):
        rows = [
            {
                "patent_id": str(index),
                "filing_date": date(2020, 1, 1) + timedelta(days=index),
                "is_origin_patent": False,
            }
            for index in range(11)
        ]
        sample = select_equidistant_follow_on_sample(rows, sample_size=12)
        self.assertFalse(sample.complete)
        self.assertEqual(len(sample.rows), 11)

    def test_boundary_gate_requires_all_origin_in_and_zero_follow_on_out(self):
        passing = evaluate_boundary_labels(
            origin_labels=["IN"],
            follow_on_labels=["IN"] * 10 + ["ADJACENT"] * 2,
            required_follow_on_count=12,
            min_in=10,
            max_adjacent=2,
            max_out=0,
        )
        self.assertTrue(passing.passed)
        self.assertEqual(passing.reason_codes, ())

        origin_failure = evaluate_boundary_labels(
            origin_labels=["ADJACENT"],
            follow_on_labels=["IN"] * 12,
            required_follow_on_count=12,
            min_in=10,
            max_adjacent=2,
            max_out=0,
        )
        self.assertFalse(origin_failure.passed)
        self.assertIn("ORIGIN_NOT_ALL_IN", origin_failure.reason_codes)

        follow_on_failure = evaluate_boundary_labels(
            origin_labels=["IN"],
            follow_on_labels=["IN"] * 11 + ["OUT"],
            required_follow_on_count=12,
            min_in=10,
            max_adjacent=2,
            max_out=0,
        )
        self.assertFalse(follow_on_failure.passed)
        self.assertIn("FOLLOW_ON_OUT_TOO_HIGH", follow_on_failure.reason_codes)


if __name__ == "__main__":
    unittest.main()
