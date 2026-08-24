import unittest
from datetime import date

import recency_test_bootstrap  # noqa: F401
from recency_domain.ordering import (
    expand_batch_to_complete_origin_tie,
    recency_order,
    select_semantic_audit_cohort,
)


class RecencyOrderingTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"code_a": "A01A1", "code_b": "B01B1", "origin_date": date(2024, 1, 1)},
            {"code_a": "A01A2", "code_b": "B01B2", "origin_date": date(2024, 1, 1)},
            {"code_a": "A01A3", "code_b": "B01B3", "origin_date": date(2023, 6, 1)},
            {"code_a": "A01A4", "code_b": "B01B4", "origin_date": date(2023, 1, 1)},
        ]

    def test_origin_date_desc_is_primary_and_codes_only_stabilize_ties(self):
        shuffled = [self.rows[3], self.rows[1], self.rows[2], self.rows[0]]
        ordered = recency_order(shuffled)
        self.assertEqual(ordered, self.rows)

    def test_version_batch_never_splits_same_origin_date(self):
        ordered = recency_order(self.rows)
        self.assertEqual(
            expand_batch_to_complete_origin_tie(ordered, batch_size=1),
            self.rows[:2],
        )

    def test_semantic_selection_keeps_boundary_tie_cohort(self):
        numeric = [dict(row, status="RECENT_NUMERIC_PASS") for row in self.rows]
        selected = select_semantic_audit_cohort(numeric, limit=1)
        self.assertEqual(selected, numeric[:2])


if __name__ == "__main__":
    unittest.main()
