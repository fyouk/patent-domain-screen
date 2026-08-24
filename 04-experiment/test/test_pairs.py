import unittest
from datetime import date
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

from patent_domain.pairs import PatentObservation, summarize_pair_histories


class PairHistoryTests(unittest.TestCase):
    def setUp(self):
        self.observations = [
            PatentObservation("old-a-1", date(2008, 1, 2), ("A01K67",)),
            PatentObservation("old-a-2", date(2010, 3, 1), ("A01K67",)),
            PatentObservation("old-b-1", date(2009, 2, 3), ("H03M7",)),
            PatentObservation("old-b-2", date(2011, 4, 4), ("H03M7",)),
            PatentObservation(
                "origin-2",
                date(2018, 6, 1),
                ("H03M7", "A01K67", "H03M7"),
            ),
            PatentObservation(
                "origin-1", date(2018, 6, 1), ("A01K67", "H03M7")
            ),
            PatentObservation(
                "follow-on", date(2019, 7, 1), ("A01K67", "H03M7")
            ),
        ]

    def test_retains_all_tied_origin_patents_and_counts_follow_ons(self):
        histories = summarize_pair_histories(self.observations)
        history = histories[("A01K67", "H03M7")]

        self.assertEqual(history.first_observed_date, date(2018, 6, 1))
        self.assertEqual(history.origin_patent_ids, ("origin-1", "origin-2"))
        self.assertEqual(history.member_patent_ids, ("follow-on", "origin-1", "origin-2"))
        self.assertEqual(history.patent_count, 3)
        self.assertEqual(history.follow_on_patent_count, 1)

    def test_component_history_is_strictly_prior_to_pair_origin(self):
        history = summarize_pair_histories(self.observations)[
            ("A01K67", "H03M7")
        ]

        self.assertEqual(history.code_a_prior_patent_count, 2)
        self.assertEqual(history.code_b_prior_patent_count, 2)
        self.assertEqual(history.code_a_first_observed_date, date(2008, 1, 2))
        self.assertEqual(history.code_b_first_observed_date, date(2009, 2, 3))

    def test_rejects_conflicting_dates_for_the_same_patent(self):
        observations = self.observations + [
            PatentObservation("origin-1", date(2018, 6, 2), ("A01K67", "H03M7"))
        ]

        with self.assertRaisesRegex(ValueError, "conflicting filing dates"):
            summarize_pair_histories(observations)


if __name__ == "__main__":
    unittest.main()
