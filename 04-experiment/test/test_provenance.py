import json
import sys
import tempfile
import unittest
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.provenance import (
    RUN_INPUT_PATHS,
    RUN_OUTPUT_FILES,
    RunIdentityMismatchError,
    assert_run_identity_compatible,
    current_run_identity,
    validate_run_manifest,
    write_run_manifest,
)


class RunManifestTests(unittest.TestCase):
    def test_can_bind_an_explicit_public_source_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self._write_project_skeleton(root)
            self._write_required_inputs(root)
            source_manifest = root / "examples/source-manifest.json"
            source_manifest.parent.mkdir(parents=True)
            source_manifest.write_text(
                json.dumps(
                    {
                        "files": [
                            {
                                "name": "fixture.zip",
                                "bytes": 1,
                                "md5": "0" * 32,
                                "zip_member": "fixture.tsv",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            output = root / "04-experiment/output/pilot-v0.1"
            output.mkdir(parents=True)
            for filename in RUN_OUTPUT_FILES:
                pq.write_table(pa.table({"value": [filename]}), output / filename)

            write_run_manifest(
                project_root=root,
                output_dir=output,
                include_inputs=True,
                source_manifest_path=source_manifest,
            )

            self.assertEqual(
                validate_run_manifest(
                    output_dir=output,
                    project_root=root,
                    source_manifest_path=source_manifest,
                ),
                [],
            )

    def test_binds_config_code_lock_source_manifest_and_output_hashes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self._write_project_skeleton(root)
            self._write_required_inputs(root)
            output = root / "04-experiment/output/pilot-v0.1"
            output.mkdir(parents=True)
            for filename in RUN_OUTPUT_FILES:
                pq.write_table(
                    pa.table({"value": [filename]}),
                    output / filename,
                )

            write_run_manifest(
                project_root=root,
                output_dir=output,
                include_inputs=True,
            )
            self.assertEqual(
                validate_run_manifest(output_dir=output, project_root=root),
                [],
            )

            pq.write_table(
                pa.table({"value": ["changed"]}),
                output / RUN_OUTPUT_FILES[-1],
            )
            issues = validate_run_manifest(output_dir=output, project_root=root)
            self.assertIn(
                f"RUN_MANIFEST_OUTPUT_HASH_MISMATCH:{RUN_OUTPUT_FILES[-1]}",
                issues,
            )

    def test_validation_rejects_a_manifest_without_the_required_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self._write_project_skeleton(root)
            output = root / "04-experiment/output/pilot-v0.1"
            output.mkdir(parents=True)
            for filename in RUN_OUTPUT_FILES:
                pq.write_table(pa.table({"value": [filename]}), output / filename)

            write_run_manifest(
                project_root=root,
                output_dir=output,
                include_inputs=False,
            )

            issues = validate_run_manifest(output_dir=output, project_root=root)
            self.assertIn("RUN_MANIFEST_REQUIRED_INPUTS_MISSING", issues)

    def test_identity_changes_when_the_frozen_config_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self._write_project_skeleton(root)
            before = current_run_identity(root)
            (root / "config/screening.toml").write_text(
                "threshold = 31\n", encoding="utf-8"
            )

            self.assertNotEqual(before, current_run_identity(root))

    def test_existing_manifest_blocks_overwrite_under_a_changed_spec(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self._write_project_skeleton(root)
            output = root / "04-experiment/output/pilot-v0.1"
            output.mkdir(parents=True)
            for filename in RUN_OUTPUT_FILES:
                pq.write_table(pa.table({"value": [1]}), output / filename)
            write_run_manifest(
                project_root=root,
                output_dir=output,
                include_inputs=False,
            )
            (root / "config/screening.toml").write_text(
                "threshold = 31\n", encoding="utf-8"
            )

            with self.assertRaises(RunIdentityMismatchError):
                assert_run_identity_compatible(
                    project_root=root,
                    output_dir=output,
                )

    def _write_project_skeleton(self, root: Path):
        (root / "config").mkdir(parents=True)
        (root / "04-experiment/code").mkdir(parents=True)
        (root / "03-data/raw/patentsview-2024").mkdir(parents=True)
        (root / "config/screening.toml").write_text(
            "threshold = 30\n", encoding="utf-8"
        )
        (root / "04-experiment/code/example.py").write_text(
            "VALUE = 1\n", encoding="utf-8"
        )
        (root / "uv.lock").write_text("version = 1\n", encoding="utf-8")
        (root / "03-data/raw/patentsview-2024/source-manifest.json").write_text(
            json.dumps({"files": []}), encoding="utf-8"
        )

    def _write_required_inputs(self, root: Path):
        for relative in RUN_INPUT_PATHS:
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.table({"value": [relative]}), path)


if __name__ == "__main__":
    unittest.main()
