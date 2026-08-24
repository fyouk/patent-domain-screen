import unittest
from datetime import date

import recency_test_bootstrap  # noqa: F401
from recency_domain.dates import (
    add_years,
    citation_is_in_window,
    window_is_complete,
)


class RecencyDateTests(unittest.TestCase):
    def test_add_years_clamps_leap_day(self):
        self.assertEqual(add_years(date(2020, 2, 29), 1), date(2021, 2, 28))

    def test_complete_window_includes_exact_snapshot_boundary(self):
        snapshot = date(2024, 12, 31)
        self.assertTrue(window_is_complete(date(2023, 12, 31), snapshot, 1))
        self.assertFalse(window_is_complete(date(2024, 1, 1), snapshot, 1))

    def test_citation_window_is_left_open_and_right_closed(self):
        focal = date(2023, 1, 1)
        self.assertFalse(citation_is_in_window(focal, focal, 1))
        self.assertTrue(citation_is_in_window(focal, date(2023, 1, 2), 1))
        self.assertTrue(citation_is_in_window(focal, date(2024, 1, 1), 1))
        self.assertFalse(citation_is_in_window(focal, date(2024, 1, 2), 1))

    def test_negative_window_years_are_rejected(self):
        with self.assertRaises(ValueError):
            add_years(date(2024, 1, 1), -1)


if __name__ == "__main__":
    unittest.main()
