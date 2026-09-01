from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow.parquet as pq


VARIANT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = VARIANT_ROOT.parents[2]
CODE_ROOT = VARIANT_ROOT / "code"
MAIN = CODE_ROOT / "main.py"
sys.path.insert(0, str(CODE_ROOT))

from test_parent_binding import (  # noqa: E402
    create_parent_fixture,
    expected_parent_identity,
)


def _load_main():
    if not MAIN.is_file():
        raise AssertionError("component-proximity filter CLI is missing")
    spec = importlib.util.spec_from_file_location("ipc4_proximity_cli_test", MAIN)
    if spec is None or spec.loader is None:
        raise AssertionError("component-proximity filter CLI is not loadable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ProximityFilterCLITests(unittest.TestCase):
    def test_parser_and_code_binding_cover_the_frozen_variant(self):
        module = _load_main()
        args = module._parser().parse_args(
            [
                "filter",
                "--runtime-root",
                "/external/runtime",
                "--source-result-name",
                "ipc4-cooccurrence-trajectory-strict-v0.2",
                "--result-name",
                "ipc4-component-proximity-filter-v0.2",
                "--resume",
            ]
        )
        self.assertEqual(args.stage, "filter")
        self.assertTrue(args.resume)
        self.assertEqual(
            args.source_result_name,
            "ipc4-cooccurrence-trajectory-strict-v0.2",
        )
        paths = {row["path"] for row in module._code_binding()}
        self.assertIn(
            "04-experiment/variants/"
            "cn-ipc4-component-proximity-filter-v0.2/code/main.py",
            paths,
        )
        self.assertIn(
            "04-experiment/variants/"
            "cn-ipc4-component-proximity-filter-v0.2/"
            "code/cn_ipc4_proximity/filter.py",
            paths,
        )
        self.assertIn(
            "04-experiment/variants/"
            "cn-ipc4-component-proximity-filter-v0.2/filtering-spec.json",
            paths,
        )
        self.assertIn("pyproject.toml", paths)
        self.assertIn("uv.lock", paths)
        self.assertTrue(all(not Path(path).is_absolute() for path in paths))

    def test_publishes_bound_filter_result_and_recovers_sibling_receipt(self):
        module = _load_main()
        if not hasattr(module, "_filter_result"):
            self.fail("component-proximity CLI orchestration is missing")
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            parent_root = create_parent_fixture(module.bindings, runtime)
            module.PARENT_EXPECTATIONS = expected_parent_identity(
                module.bindings, runtime, parent_root
            )
            args = module._parser().parse_args(
                [
                    "filter",
                    "--runtime-root",
                    str(runtime),
                    "--source-result-name",
                    "ipc4-cooccurrence-trajectory-strict-v0.2",
                    "--result-name",
                    "ipc4-component-proximity-filter-v0.2",
                ]
            )

            first = module._filter_result(args)

            self.assertEqual(first.source_pair_count, 4)
            self.assertEqual(first.same_class_excluded_count, 1)
            self.assertEqual(first.retained_pair_count, 3)
            result_root = runtime / "ipc4-component-proximity-filter-v0.2"
            summary_path = result_root / "run-summary.json"
            internal_receipt = result_root / "result-receipt.json"
            sibling_receipt = runtime / "ipc4-component-proximity-filter-v0.2.receipt.json"
            self.assertTrue(summary_path.is_file())
            self.assertTrue(internal_receipt.is_file())
            self.assertTrue(sibling_receipt.is_file())
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertEqual(
                summary["schema_version"],
                "cn-ipc4-component-proximity-filter-v0.2/run-summary-1",
            )
            self.assertEqual(len(summary["artifacts"]), 9)
            retained = pq.read_table(result_root / "retained-pairs.parquet")
            self.assertEqual(retained.num_rows, 3)

            sibling_receipt.unlink()
            resume_args = module._parser().parse_args(
                [
                    "filter",
                    "--runtime-root",
                    str(runtime),
                    "--source-result-name",
                    "ipc4-cooccurrence-trajectory-strict-v0.2",
                    "--result-name",
                    "ipc4-component-proximity-filter-v0.2",
                    "--resume",
                ]
            )
            resumed = module._filter_result(resume_args)
            self.assertEqual(resumed, first)
            self.assertTrue(sibling_receipt.is_file())

            sibling_receipt.unlink()
            sibling_receipt.write_bytes(internal_receipt.read_bytes())
            with self.assertRaisesRegex(ValueError, "hard link"):
                module._filter_result(resume_args)

            internal_receipt.unlink()
            with self.assertRaisesRegex(ValueError, "internal receipt"):
                module._filter_result(resume_args)


if __name__ == "__main__":
    unittest.main()
