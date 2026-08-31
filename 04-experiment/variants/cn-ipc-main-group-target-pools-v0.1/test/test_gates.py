from __future__ import annotations

from datetime import date
import sys
import unittest
from pathlib import Path


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class MainGroupGateTests(unittest.TestCase):
    def test_recent_classifying_code_and_recent_members_form_tier_a(self):
        try:
            from cn_main_group.gates import (
                MainGroupEvidence,
                MainGroupThresholds,
                evaluate_main_group,
            )
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"main-group gate feature is missing: {error}")

        evidence = MainGroupEvidence(
            ipc_main_group="G06N20",
            scheme_entry_type="K",
            entry_type_at_snapshot="K",
            first_classifying_date=date(2020, 1, 1),
            current_contiguous_classifying_start=date(2020, 1, 1),
            warning_applies=False,
            concordance_status="HISTORICAL_RCL_NOT_AUDITED",
            application_count=1_200,
            recent_application_count=800,
            legacy_pre_code_application_count=0,
        )

        decision = evaluate_main_group(evidence, MainGroupThresholds())

        self.assertEqual(decision.code_vintage_bucket, "VERY_RECENT_2020_PLUS")
        self.assertEqual(decision.code_vintage_status, "PASS")
        self.assertEqual(decision.lineage_status, "HOLD")
        self.assertEqual(decision.member_recency_status, "PASS")
        self.assertEqual(decision.scale_tier, "A")
        self.assertEqual(
            decision.pool_status, "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_A"
        )
        self.assertEqual(decision.reason_codes, ())
        self.assertEqual(
            decision.lineage_reason_codes, ("HISTORICAL_RCL_NOT_AUDITED",)
        )

    def test_discontinuous_classifying_history_holds_code_vintage_only(self):
        from cn_main_group.gates import (
            MainGroupEvidence,
            MainGroupThresholds,
            evaluate_main_group,
        )

        evidence = MainGroupEvidence(
            ipc_main_group="H10W10",
            scheme_entry_type="K",
            entry_type_at_snapshot="K",
            first_classifying_date=date(2017, 1, 1),
            current_contiguous_classifying_start=date(2021, 1, 1),
            warning_applies=False,
            concordance_status="HISTORICAL_RCL_NOT_AUDITED",
            application_count=700,
            recent_application_count=500,
            legacy_pre_code_application_count=0,
        )

        decision = evaluate_main_group(evidence, MainGroupThresholds())

        self.assertEqual(decision.code_vintage_status, "HOLD")
        self.assertEqual(decision.member_recency_status, "PASS")
        self.assertEqual(decision.scale_tier, "B")
        self.assertEqual(
            decision.pool_status, "IPC_MAIN_GROUP_CODE_VINTAGE_HOLD"
        )
        self.assertIn(
            "DISCONTINUOUS_CLASSIFYING_HISTORY", decision.reason_codes
        )

    def test_warning_is_lineage_hold_not_blocker_for_present_day_pool(self):
        from cn_main_group.gates import (
            MainGroupEvidence,
            MainGroupThresholds,
            evaluate_main_group,
        )

        evidence = MainGroupEvidence(
            ipc_main_group="G06N20",
            scheme_entry_type="K",
            entry_type_at_snapshot="K",
            first_classifying_date=date(2019, 1, 1),
            current_contiguous_classifying_start=date(2019, 1, 1),
            warning_applies=True,
            concordance_status="HISTORICAL_RCL_NOT_AUDITED",
            application_count=2_516,
            recent_application_count=1_811,
            legacy_pre_code_application_count=253,
        )

        decision = evaluate_main_group(
            evidence,
            MainGroupThresholds(max_legacy_pre_code_share=0.15),
        )

        self.assertEqual(decision.code_vintage_status, "PASS")
        self.assertEqual(decision.lineage_status, "HOLD")
        self.assertEqual(decision.member_recency_status, "PASS")
        self.assertEqual(decision.scale_tier, "A")
        self.assertEqual(
            decision.pool_status, "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_A"
        )
        self.assertEqual(decision.reason_codes, ())
        self.assertEqual(
            set(decision.lineage_reason_codes),
            {"RECLASSIFICATION_WARNING", "HISTORICAL_RCL_NOT_AUDITED"},
        )

        strict = evaluate_main_group(
            evidence,
            MainGroupThresholds(
                max_legacy_pre_code_share=0.10,
                warning_blocks_code_vintage=True,
            ),
        )
        self.assertEqual(strict.code_vintage_status, "HOLD")
        self.assertEqual(
            strict.pool_status, "IPC_MAIN_GROUP_CODE_VINTAGE_HOLD"
        )
        self.assertIn("RECLASSIFICATION_WARNING", strict.reason_codes)


if __name__ == "__main__":
    unittest.main()
