from __future__ import annotations

from datetime import date
import importlib.util
import sys
import unittest
from pathlib import Path


VARIANT_ROOT = Path(__file__).resolve().parents[1]
GATES_MODULE = VARIANT_ROOT / "code/cn_ipc4/gates.py"


def _load_gates_module():
    if not GATES_MODULE.is_file():
        raise AssertionError("IPC4 trajectory gates are missing")
    spec = importlib.util.spec_from_file_location("cn_ipc4_gates", GATES_MODULE)
    if spec is None or spec.loader is None:
        raise AssertionError("IPC4 trajectory gates are not loadable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class IPC4TrajectoryGateTests(unittest.TestCase):
    def _evidence(self, module, **overrides):
        values = {
            "code_a": "G06N",
            "code_b": "G06V",
            "origin_date": date(2020, 1, 1),
            "application_count": 1_000,
            "origin_application_count": 10,
            "follow_on_application_count": 990,
            "recent_application_count": 500,
            "code_a_first_observed_date": date(2015, 1, 1),
            "code_b_first_observed_date": date(2015, 1, 1),
            "code_a_prior_application_count": 30,
            "code_b_prior_application_count": 30,
            "same_grant_support_application_count": 900,
            "cross_grant_union_only_application_count": 100,
        }
        values.update(overrides)
        return module.IPC4PairEvidence(**values)

    def test_exact_a_boundaries_form_a_classification_trajectory_candidate(self):
        module = _load_gates_module()
        evidence = self._evidence(
            module,
            origin_application_count=500,
            follow_on_application_count=500,
        )

        decision = module.evaluate_pair(evidence, module.IPC4Thresholds())

        self.assertEqual(decision.pair_status, "IPC4_TRAJECTORY_CANDIDATE_A")
        self.assertEqual(decision.scale_tier, "A")
        self.assertEqual(decision.component_history_status, "PASS")
        self.assertEqual(decision.member_recency_status, "PASS")
        self.assertEqual(decision.recent_application_share, 0.5)
        self.assertEqual(decision.same_grant_support_share, 0.9)
        self.assertEqual(
            decision.support_audit_status,
            "CROSS_GRANT_UNION_ONLY_PRESENT",
        )

    def test_b_and_watchlist_thresholds_remain_separate(self):
        module = _load_gates_module()
        thresholds = module.IPC4Thresholds()

        b = module.evaluate_pair(
            self._evidence(
                module,
                application_count=500,
                origin_application_count=250,
                follow_on_application_count=250,
                recent_application_count=250,
                same_grant_support_application_count=500,
                cross_grant_union_only_application_count=0,
            ),
            thresholds,
        )
        watchlist = module.evaluate_pair(
            self._evidence(
                module,
                application_count=200,
                origin_application_count=100,
                follow_on_application_count=100,
                recent_application_count=100,
                same_grant_support_application_count=200,
                cross_grant_union_only_application_count=0,
            ),
            thresholds,
        )

        self.assertEqual(b.pair_status, "IPC4_TRAJECTORY_CANDIDATE_B")
        self.assertEqual(b.scale_tier, "B")
        self.assertEqual(
            watchlist.pair_status,
            "IPC4_TRAJECTORY_WATCHLIST",
        )
        self.assertEqual(watchlist.scale_tier, "WATCHLIST")

    def test_component_history_hold_does_not_become_a_candidate(self):
        module = _load_gates_module()
        evidence = self._evidence(
            module,
            code_a_first_observed_date=date(2019, 1, 2),
            code_a_prior_application_count=29,
        )

        decision = module.evaluate_pair(evidence, module.IPC4Thresholds())

        self.assertEqual(
            decision.pair_status,
            "IPC4_TRAJECTORY_COMPONENT_HISTORY_HOLD",
        )
        self.assertEqual(decision.component_history_status, "HOLD")
        self.assertIn("COMPONENT_A_TOO_YOUNG", decision.reason_codes)
        self.assertIn("COMPONENT_A_TOO_SPARSE", decision.reason_codes)

    def test_pre_2020_large_pair_is_only_an_early_reference(self):
        module = _load_gates_module()
        evidence = self._evidence(
            module,
            origin_date=date(2019, 12, 31),
            code_a_first_observed_date=date(2010, 1, 1),
            code_b_first_observed_date=date(2010, 1, 1),
        )

        decision = module.evaluate_pair(evidence, module.IPC4Thresholds())

        self.assertEqual(
            decision.pair_status,
            "EARLY_LARGE_TRAJECTORY_REFERENCE",
        )
        self.assertIn("ORIGIN_BEFORE_STRICT_WINDOW", decision.reason_codes)

    def test_2025_origin_is_held_as_right_censored(self):
        module = _load_gates_module()
        evidence = self._evidence(module, origin_date=date(2025, 1, 1))

        decision = module.evaluate_pair(evidence, module.IPC4Thresholds())

        self.assertEqual(
            decision.pair_status,
            "IPC4_TRAJECTORY_RIGHT_CENSORED_HOLD",
        )
        self.assertIn("ORIGIN_AFTER_STRICT_WINDOW", decision.reason_codes)

    def test_recent_share_failure_is_independent_of_scale(self):
        module = _load_gates_module()
        evidence = self._evidence(module, recent_application_count=499)

        decision = module.evaluate_pair(evidence, module.IPC4Thresholds())

        self.assertEqual(
            decision.pair_status,
            "IPC4_TRAJECTORY_MEMBER_RECENCY_FAIL",
        )
        self.assertEqual(decision.member_recency_status, "FAIL")
        self.assertIn("RECENT_SHARE_TOO_LOW", decision.reason_codes)

    def test_inconsistent_application_counts_fail_closed(self):
        module = _load_gates_module()
        evidence = self._evidence(
            module,
            origin_application_count=100,
            follow_on_application_count=899,
        )

        with self.assertRaisesRegex(ValueError, "origin plus follow-on"):
            module.evaluate_pair(evidence, module.IPC4Thresholds())


if __name__ == "__main__":
    unittest.main()
