import unittest
from datetime import date
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

from patent_domain.dates import DateQualityError, add_years, parse_source_date


class SourceDateTests(unittest.TestCase):
    def test_parses_iso_date_inside_explicit_observation_bounds(self):
        self.assertEqual(
            parse_source_date(
                "2018-07-09",
                earliest=date(1790, 1, 1),
                latest=date(2024, 12, 31),
            ),
            date(2018, 7, 9),
        )

    def test_rejects_structurally_valid_but_implausible_early_date(self):
        with self.assertRaises(DateQualityError):
            parse_source_date(
                "1074-08-14",
                earliest=date(1790, 1, 1),
                latest=date(2024, 12, 31),
            )

    def test_rejects_missing_or_malformed_date(self):
        for value in (None, "", "2019-13-01", "not-a-date"):
            with self.subTest(value=value), self.assertRaises(DateQualityError):
                parse_source_date(
                    value,
                    earliest=date(1790, 1, 1),
                    latest=date(2024, 12, 31),
                )

    def test_add_years_clamps_leap_day_to_february_28(self):
        self.assertEqual(add_years(date(2020, 2, 29), 3), date(2023, 2, 28))

    def test_observation_bounds_are_inclusive(self):
        earliest = date(1790, 1, 1)
        latest = date(2024, 12, 31)
        self.assertEqual(
            parse_source_date(earliest.isoformat(), earliest=earliest, latest=latest),
            earliest,
        )
        self.assertEqual(
            parse_source_date(latest.isoformat(), earliest=earliest, latest=latest),
            latest,
        )

    def test_add_years_rejects_negative_window(self):
        with self.assertRaises(ValueError):
            add_years(date(2020, 1, 1), -1)


if __name__ == "__main__":
    unittest.main()
