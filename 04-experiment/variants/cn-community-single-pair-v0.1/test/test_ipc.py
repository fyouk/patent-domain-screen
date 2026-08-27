from __future__ import annotations

import sys
import unittest
from pathlib import Path


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class IPCNormalizationTests(unittest.TestCase):
    def test_multivalue_field_normalizes_to_sorted_unique_main_groups(self):
        try:
            from cn_single_pair.ipc import normalize_ipc_field
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"IPC normalization feature is missing: {error}")

        result = normalize_ipc_field(
            " B22F 9/08 ; C22C 1/04 ; B22F9/08 "
        )

        self.assertEqual(result.main_groups, ("B22F9", "C22C1"))
        self.assertEqual(result.held_tokens, ())
        self.assertEqual(result.status, "PASS")


if __name__ == "__main__":
    unittest.main()
