from __future__ import annotations

from datetime import date
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class ResumeBindingTests(unittest.TestCase):
    def test_global_runtime_code_binding_covers_loaded_modules_and_lock(self):
        try:
            from main import _parser, _runtime_code_binding
        except (ImportError, AttributeError) as error:
            self.fail(f"global runtime code binding is missing: {error}")

        names = {Path(row["path"]).name for row in _runtime_code_binding()}
        self.assertTrue(
            {
                "main.py",
                "bindings.py",
                "global_tables.py",
                "rar_source.py",
                "source.py",
                "pyproject.toml",
                "uv.lock",
            }.issubset(names)
        )
        args = _parser().parse_args(
            [
                "global",
                "--source-archive",
                "/tmp/source.rar",
                "--runtime-root",
                "/tmp/runtime",
                "--global-name",
                "global-bound-v1",
            ]
        )
        self.assertEqual(args.global_name, "global-bound-v1")

    def test_changed_upstream_digest_is_rejected(self):
        try:
            from cn_single_pair.bindings import require_input_digest
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"resume input binding is missing: {error}")

        summary = {"input_digest": "a" * 64}

        with self.assertRaisesRegex(ValueError, "input binding drift"):
            require_input_digest(summary, "b" * 64)

    def test_screen_rejects_global_name_path_traversal_before_file_reads(self):
        from main import _screen

        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "global name"):
                _screen(Path(temporary), resume=False, global_name="../outside")

    def test_screen_resume_accepts_json_serialized_date_thresholds(self):
        from main import SCREENING_SPEC, _file_descriptor, _screen
        from cn_single_pair.bindings import canonical_digest
        from cn_single_pair.gates import ScreeningThresholds
        from cn_single_pair.screen import OUTPUT_FILES

        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            global_root = runtime / "global"
            results_root = runtime / "results"
            global_root.mkdir()
            results_root.mkdir()
            global_summary = global_root / "global-build-summary.json"
            patent_clock = global_root / "patent-clock.parquet"
            patent_ipc = global_root / "patent-ipc.parquet"
            global_summary.write_text("{}\n", encoding="utf-8")
            patent_clock.write_bytes(b"clock")
            patent_ipc.write_bytes(b"ipc")
            for name in OUTPUT_FILES:
                (results_root / name).write_bytes(name.encode("utf-8"))

            thresholds = ScreeningThresholds(
                origin_start=date(2020, 1, 1),
                min_component_prior_years=3,
                min_component_prior_grants=30,
                min_pair_grants=1000,
                watchlist_pair_grants=500,
                origin_end=date(2025, 11, 18),
            )
            threshold_payload = {
                "origin_start": "2020-01-01",
                "min_component_prior_years": 3,
                "min_component_prior_grants": 30,
                "min_pair_grants": 1000,
                "watchlist_pair_grants": 500,
                "origin_end": "2025-11-18",
            }
            input_binding = {
                "global_summary": _file_descriptor(global_summary),
                "patent_clock": _file_descriptor(patent_clock),
                "patent_ipc": _file_descriptor(patent_ipc),
                "screening_spec": _file_descriptor(SCREENING_SPEC),
                "thresholds": threshold_payload,
            }
            summary = {
                "schema_version": "cn-community-single-pair-v0.1/screen-summary-1",
                "run_status": "ONLY_EARLY_DOMAINS_NOW_MATURE_FOUND",
                "young_candidate_count": 0,
                "recent_history_hold_count": 0,
                "early_mature_count": 1,
                "watchlist_count": 0,
                "thresholds": threshold_payload,
                "input_digest": canonical_digest(input_binding),
                "input_binding": input_binding,
                "artifacts": [
                    _file_descriptor(results_root / name)
                    for name in sorted(OUTPUT_FILES)
                ],
            }
            (results_root / "run-summary.json").write_text(
                json.dumps(summary, ensure_ascii=False, default=str),
                encoding="utf-8",
            )

            resumed = _screen(runtime, resume=True)

            self.assertEqual(resumed.early_mature_count, 1)

    def test_cli_rejects_poisoned_runtime_before_source_inventory(self):
        from main import main

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_root = root / "source"
            runtime = root / "runtime"
            source_root.mkdir()
            runtime.mkdir()
            archive = source_root / "source.rar"
            archive_tool = root / "archive-tool"
            archive.write_bytes(b"archive")
            archive_tool.write_text("tool", encoding="utf-8")
            (runtime / "normalization-source-drift.json").write_text(
                "{}\n", encoding="utf-8"
            )
            arguments = [
                "main.py",
                "all",
                "--source-archive",
                str(archive),
                "--runtime-root",
                str(runtime),
                "--archive-tool",
                str(archive_tool),
                "--resume",
            ]

            with (
                patch.object(sys, "argv", arguments),
                patch("main._source_manifest") as source_inventory,
                self.assertRaisesRegex(RuntimeError, "poisoned"),
            ):
                main()
            source_inventory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
