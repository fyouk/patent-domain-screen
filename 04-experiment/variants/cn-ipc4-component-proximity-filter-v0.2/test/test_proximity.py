from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


VARIANT_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = VARIANT_ROOT / "code/cn_ipc4_proximity/proximity.py"


def _load_module():
    if not MODULE_PATH.is_file():
        raise AssertionError("structured IPC component-proximity filter is missing")
    spec = importlib.util.spec_from_file_location(
        "cn_ipc4_proximity_filter_test", MODULE_PATH
    )
    if spec is None or spec.loader is None:
        raise AssertionError("structured IPC component-proximity filter is not loadable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class StructuredIPCSubclassTests(unittest.TestCase):
    def test_parses_complete_subclass_into_hierarchy_fields(self):
        module = _load_module()

        parsed = module.parse_ipc_subclass("G06Q")

        self.assertEqual(parsed.section, "G")
        self.assertEqual(parsed.class_number, "06")
        self.assertEqual(parsed.subclass_letter, "Q")
        self.assertEqual(parsed.class_id, "G06")

    def test_rejects_unstructured_or_ambiguous_values(self):
        module = _load_module()
        invalid = (
            "G06",
            "G6Q",
            "G00Q",
            "G06Q10",
            "G06Q10/00",
            "g06Q",
            " G06Q",
            "G٠٦Q",
            "I06Q",
        )
        for value in invalid:
            with self.subTest(value=value):
                self.assertIsNone(module.parse_ipc_subclass(value))


class PairProximityDecisionTests(unittest.TestCase):
    def test_same_ipc_class_is_excluded(self):
        module = _load_module()

        for code_a, code_b, class_id in (
            ("G06F", "G06Q", "G06"),
            ("G06N", "G06V", "G06"),
            ("B29C", "B29L", "B29"),
        ):
            with self.subTest(pair=(code_a, code_b)):
                decision = module.classify_pair(code_a, code_b)
                self.assertEqual(decision.code_a_class, class_id)
                self.assertEqual(decision.code_b_class, class_id)
                self.assertEqual(decision.proximity_relation, "SAME_IPC_CLASS")
                self.assertEqual(
                    decision.filter_disposition,
                    "EXCLUDED_SAME_IPC_CLASS",
                )
                self.assertTrue(decision.proximity_excluded)
                self.assertFalse(decision.proximity_semantic_review_flag)
                self.assertTrue(decision.downstream_semantic_audit_required)
                self.assertEqual(
                    decision.reason_codes,
                    ("SAME_SECTION_AND_CLASS",),
                )

    def test_same_section_different_class_is_retained_for_semantic_review(self):
        module = _load_module()

        decision = module.classify_pair("G06Q", "G16H")

        self.assertEqual(
            decision.proximity_relation,
            "SAME_IPC_SECTION_DIFFERENT_CLASS",
        )
        self.assertEqual(
            decision.filter_disposition,
            "RETAINED_SEMANTIC_REVIEW_REQUIRED",
        )
        self.assertFalse(decision.proximity_excluded)
        self.assertTrue(decision.proximity_semantic_review_flag)
        self.assertTrue(decision.downstream_semantic_audit_required)
        self.assertEqual(
            decision.reason_codes,
            ("SAME_SECTION_DIFFERENT_CLASS",),
        )

    def test_cross_section_pair_is_structurally_retained(self):
        module = _load_module()

        decision = module.classify_pair("G06Q", "H02J")

        self.assertEqual(decision.proximity_relation, "CROSS_IPC_SECTION")
        self.assertEqual(
            decision.filter_disposition,
            "RETAINED_CROSS_SECTION",
        )
        self.assertFalse(decision.proximity_excluded)
        self.assertFalse(decision.proximity_semantic_review_flag)
        self.assertTrue(decision.downstream_semantic_audit_required)
        self.assertEqual(decision.reason_codes, ("DIFFERENT_SECTION",))
        self.assertEqual(
            decision.citation_qualification_status,
            "NOT_EVALUATED_BY_PROXIMITY_FILTER",
        )

    def test_invalid_or_unordered_pair_fails_closed(self):
        module = _load_module()

        invalid = module.classify_pair("G00F", "H02J")
        self.assertEqual(
            invalid.proximity_relation,
            "INVALID_STRUCTURED_IPC_SUBCLASS",
        )
        self.assertEqual(
            invalid.filter_disposition,
            "HOLD_INVALID_STRUCTURED_IPC",
        )
        self.assertTrue(invalid.proximity_excluded)
        self.assertEqual(invalid.reason_codes, ("STRUCTURED_PARSE_FAILED",))

        with self.assertRaisesRegex(ValueError, "code_a < code_b"):
            module.classify_pair("H02J", "G06Q")
        with self.assertRaisesRegex(ValueError, "code_a < code_b"):
            module.classify_pair("G06Q", "G06Q")


if __name__ == "__main__":
    unittest.main()
