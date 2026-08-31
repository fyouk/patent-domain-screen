from __future__ import annotations

from datetime import date
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


VARIANT_ROOT = Path(__file__).resolve().parents[1]
MAIN_PATH = VARIANT_ROOT / "code/main.py"


def _load_main():
    spec = importlib.util.spec_from_file_location("cn_main_group_cli", MAIN_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load main-group CLI")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MainGroupCLITests(unittest.TestCase):
    def test_code_binding_covers_runtime_implementation_and_lockfile(self):
        if not MAIN_PATH.is_file():
            self.fail("main-group CLI is missing")
        module = _load_main()

        binding = module._code_binding()

        names = {Path(row["path"]).name for row in binding}
        self.assertTrue(
            {
                "main.py",
                "bindings.py",
                "gates.py",
                "screen.py",
                "sources.py",
                "vintage.py",
                "global_tables.py",
                "wipo.py",
                "dates.py",
                "uv.lock",
            }.issubset(names)
        )
        self.assertTrue(all(len(row["sha256"]) == 64 for row in binding))

    def test_parser_accepts_auditable_threshold_overrides(self):
        if not MAIN_PATH.is_file():
            self.fail("main-group CLI is missing")
        module = _load_main()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = module._parser().parse_args(
                [
                    "screen",
                    "--runtime-root",
                    str(root / "runtime"),
                    "--wipo-root",
                    str(root / "wipo"),
                    "--result-name",
                    "main-group-results-approved",
                    "--global-name",
                    "global-bound-v1",
                    "--code-recent-start",
                    "2018-01-01",
                    "--recent-member-start",
                    "2021-01-01",
                    "--tier-a-total",
                    "750",
                    "--tier-a-recent",
                    "375",
                ]
            )
        thresholds = module._thresholds_from_args(args)
        self.assertEqual(thresholds.code_recent_start, date(2018, 1, 1))
        self.assertEqual(thresholds.recent_member_start, date(2021, 1, 1))
        self.assertEqual(thresholds.tier_a_total, 750)
        self.assertEqual(thresholds.tier_a_recent, 375)
        self.assertEqual(thresholds.max_legacy_pre_code_share, 0.15)
        self.assertEqual(args.result_name, "main-group-results-approved")
        self.assertEqual(args.global_name, "global-bound-v1")

        strict_args = module._parser().parse_args(
            [
                "screen",
                "--runtime-root",
                str(root / "runtime"),
                "--wipo-root",
                str(root / "wipo"),
                "--warning-blocking",
            ]
        )
        self.assertTrue(
            module._thresholds_from_args(
                strict_args
            ).warning_blocks_code_vintage
        )

        invalid_snapshot = SimpleNamespace(
            **{**vars(args), "snapshot_date": date(2026, 1, 1)}
        )
        with self.assertRaisesRegex(ValueError, "WIPO 2025.01"):
            module._thresholds_from_args(invalid_snapshot)


if __name__ == "__main__":
    unittest.main()
