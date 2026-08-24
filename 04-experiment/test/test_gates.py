import unittest
from dataclasses import replace
from datetime import date
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

from patent_domain.gates import (
    CandidateEvidence,
    GateThresholds,
    evaluate_candidate,
    lower_midrank_percentile,
)


class CitationPercentileTests(unittest.TestCase):
    def test_uses_midrank_so_tied_lowest_values_have_a_stable_percentile(self):
        self.assertEqual(lower_midrank_percentile(0.0, [0.0, 0.0, 1.0, 2.0]), 0.25)
        self.assertEqual(lower_midrank_percentile(1.0, [0.0, 0.0, 1.0, 2.0]), 0.625)


class CandidateGateTests(unittest.TestCase):
    def setUp(self):
        self.thresholds = GateThresholds(
            origin_start=date(2015, 1, 1),
            origin_end=date(2019, 12, 31),
            min_domain_patents=30,
            min_follow_on_patents=20,
            min_component_prior_years=5,
            min_component_prior_patents=50,
            min_window_eligible_patents=15,
            max_median_forward_citations=1.0,
            min_zero_citation_share=0.50,
            max_low_citation_percentile=0.25,
        )
        self.on_boundary = CandidateEvidence(
            origin_date=date(2019, 12, 31),
            patent_count=30,
            follow_on_patent_count=20,
            code_a_first_observed_date=date(2014, 12, 31),
            code_b_first_observed_date=date(2014, 12, 31),
            code_a_prior_patent_count=50,
            code_b_prior_patent_count=50,
            eligible_patent_count=15,
            median_forward_citations=1.0,
            zero_citation_share=0.50,
            low_citation_percentile=0.25,
            semantic_audit_passed=None,
        )

    def test_all_closed_numeric_boundaries_pass_but_do_not_claim_validated_domain(self):
        result = evaluate_candidate(self.on_boundary, self.thresholds)

        self.assertTrue(result.numeric_gates_passed)
        self.assertEqual(result.status, "PAIR_SET_SHORTLISTED")
        self.assertEqual(result.reason_codes, ())

    def test_numeric_failures_return_stable_reason_codes(self):
        cases = [
            (replace(self.on_boundary, patent_count=29), "DOMAIN_SCALE_TOO_SMALL"),
            (
                replace(self.on_boundary, follow_on_patent_count=19),
                "FOLLOW_ON_SCALE_TOO_SMALL",
            ),
            (
                replace(self.on_boundary, code_a_prior_patent_count=49),
                "COMPONENT_A_TOO_SPARSE",
            ),
            (
                replace(
                    self.on_boundary,
                    code_b_first_observed_date=date(2015, 1, 1),
                ),
                "COMPONENT_B_TOO_YOUNG",
            ),
            (
                replace(self.on_boundary, eligible_patent_count=14),
                "CITATION_WINDOW_SAMPLE_TOO_SMALL",
            ),
            (
                replace(self.on_boundary, median_forward_citations=1.01),
                "MEDIAN_CITATIONS_TOO_HIGH",
            ),
            (
                replace(self.on_boundary, zero_citation_share=0.49),
                "ZERO_CITATION_SHARE_TOO_LOW",
            ),
            (
                replace(self.on_boundary, low_citation_percentile=0.251),
                "CITATION_PERCENTILE_TOO_HIGH",
            ),
        ]

        for evidence, reason in cases:
            with self.subTest(reason=reason):
                result = evaluate_candidate(evidence, self.thresholds)
                self.assertFalse(result.numeric_gates_passed)
                self.assertIn(reason, result.reason_codes)
                self.assertEqual(result.status, "REJECTED")

    def test_missing_citation_metrics_fail_closed(self):
        result = evaluate_candidate(
            replace(self.on_boundary, median_forward_citations=None),
            self.thresholds,
        )

        self.assertFalse(result.numeric_gates_passed)
        self.assertEqual(result.status, "NOT_EVALUABLE")
        self.assertIn("MISSING_CITATION_METRICS", result.reason_codes)

    def test_too_small_citation_sample_is_rejected_even_when_metrics_are_missing(self):
        result = evaluate_candidate(
            replace(
                self.on_boundary,
                eligible_patent_count=14,
                median_forward_citations=None,
                zero_citation_share=None,
                low_citation_percentile=None,
            ),
            self.thresholds,
        )

        self.assertFalse(result.numeric_gates_passed)
        self.assertEqual(result.status, "REJECTED")
        self.assertIn("CITATION_WINDOW_SAMPLE_TOO_SMALL", result.reason_codes)
        self.assertIn("MISSING_CITATION_METRICS", result.reason_codes)

    def test_semantic_audit_is_required_for_boundary_validated_status(self):
        result = evaluate_candidate(
            replace(self.on_boundary, semantic_audit_passed=True),
            self.thresholds,
        )

        self.assertEqual(result.status, "BOUNDARY_VALIDATED_CANDIDATE")


if __name__ == "__main__":
    unittest.main()
