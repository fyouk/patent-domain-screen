# ruff: noqa: I001

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import recency_test_bootstrap  # noqa: F401
import main as recency_main
from recency_domain.provenance import (
    current_run_identity,
    validate_sealed_baseline,
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class RecencyProvenanceTests(unittest.TestCase):
    def test_identity_hashes_only_variant_code_but_binds_sealed_artifacts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self._write_skeleton(root)
            before = current_run_identity(root)

            old_code = root / "04-experiment/code/old.py"
            old_code.write_text("CHANGED = True\n", encoding="utf-8")
            after_old_code_change = current_run_identity(root)
            self.assertEqual(
                before["variant_code_sha256"],
                after_old_code_change["variant_code_sha256"],
            )

            variant_code = root / "04-experiment/variants/recency-v0.2/code/new.py"
            variant_code.write_text("CHANGED = True\n", encoding="utf-8")
            after_variant_change = current_run_identity(root)
            self.assertNotEqual(
                before["variant_code_sha256"],
                after_variant_change["variant_code_sha256"],
            )

    def test_sealed_baseline_validation_rejects_any_artifact_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self._write_skeleton(root)
            expected = {
                relative: sha256(root / relative)
                for relative in (
                    "04-experiment/output/pilot-v0.1/run-manifest.json",
                    "04-experiment/output/pilot-v0.1/selection-manifest.json",
                    "05-writing/目标专利域识别报告.md",
                    "config/screening.toml",
                )
            }
            self.assertEqual(validate_sealed_baseline(root, expected), [])
            (root / "config/screening.toml").write_text("drift\n", encoding="utf-8")
            self.assertEqual(
                validate_sealed_baseline(root, expected),
                ["SEALED_BASELINE_HASH_MISMATCH:config/screening.toml"],
            )

    def test_freeze_check_rejects_coordinated_report_and_receipt_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self._write_skeleton(root)
            report_relative = "05-writing/目标专利域识别报告.md"
            (root / report_relative).write_text("tampered report\n", encoding="utf-8")
            baseline_path = (
                root / "04-experiment/variants/recency-v0.2/baseline-v0.1.json"
            )
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
            baseline["hashes"][report_relative] = sha256(root / report_relative)
            baseline_path.write_text(
                json.dumps(baseline, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            with (
                patch.object(recency_main, "PROJECT_ROOT", root),
                patch.object(
                    recency_main,
                    "CONFIG_PATH",
                    root / "config/screening-recency-v0.2.toml",
                ),
                patch.object(recency_main, "BASELINE_PATH", baseline_path),
                patch.object(recency_main, "validate_spec_lock", return_value=[]),
                patch.object(
                    recency_main, "load_and_validate_config", return_value=object()
                ),
            ):
                receipt = recency_main.freeze_check()

            self.assertEqual(receipt["status"], "FAIL")
            self.assertIn(
                f"SEALED_BASELINE_RECEIPT_HASH_MISMATCH:{report_relative}",
                receipt["issues"],
            )
            self.assertIn(
                f"SEALED_BASELINE_HASH_MISMATCH:{report_relative}",
                receipt["issues"],
            )

    def _write_skeleton(self, root: Path):
        files = {
            "config/screening.toml": "old config\n",
            "04-experiment/code/old.py": "OLD = True\n",
            "04-experiment/variants/recency-v0.2/code/new.py": "NEW = True\n",
            "03-data/raw/patentsview-2024/source-manifest.json": json.dumps(
                {"files": []}
            ),
            "04-experiment/output/pilot-v0.1/run-manifest.json": "run\n",
            "04-experiment/output/pilot-v0.1/selection-manifest.json": "selection\n",
            "05-writing/目标专利域识别报告.md": "report\n",
            "uv.lock": "lock\n",
        }
        for relative, content in files.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        baseline_paths = (
            "04-experiment/output/pilot-v0.1/run-manifest.json",
            "04-experiment/output/pilot-v0.1/selection-manifest.json",
            "05-writing/目标专利域识别报告.md",
            "config/screening.toml",
        )
        sealed_hashes = {
            relative: sha256(root / relative) for relative in baseline_paths
        }
        config = root / "config/screening-recency-v0.2.toml"
        config.write_text(
            "[spec]\n"
            'name = "recency-v0.2"\n\n'
            "[sealed_baseline]\n"
            'spec = "pilot-v0.1"\n'
            f'run_manifest_sha256 = "{sealed_hashes[baseline_paths[0]]}"\n'
            f'selection_manifest_sha256 = "{sealed_hashes[baseline_paths[1]]}"\n'
            f'report_sha256 = "{sealed_hashes[baseline_paths[2]]}"\n'
            f'screening_toml_sha256 = "{sealed_hashes[baseline_paths[3]]}"\n',
            encoding="utf-8",
        )
        baseline_path = root / "04-experiment/variants/recency-v0.2/baseline-v0.1.json"
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(
            json.dumps(
                {
                    "spec": "pilot-v0.1",
                    "hashes": sealed_hashes,
                    "final_validator": {"status": "PASS", "issues": []},
                    "selection_validator": {"status": "PASS", "issues": []},
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    unittest.main()
