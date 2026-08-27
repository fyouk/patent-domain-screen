from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class SinglePairGateTests(unittest.TestCase):
    def test_unknown_immature_citations_do_not_block_exact_boundary_candidate(self):
        try:
            from cn_single_pair.gates import (
                PairEvidence,
                ScreeningThresholds,
                evaluate_pair,
            )
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"single-pair gates are missing: {error}")

        evidence = PairEvidence(
            code_a="B22F9",
            code_b="C22C1",
            origin_date=date(2020, 1, 1),
            pair_grant_count=1000,
            code_a_first_observed_date=date(2017, 1, 1),
            code_b_first_observed_date=date(2017, 1, 1),
            code_a_prior_grant_count=30,
            code_b_prior_grant_count=30,
            citation_member_count=1000,
            citation_nonnull_count=0,
            citation_gt5_count=0,
            citation_p90=None,
        )
        thresholds = ScreeningThresholds(
            origin_start=date(2020, 1, 1),
            min_component_prior_years=3,
            min_component_prior_grants=30,
            min_pair_grants=1000,
            watchlist_pair_grants=500,
        )

        decision = evaluate_pair(evidence, thresholds)

        self.assertEqual(
            decision.pair_status, "YOUNG_LARGE_SINGLE_PAIR_CANDIDATE"
        )
        self.assertEqual(
            decision.citation_status, "CITATION_INFORMATION_INSUFFICIENT"
        )
        self.assertFalse(decision.citation_blocking)
        self.assertEqual(decision.structural_reasons, ())

    def test_case_c_is_reported_as_early_domain_now_mature(self):
        try:
            from cn_single_pair.gates import (
                PairEvidence,
                ScreeningThresholds,
                evaluate_pair,
                summarize_run,
            )
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"case C summary feature is missing: {error}")

        thresholds = ScreeningThresholds(
            origin_start=date(2020, 1, 1),
            min_component_prior_years=3,
            min_component_prior_grants=30,
            min_pair_grants=1000,
            watchlist_pair_grants=500,
        )
        evidence = PairEvidence(
            code_a="G06F16",
            code_b="G06F40",
            origin_date=date(2019, 12, 31),
            pair_grant_count=1200,
            code_a_first_observed_date=date(2010, 1, 1),
            code_b_first_observed_date=date(2011, 1, 1),
            code_a_prior_grant_count=300,
            code_b_prior_grant_count=250,
            citation_member_count=1200,
            citation_nonnull_count=0,
            citation_gt5_count=0,
            citation_p90=None,
        )

        decision = evaluate_pair(evidence, thresholds)
        summary = summarize_run((decision,))

        self.assertEqual(decision.pair_status, "EARLY_DOMAIN_NOW_MATURE")
        self.assertEqual(
            summary.run_status, "ONLY_EARLY_DOMAINS_NOW_MATURE_FOUND"
        )
        self.assertEqual(summary.young_candidate_count, 0)
        self.assertEqual(summary.early_mature_count, 1)

    def test_sparse_known_citation_tail_uses_known_denominator(self):
        from cn_single_pair.gates import (
            PairEvidence,
            ScreeningThresholds,
            evaluate_pair,
        )

        decision = evaluate_pair(
            PairEvidence(
                code_a="B22F9",
                code_b="C22C1",
                origin_date=date(2020, 1, 1),
                pair_grant_count=1000,
                code_a_first_observed_date=date(2010, 1, 1),
                code_b_first_observed_date=date(2010, 1, 1),
                code_a_prior_grant_count=100,
                code_b_prior_grant_count=100,
                citation_member_count=1000,
                citation_nonnull_count=10,
                citation_gt5_count=1,
                citation_p90=2,
            ),
            ScreeningThresholds(
                origin_start=date(2020, 1, 1),
                min_component_prior_years=3,
                min_component_prior_grants=30,
                min_pair_grants=1000,
                watchlist_pair_grants=500,
            ),
        )

        self.assertEqual(decision.pair_status, "YOUNG_LARGE_SINGLE_PAIR_CANDIDATE")
        self.assertEqual(decision.citation_status, "HIGH_CITATION_TAIL_OBSERVED")
        self.assertFalse(decision.citation_blocking)

    def test_recent_four_digit_history_hold_prevents_case_c_summary(self):
        from cn_single_pair.gates import (
            PairEvidence,
            ScreeningThresholds,
            evaluate_pair,
            summarize_run,
        )

        thresholds = ScreeningThresholds(
            origin_start=date(2020, 1, 1),
            min_component_prior_years=3,
            min_component_prior_grants=30,
            min_pair_grants=1000,
            watchlist_pair_grants=500,
        )
        recent_hold = evaluate_pair(
            PairEvidence(
                code_a="B22F9",
                code_b="C22C1",
                origin_date=date(2020, 1, 1),
                pair_grant_count=1000,
                code_a_first_observed_date=date(2017, 1, 1),
                code_b_first_observed_date=date(2017, 1, 1),
                code_a_prior_grant_count=29,
                code_b_prior_grant_count=30,
                citation_member_count=1000,
                citation_nonnull_count=0,
                citation_gt5_count=0,
                citation_p90=None,
            ),
            thresholds,
        )
        early = evaluate_pair(
            PairEvidence(
                code_a="G06F16",
                code_b="G06F40",
                origin_date=date(2010, 1, 1),
                pair_grant_count=2000,
                code_a_first_observed_date=date(2000, 1, 1),
                code_b_first_observed_date=date(2000, 1, 1),
                code_a_prior_grant_count=100,
                code_b_prior_grant_count=100,
                citation_member_count=2000,
                citation_nonnull_count=0,
                citation_gt5_count=0,
                citation_p90=None,
            ),
            thresholds,
        )

        summary = summarize_run((recent_hold, early))

        self.assertEqual(
            recent_hold.pair_status, "RECENT_LARGE_SINGLE_PAIR_HISTORY_HOLD"
        )
        self.assertEqual(
            summary.run_status, "RECENT_LARGE_SINGLE_PAIR_HISTORY_HOLD"
        )
        self.assertEqual(summary.recent_history_hold_count, 1)
        self.assertEqual(summary.early_mature_count, 1)

    def test_origin_after_snapshot_is_not_a_recent_candidate(self):
        from cn_single_pair.gates import (
            PairEvidence,
            ScreeningThresholds,
            evaluate_pair,
        )

        try:
            thresholds = ScreeningThresholds(
                origin_start=date(2020, 1, 1),
                min_component_prior_years=3,
                min_component_prior_grants=30,
                min_pair_grants=1000,
                watchlist_pair_grants=500,
                origin_end=date(2025, 11, 18),
            )
        except TypeError as error:
            self.fail(f"origin_end gate is missing: {error}")
        decision = evaluate_pair(
            PairEvidence(
                code_a="B22F9",
                code_b="C22C1",
                origin_date=date(2025, 11, 19),
                pair_grant_count=1000,
                code_a_first_observed_date=date(2010, 1, 1),
                code_b_first_observed_date=date(2010, 1, 1),
                code_a_prior_grant_count=100,
                code_b_prior_grant_count=100,
                citation_member_count=1000,
                citation_nonnull_count=0,
                citation_gt5_count=0,
                citation_p90=None,
            ),
            thresholds,
        )

        self.assertEqual(decision.pair_status, "STRUCTURAL_FAIL")
        self.assertIn("ORIGIN_AFTER_SNAPSHOT", decision.structural_reasons)


if __name__ == "__main__":
    unittest.main()
