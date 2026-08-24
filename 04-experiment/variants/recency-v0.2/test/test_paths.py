import tempfile
import unittest
from pathlib import Path

import recency_test_bootstrap  # noqa: F401
from recency_domain.paths import assert_allowed_write_path


class PathIsolationTests(unittest.TestCase):
    def test_only_recency_v02_trees_are_writable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            allowed = root / "04-experiment/output/recency-v0.2/result.parquet"
            self.assertEqual(
                assert_allowed_write_path(root, allowed), allowed.resolve()
            )

            protected = root / "04-experiment/output/pilot-v0.1/result.parquet"
            with self.assertRaises(ValueError):
                assert_allowed_write_path(root, protected)

            old_code = root / "04-experiment/code/new.py"
            with self.assertRaises(ValueError):
                assert_allowed_write_path(root, old_code)


if __name__ == "__main__":
    unittest.main()
