import unittest
from dataclasses import replace
from datetime import date

import recency_test_bootstrap  # noqa: F401
from recency_domain.gates import (
    CandidateEvidence,
    GateThresholds,
    evaluate_candidate,
    lower_midrank_percentile,
    summarize_run_status,
)


class RecencyGateTests(unittest.TestCase):
    def setUp(self):
        self.thresholds = GateThresholds(
            origin_start=date(2020, 1, 1),
            origin_end=date(2024, 12, 31),
            retention_scale=20,
            primary_scale=30,
            min_follow_on=20,
            min_component_prior_years=5,
            min_component_prior_patents=50,
            recent_grant_start=date(2023, 1, 1),
            min_recent_follow_on_grants=1,
            min_code_age_years=5,
            min_origin_both_inventive=1,
            min_eligible_1y=15,
            max_median_1y=1.0,
            min_zero_share_1y=0.50,
            max_midrank_1y=0.25,
        )
        self.evidence = CandidateEvidence(
            origin_date=date(2020, 1, 1),
            patent_count=30,
            follow_on_patent_count=20,
            code_a_first_observed_date=date(2015, 1, 1),
            code_b_first_observed_date=date(2015, 1, 1),
            code_a_prior_patent_count=50,
            code_b_prior_patent_count=50,
            recent_follow_on_grant_count=1,
            code_a_classifying_episode_start=date(2015, 1, 1),
            code_b_classifying_episode_start=date(2015, 1, 1),
            code_a_is_indexing=False,
            code_b_is_indexing=False,
            concordance_status="NOT_REQUIRED",
            origin_both_inventive_count=1,
            eligible_patent_count_1y=15,
            origin_year_peer_count_1y=4,
            median_forward_citations_1y=1.0,
            zero_citation_share_1y=0.50,
            low_citation_midrank_1y=0.25,
            semantic_audit_passed=None,
        )

    def test_midrank_uses_tie_half_weight_and_includes_self(self):
        self.assertEqual(lower_midrank_percentile(0.0, [0.0, 0.0, 1.0, 2.0]), 0.25)

    def test_all_closed_boundaries_yield_numeric_pass(self):
        result = evaluate_candidate(self.evidence, self.thresholds)
        self.assertTrue(result.retained)
        self.assertEqual(result.status, "RECENT_NUMERIC_PASS")
        self.assertEqual(result.reason_codes, ())
        self.assertIn("SEMANTIC_AUDIT_PENDING", result.audit_blockers)

    def test_semantic_pass_is_the_only_path_to_boundary_audited_status(self):
        result = evaluate_candidate(
            replace(self.evidence, semantic_audit_passed=True), self.thresholds
        )
        self.assertEqual(result.status, "RECENT_BOUNDARY_AUDITED_CANDIDATE")

    def test_primary_scale_29_is_retained_only_as_structural_sensitivity(self):
        result = evaluate_candidate(
            replace(self.evidence, patent_count=29), self.thresholds
        )
        self.assertTrue(result.retained)
        self.assertIsNone(result.status)
        self.assertIn("PRIMARY_DOMAIN_SCALE_TOO_SMALL", result.reason_codes)

    def test_structural_hard_gates_exclude_before_status_assignment(self):
        cases = [
            (
                replace(self.evidence, origin_date=date(2019, 12, 31)),
                "ORIGIN_OUT_OF_RANGE",
            ),
            (
                replace(self.evidence, follow_on_patent_count=19),
                "FOLLOW_ON_SCALE_TOO_SMALL",
            ),
            (
                replace(self.evidence, recent_follow_on_grant_count=0),
                "NO_RECENT_FOLLOW_ON_GRANT",
            ),
            (
                replace(self.evidence, code_a_prior_patent_count=49),
                "COMPONENT_A_TOO_SPARSE",
            ),
            (
                replace(
                    self.evidence,
                    code_b_first_observed_date=date(2015, 1, 2),
                ),
                "COMPONENT_B_TOO_YOUNG",
            ),
        ]
        for evidence, reason in cases:
            with self.subTest(reason=reason):
                result = evaluate_candidate(evidence, self.thresholds)
                self.assertFalse(result.retained)
                self.assertIsNone(result.status)
                self.assertIn(reason, result.reason_codes)

    def test_version_and_origin_role_failures_cannot_advance(self):
        cases = [
            (
                replace(self.evidence, code_a_is_indexing=True),
                "INDEXING_SCHEME_EXCLUDED",
            ),
            (
                replace(
                    self.evidence,
                    code_b_classifying_episode_start=date(2015, 1, 2),
                ),
                "CODE_B_INTRODUCTION_TOO_RECENT",
            ),
            (
                replace(self.evidence, concordance_status="CONCORDANCE_REQUIRED"),
                "CONCORDANCE_REQUIRED",
            ),
            (
                replace(self.evidence, origin_both_inventive_count=0),
                "ORIGIN_BOTH_INVENTIVE_MISSING",
            ),
        ]
        for evidence, reason in cases:
            with self.subTest(reason=reason):
                result = evaluate_candidate(evidence, self.thresholds)
                self.assertTrue(result.retained)
                self.assertEqual(result.status, "RECENT_NUMERIC_PASS")
                self.assertIn(reason, result.audit_blockers)

    def test_missing_version_evidence_fails_closed_as_structural(self):
        result = evaluate_candidate(
            replace(self.evidence, code_a_classifying_episode_start=None),
            self.thresholds,
        )
        self.assertEqual(result.status, "RECENT_NUMERIC_PASS")
        self.assertIn("VERSION_EVIDENCE_MISSING", result.audit_blockers)

    def test_insufficient_complete_window_is_retained_as_not_mature(self):
        result = evaluate_candidate(
            replace(
                self.evidence,
                eligible_patent_count_1y=14,
                median_forward_citations_1y=None,
                zero_citation_share_1y=None,
                low_citation_midrank_1y=None,
            ),
            self.thresholds,
        )
        self.assertEqual(result.status, "RECENT_CITATION_NOT_MATURE")
        self.assertIn("CITATION_WINDOW_SAMPLE_TOO_SMALL", result.reason_codes)

    def test_single_peer_is_structural_not_mislabelled_as_not_mature(self):
        result = evaluate_candidate(
            replace(self.evidence, origin_year_peer_count_1y=1), self.thresholds
        )
        self.assertEqual(result.status, "RECENT_STRUCTURAL_CANDIDATE")
        self.assertIn("ORIGIN_YEAR_PEER_SET_TOO_SMALL", result.reason_codes)

    def test_mature_numeric_failure_returns_to_structural_status(self):
        result = evaluate_candidate(
            replace(self.evidence, zero_citation_share_1y=0.49), self.thresholds
        )
        self.assertEqual(result.status, "RECENT_STRUCTURAL_CANDIDATE")
        self.assertIn("ZERO_CITATION_SHARE_TOO_LOW", result.reason_codes)

    def test_no_boundary_candidate_yields_explicit_negative_run_status(self):
        self.assertEqual(
            summarize_run_status(
                ["RECENT_NUMERIC_PASS", "RECENT_CITATION_NOT_MATURE"],
                audit_queue_exhausted=True,
            ),
            "NO_RECENT_TARGET_FOUND_UNDER_RECENCY_V0.2",
        )
        self.assertIsNone(
            summarize_run_status(["RECENT_NUMERIC_PASS"], audit_queue_exhausted=False)
        )
        self.assertEqual(
            summarize_run_status(
                ["RECENT_BOUNDARY_AUDITED_CANDIDATE"],
                audit_queue_exhausted=False,
            ),
            "RECENT_BOUNDARY_AUDITED_CANDIDATE",
        )


if __name__ == "__main__":
    unittest.main()
