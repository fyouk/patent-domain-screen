from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


VARIANT_ROOT = Path(__file__).resolve().parents[1]
IPC_MODULE = VARIANT_ROOT / "code/cn_ipc4/ipc.py"


def _load_ipc_module():
    if not IPC_MODULE.is_file():
        raise AssertionError("structured IPC subclass parser is missing")
    spec = importlib.util.spec_from_file_location("cn_ipc4_ipc", IPC_MODULE)
    if spec is None or spec.loader is None:
        raise AssertionError("structured IPC subclass parser is not loadable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CanonicalIPCSubclassTests(unittest.TestCase):
    def test_parses_subclass_only_after_validating_a_canonical_main_group(self):
        module = _load_ipc_module()

        self.assertEqual(module.canonical_ipc_subclass("G06N3"), "G06N")
        self.assertEqual(module.canonical_ipc_subclass("A01B1"), "A01B")
        self.assertEqual(module.canonical_ipc_subclass("H99Z9999"), "H99Z")

    def test_rejects_values_that_would_make_string_truncation_ambiguous(self):
        module = _load_ipc_module()

        invalid = (
            "G06N",
            "G06N0",
            "G06N03",
            "G6N3",
            "G00N3",
            "G06N10000",
            "G06N3/00",
            "G٠٦N3",
            "I06N3",
            " G06N3",
        )
        for value in invalid:
            with self.subTest(value=value):
                self.assertIsNone(module.canonical_ipc_subclass(value))


if __name__ == "__main__":
    unittest.main()
