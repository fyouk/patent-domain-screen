from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow.parquet as pq


VARIANT_ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = VARIANT_ROOT / "code"
sys.path.insert(0, str(CODE_ROOT))

from test_global_contract import RelocatableGlobalContractTests  # noqa: E402


def _load_main():
    path = CODE_ROOT / "main.py"
    spec = importlib.util.spec_from_file_location("cn_ipc4_cli_e2e", path)
    if spec is None or spec.loader is None:
        raise AssertionError("IPC4 CLI is not loadable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class IPC4CLIEndToEndTests(unittest.TestCase):
    def test_input_drift_before_publication_aborts_and_cleans_owned_staging(self):
        module = _load_main()
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            RelocatableGlobalContractTests()._write_contract(runtime)
            args = module._parser().parse_args(
                [
                    "screen",
                    "--runtime-root",
                    str(runtime),
                    "--global-name",
                    "global-bound",
                    "--result-name",
                    "ipc4-drift-fixture",
                ]
            )
            original = module.run_ipc4_screen

            def run_then_drift(**kwargs):
                result = original(**kwargs)
                ipc_path = Path(kwargs["patent_ipc_path"])
                table = pq.read_table(ipc_path)
                pq.write_table(table, ipc_path, compression="snappy")
                return result

            module.run_ipc4_screen = run_then_drift
            try:
                with self.assertRaisesRegex(
                    ValueError,
                    "global artifact metadata drift|input binding changed",
                ):
                    module._screen(args)
            finally:
                module.run_ipc4_screen = original

            self.assertFalse((runtime / "ipc4-drift-fixture").exists())
            self.assertFalse(
                (runtime / "ipc4-drift-fixture.receipt.json").exists()
            )
            self.assertEqual(list(runtime.glob(".ipc4-staging-*")), [])

    def test_screen_publishes_bound_result_and_resume_revalidates_it(self):
        module = _load_main()
        if not hasattr(module, "_screen"):
            self.fail("IPC4 CLI screen orchestration is missing")

        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            RelocatableGlobalContractTests()._write_contract(runtime)
            args = module._parser().parse_args(
                [
                    "screen",
                    "--runtime-root",
                    str(runtime),
                    "--global-name",
                    "global-bound",
                    "--result-name",
                    "ipc4-e2e-fixture",
                ]
            )

            first = module._screen(args)

            self.assertEqual(first.pair_count, 1)
            result_root = runtime / "ipc4-e2e-fixture"
            summary_path = result_root / "run-summary.json"
            receipt_path = runtime / "ipc4-e2e-fixture.receipt.json"
            internal_receipt_path = result_root / "result-receipt.json"
            self.assertTrue(summary_path.is_file())
            self.assertTrue(receipt_path.is_file())
            self.assertTrue(internal_receipt_path.is_file())
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertEqual(summary["configuration_identity"], "STRICT_PRE_DATA")
            self.assertEqual(summary["threshold_changes"], {})
            self.assertEqual(
                summary["capacity_limits"],
                {
                    "max_subclasses_per_application": 64,
                    "max_estimated_pair_memberships": 50_000_000,
                    "max_estimated_grant_pair_memberships": 50_000_000,
                },
            )
            self.assertEqual(
                summary["execution_resources"],
                {
                    "duckdb_threads": 6,
                    "duckdb_memory_limit": "8GB",
                    "max_temp_directory_size": "80GB",
                },
            )
            self.assertEqual(len(summary["artifacts"]), 13)

            resume_args = module._parser().parse_args(
                [
                    "screen",
                    "--runtime-root",
                    str(runtime),
                    "--global-name",
                    "global-bound",
                    "--result-name",
                    "ipc4-e2e-fixture",
                    "--resume",
                ]
            )
            receipt_path.unlink()
            resumed = module._screen(resume_args)
            self.assertEqual(resumed, first)
            self.assertTrue(receipt_path.is_file())

            with self.assertRaises(FileExistsError):
                module._screen(args)


if __name__ == "__main__":
    unittest.main()
