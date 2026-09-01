from __future__ import annotations

from datetime import date
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


VARIANT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = VARIANT_ROOT.parents[2]
MAIN = VARIANT_ROOT / "code/main.py"


def _load_main():
    if not MAIN.is_file():
        raise AssertionError("IPC4 screen CLI is missing")
    spec = importlib.util.spec_from_file_location("cn_ipc4_cli_test", MAIN)
    if spec is None or spec.loader is None:
        raise AssertionError("IPC4 screen CLI is not loadable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class IPC4CLITests(unittest.TestCase):
    def test_runtime_guard_rejects_file_and_directory_git_worktrees(self):
        module = _load_main()
        if not hasattr(module, "_require_external_runtime"):
            self.fail("all-worktree external-runtime guard is missing")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            linked_worktree = root / "linked-worktree"
            linked_worktree.mkdir()
            (linked_worktree / ".git").write_text(
                "gitdir: ../common.git/worktrees/linked\n",
                encoding="utf-8",
            )
            ordinary_worktree = root / "ordinary-worktree"
            (ordinary_worktree / ".git").mkdir(parents=True)
            paths = (
                PROJECT_ROOT / "runtime-placeholder",
                linked_worktree / "runtime-placeholder",
                ordinary_worktree / "runtime-placeholder",
            )
            for path in paths:
                with self.subTest(path=path):
                    with self.assertRaisesRegex(ValueError, "Git worktree"):
                        module._require_external_runtime(path)

    def test_parser_binds_capacity_limits(self):
        module = _load_main()
        parser = module._parser()
        destinations = {action.dest for action in parser._actions}
        for destination in (
            "max_subclasses_per_application",
            "max_estimated_pair_memberships",
            "max_estimated_grant_pair_memberships",
            "duckdb_threads",
            "duckdb_memory_limit",
            "max_temp_directory_size",
        ):
            if destination not in destinations:
                self.fail(f"capacity CLI option is missing: {destination}")
        args = parser.parse_args(
            [
                "screen",
                "--runtime-root",
                "/external/runtime",
                "--max-subclasses-per-application",
                "80",
                "--max-estimated-pair-memberships",
                "60000000",
                "--max-estimated-grant-pair-memberships",
                "70000000",
                "--duckdb-threads",
                "4",
                "--duckdb-memory-limit",
                "6GB",
                "--max-temp-directory-size",
                "70GB",
            ]
        )
        self.assertEqual(args.max_subclasses_per_application, 80)
        self.assertEqual(args.max_estimated_pair_memberships, 60_000_000)
        self.assertEqual(args.max_estimated_grant_pair_memberships, 70_000_000)
        self.assertEqual(args.duckdb_threads, 4)
        self.assertEqual(args.duckdb_memory_limit, "6GB")
        self.assertEqual(args.max_temp_directory_size, "70GB")

    def test_parser_accepts_bound_threshold_overrides_and_resume(self):
        module = _load_main()
        args = module._parser().parse_args(
            [
                "screen",
                "--runtime-root",
                "/external/runtime",
                "--global-name",
                "global-bound-v2",
                "--result-name",
                "ipc4-strict",
                "--resume",
                "--origin-start",
                "2020-02-01",
                "--tier-a-total",
                "1200",
                "--tier-a-follow-on",
                "600",
                "--tier-a-recent",
                "550",
                "--semantic-sample-per-stratum",
                "4",
            ]
        )

        thresholds = module._thresholds_from_args(args)

        self.assertEqual(args.stage, "screen")
        self.assertTrue(args.resume)
        self.assertEqual(thresholds.origin_start, date(2020, 2, 1))
        self.assertEqual(thresholds.tier_a_total, 1200)
        self.assertEqual(thresholds.tier_a_follow_on, 600)
        self.assertEqual(thresholds.tier_a_recent, 550)
        self.assertEqual(args.semantic_sample_per_stratum, 4)

    def test_thresholds_reject_nonmonotone_scale_tiers(self):
        module = _load_main()
        args = module._parser().parse_args(
            [
                "screen",
                "--runtime-root",
                "/external/runtime",
                "--tier-a-total",
                "100",
                "--tier-b-total",
                "500",
            ]
        )

        with self.assertRaisesRegex(ValueError, "monotone"):
            module._thresholds_from_args(args)

    def test_code_binding_is_repo_relative_and_covers_method_code_and_lock(self):
        module = _load_main()

        binding = module._code_binding()
        paths = {row["path"] for row in binding}

        self.assertIn(
            "04-experiment/variants/"
            "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/code/main.py",
            paths,
        )
        self.assertIn(
            "04-experiment/variants/"
            "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/"
            "code/cn_ipc4/screen.py",
            paths,
        )
        self.assertIn(
            "04-experiment/variants/"
            "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/"
            "screening-spec.json",
            paths,
        )
        self.assertIn(
            "04-experiment/variants/"
            "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/METHOD.md",
            paths,
        )
        self.assertIn("pyproject.toml", paths)
        self.assertIn("uv.lock", paths)
        self.assertTrue(all(not Path(path).is_absolute() for path in paths))


if __name__ == "__main__":
    unittest.main()
