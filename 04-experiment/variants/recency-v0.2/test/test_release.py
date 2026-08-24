# ruff: noqa: I001

import csv
import hashlib
import importlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq

import recency_test_bootstrap  # noqa: F401
from recency_domain.wipo_sources import WIPO_SOURCE_SPECS, WipoSourceSpec

release = importlib.import_module("recency_domain.release")
CORE_RECEIPT_STAGES = release.CORE_RECEIPT_STAGES
FINAL_OUTPUT_FILES = release.FINAL_OUTPUT_FILES
RUN_ARTIFACT_FILES = release.RUN_ARTIFACT_FILES
ReleaseValidationError = release.ReleaseValidationError
create_release_staging = release.create_release_staging
publish_staged_release = release.publish_staged_release
stage_run_artifacts = release.stage_run_artifacts
stage_selection_summary = release.stage_selection_summary
validate_run_manifest = release.validate_run_manifest
validate_selection_manifest = release.validate_selection_manifest
write_run_manifest = release.write_run_manifest
write_selection_manifest = release.write_selection_manifest

SPEC = "recency-v0.2"
NO_TARGET = "NO_RECENT_TARGET_FOUND_UNDER_RECENCY_V0.2"

TEST_WIPO_SOURCE_SPECS = tuple(
    WipoSourceSpec(
        source_id=spec.source_id,
        local_relative_path=spec.local_relative_path,
        member=spec.member,
        expected_md5=hashlib.md5(
            ((spec.source_id + "\n") * 64).encode(), usedforsecurity=False
        ).hexdigest(),
        source_url=spec.source_url,
    )
    for spec in WIPO_SOURCE_SPECS
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _csv_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


class ReleaseFixture:
    def __init__(self, root: Path):
        self.root = root
        self.source_dir = root / "06-runtime/recency-v0.2/release-source"
        self.output_dir = root / "04-experiment/output/recency-v0.2"
        self.report_path = root / "05-writing/目标专利域识别报告-recency-v0.2.md"
        self.selection_source = root / "06-runtime/recency-v0.2/selection-summary.json"
        self._write_project_inputs()
        self._write_run_sources()
        self.receipts = {
            stage: {
                "spec_version": SPEC,
                "stage": stage,
                "status": "PASS",
                "issues": [],
            }
            for stage in CORE_RECEIPT_STAGES
        }
        self.receipts["validate-version-audit"]["wipo_sources"] = {
            "schema_version": "wipo-source-receipt-v1",
            "status": "PASS",
            "issues": [],
            "target_edition": "2024.01",
            "sources": self.wipo_sources,
        }

    def _write_project_inputs(self) -> None:
        files = {
            "04-experiment/variants/recency-v0.2/METHOD.md": "# frozen method\n",
            "04-experiment/variants/recency-v0.2/code/dummy.py": "VALUE = 1\n",
            "04-experiment/sql/export-selected-target-recency-v0.2.sql": (
                "SELECT * FROM read_parquet('04-experiment/output/recency-v0.2/"
                "candidate_assessment.parquet')\n"
            ),
            "uv.lock": "lock\n",
            "config/screening.toml": "sealed config\n",
            "04-experiment/output/pilot-v0.1/run-manifest.json": "sealed run\n",
            "04-experiment/output/pilot-v0.1/selection-manifest.json": "sealed selection\n",
            "05-writing/目标专利域识别报告.md": "sealed report\n",
        }
        for relative, content in files.items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

        method = self.root / "04-experiment/variants/recency-v0.2/METHOD.md"
        raw_dir = self.root / "03-data/raw/patentsview-2024"
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw_specs = (
            ("source-contract.json", "g_ipc_at_issue.tsv.zip", "g_ipc_at_issue.tsv"),
            ("patent-source-contract.json", "g_patent.tsv.zip", "g_patent.tsv"),
            (
                "citation-source-contract.json",
                "g_us_patent_citation.tsv.zip",
                "g_us_patent_citation.tsv",
            ),
        )
        source_files = []
        contract_root = self.root / "04-experiment/variants/recency-v0.2"
        for contract_name, filename, member in raw_specs:
            raw_path = raw_dir / filename
            raw_path.write_bytes((filename + "\n").encode())
            md5 = hashlib.md5(raw_path.read_bytes()).hexdigest()
            contract = {
                "spec_version": SPEC,
                "filename": filename,
                "bytes": raw_path.stat().st_size,
                "md5": md5,
                "zip_member": member,
                "source_manifest": "03-data/raw/patentsview-2024/source-manifest.json",
                "required_exact_columns": ["patent_id"],
            }
            _write_json(contract_root / contract_name, contract)
            source_files.append(
                {
                    "name": filename,
                    "bytes": raw_path.stat().st_size,
                    "md5": md5,
                    "zip_member": member,
                    "required_columns": ["patent_id"],
                }
            )
        _write_json(
            raw_dir / "source-manifest.json",
            {
                "snapshot_date": "2024-12-31",
                "files": source_files,
            },
        )

        processed = self.root / "03-data/processed/pv-2024-12-31/v1"
        for filename in (
            "source_application.parquet",
            "source_patent.parquet",
            "source_ipc_at_issue.parquet",
            "patent_clock.parquet",
            "patent_ipc_main_group.parquet",
            "pair_stats_basic.parquet",
        ):
            path = processed / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.table({"id": [filename]}), path)

        pilot_run_manifest = (
            self.root / "04-experiment/output/pilot-v0.1/run-manifest.json"
        )
        _write_json(
            pilot_run_manifest,
            {
                "schema_version": 1,
                "spec_version": "pilot-v0.1",
                "identity": {
                    "source_manifest_sha256": _sha256(raw_dir / "source-manifest.json")
                },
                "source_contracts": source_files,
                "inputs": {
                    path.relative_to(self.root).as_posix(): {
                        "bytes": path.stat().st_size,
                        "rows": pq.ParquetFile(path).metadata.num_rows,
                        "sha256": _sha256(path),
                    }
                    for path in sorted(processed.glob("*.parquet"))
                },
            },
        )
        baseline_paths = (
            "04-experiment/output/pilot-v0.1/run-manifest.json",
            "04-experiment/output/pilot-v0.1/selection-manifest.json",
            "05-writing/目标专利域识别报告.md",
            "config/screening.toml",
        )
        sealed_hashes = {
            relative: _sha256(self.root / relative) for relative in baseline_paths
        }
        config = self.root / "config/screening-recency-v0.2.toml"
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
        _write_json(
            self.root / "config/screening-recency-v0.2.lock.json",
            {
                "schema_version": 1,
                "spec_version": SPEC,
                "state": "FROZEN",
                "config_sha256": _sha256(config),
                "method_sha256": _sha256(method),
                "method_path": "04-experiment/variants/recency-v0.2/METHOD.md",
            },
        )
        _write_json(
            self.root / "04-experiment/variants/recency-v0.2/baseline-v0.1.json",
            {
                "spec": "pilot-v0.1",
                "hashes": sealed_hashes,
                "final_validator": {"status": "PASS", "issues": []},
                "selection_validator": {"status": "PASS", "issues": []},
            },
        )
        runtime = self.root / "06-runtime/recency-v0.2"
        runtime.mkdir(parents=True, exist_ok=True)
        pq.write_table(
            pa.table({"patent_id": ["1"]}), runtime / "all_grant_clock.parquet"
        )
        _write_json(runtime / "structure-receipt.json", {"status": "PASS"})
        _write_json(runtime / "ipc-detail-receipt.json", {"status": "PASS"})

        self.wipo_sources = []
        for spec in TEST_WIPO_SOURCE_SPECS:
            source_id = spec.source_id
            member = spec.member
            path = self.root / spec.local_relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            member_bytes = ((source_id + "\n") * 64).encode()
            with zipfile.ZipFile(
                path,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
            ) as archive:
                archive.writestr(member, member_bytes)
            md5 = hashlib.md5(member_bytes).hexdigest()
            self.wipo_sources.append(
                {
                    "source_id": source_id,
                    "local_relative_path": path.relative_to(self.root).as_posix(),
                    "member": member,
                    "bytes": path.stat().st_size,
                    "zip_sha256": _sha256(path),
                    "actual_md5": md5,
                    "expected_md5": md5,
                    "source_url": spec.source_url,
                    "accessed_on": "2026-08-09",
                }
            )
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        self.report_path.write_text("# no recent target\n", encoding="utf-8")

    def _assessment_table(self, *, numeric: bool = False) -> pa.Table:
        status = "RECENT_NUMERIC_PASS" if numeric else "RECENT_STRUCTURAL_CANDIDATE"
        return pa.table(
            {
                "code_a": ["A01B1"],
                "code_b": ["A01C1"],
                "numeric_gate_pass": [numeric],
                "status": [status],
                "semantic_audit_status": [
                    "NOT_APPLICABLE_NO_NUMERIC_PASS" if not numeric else "PENDING"
                ],
            }
        )

    def _write_csv(self, parquet_path: Path, csv_path: Path) -> None:
        table = pq.read_table(parquet_path)
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        with csv_path.open("w", encoding="utf-8", newline="") as target:
            writer = csv.writer(target)
            writer.writerow(table.column_names)
            for row in table.to_pylist():
                writer.writerow([_csv_value(row[name]) for name in table.column_names])

    def _write_run_sources(self, *, numeric: bool = False) -> None:
        self.source_dir.mkdir(parents=True, exist_ok=True)
        assessment = self._assessment_table(numeric=numeric)
        generic = pa.table({"id": [1]})
        for filename in RUN_ARTIFACT_FILES:
            path = self.source_dir / filename
            if (
                filename == "candidate_assessment.parquet"
                or filename == "primary_ranking.parquet"
            ):
                pq.write_table(assessment, path)
            elif filename in {
                "numeric_pass_shortlist.parquet",
                "citation_not_mature_candidates.parquet",
            }:
                pq.write_table(
                    assessment.slice(
                        0, 1 if numeric and filename.startswith("numeric") else 0
                    ),
                    path,
                )
            elif filename.endswith(".parquet"):
                pq.write_table(generic, path)
        for stem in (
            "primary_ranking",
            "numeric_pass_shortlist",
            "citation_not_mature_candidates",
        ):
            self._write_csv(
                self.source_dir / f"{stem}.parquet",
                self.source_dir / f"{stem}.csv",
            )
        _write_json(
            self.source_dir / "run-summary.json",
            {
                "schema_version": "recency-run-summary-v1",
                "spec_version": SPEC,
                "snapshot_date": "2024-12-31",
                "run_status": NO_TARGET if not numeric else None,
                "audit_queue_exhausted": not numeric,
                "selected_target": None,
                "semantic_audit_reason": (
                    "NUMERIC_PASS_QUEUE_EMPTY" if not numeric else "PENDING"
                ),
                "counts": {
                    "numeric_pass_pairs": 0 if not numeric else 1,
                    "boundary_audited_candidates": 0,
                },
            },
        )

    def run_sources(self) -> dict[str, Path]:
        return {name: self.source_dir / name for name in RUN_ARTIFACT_FILES}

    def stage_valid_run(self) -> Path:
        staging = create_release_staging(self.output_dir)
        stage_run_artifacts(staging, self.run_sources())
        write_run_manifest(
            project_root=self.root,
            staging_dir=staging,
            core_receipts=self.receipts,
        )
        return staging

    def write_valid_selection_summary(self) -> None:
        _write_json(
            self.selection_source,
            {
                "schema_version": "recency-selection-summary-v1",
                "spec_version": SPEC,
                "run_status": NO_TARGET,
                "numeric_pass_count": 0,
                "audit_queue_exhausted": True,
                "selected_pair": None,
                "report_path": "05-writing/目标专利域识别报告-recency-v0.2.md",
            },
        )


class RecencyReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._wipo_specs_patch = mock.patch.object(
            release,
            "WIPO_SOURCE_SPECS",
            TEST_WIPO_SOURCE_SPECS,
            create=True,
        )
        cls._wipo_specs_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls._wipo_specs_patch.stop()

    def test_accepts_member_md5_distinct_from_zip_container_md5(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            source = fixture.wipo_sources[0]
            archive = fixture.root / source["local_relative_path"]
            self.assertNotEqual(
                source["actual_md5"], hashlib.md5(archive.read_bytes()).hexdigest()
            )
            staging = fixture.stage_valid_run()
            self.assertEqual(
                validate_run_manifest(fixture.root, staging, stage="run"), []
            )

    def test_rejects_processed_drift_from_sealed_v01_run_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            processed = (
                fixture.root
                / "03-data/processed/pv-2024-12-31/v1/pair_stats_basic.parquet"
            )
            pq.write_table(pa.table({"id": ["coordinated-drift"]}), processed)
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            with self.assertRaisesRegex(
                ReleaseValidationError,
                "SEALED_V01_PROCESSED_INPUT_MISMATCH",
            ):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_run_manifest_binds_the_published_output_sql(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            sql_path = (
                fixture.root
                / "04-experiment/sql/export-selected-target-recency-v0.2.sql"
            )
            sql_path.write_text("SELECT 'tampered'\n", encoding="utf-8")
            self.assertIn(
                "RUN_MANIFEST_DEFINITIONS_MISMATCH",
                validate_run_manifest(fixture.root, staging, stage="run"),
            )

    def test_rejects_coordinated_raw_contract_and_manifest_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            filename = "g_us_patent_citation.tsv.zip"
            raw = fixture.root / "03-data/raw/patentsview-2024" / filename
            raw.write_bytes(b"x" * raw.stat().st_size)
            changed_md5 = hashlib.md5(raw.read_bytes()).hexdigest()
            contract_path = (
                fixture.root
                / "04-experiment/variants/recency-v0.2/citation-source-contract.json"
            )
            contract = json.loads(contract_path.read_text(encoding="utf-8"))
            contract["md5"] = changed_md5
            _write_json(contract_path, contract)
            source_manifest_path = (
                fixture.root / "03-data/raw/patentsview-2024/source-manifest.json"
            )
            source_manifest = json.loads(
                source_manifest_path.read_text(encoding="utf-8")
            )
            for item in source_manifest["files"]:
                if item["name"] == filename:
                    item["md5"] = changed_md5
            _write_json(source_manifest_path, source_manifest)
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            with self.assertRaisesRegex(
                ReleaseValidationError,
                "SEALED_V01_(SOURCE_MANIFEST|RAW_SOURCE)_MISMATCH",
            ):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_stages_run_in_sibling_directory_and_refuses_existing_destination(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = create_release_staging(fixture.output_dir)
            self.assertEqual(staging.parent, fixture.output_dir.parent.absolute())
            self.assertTrue(staging.name.startswith(".recency-v0.2.staging-"))
            fixture.output_dir.mkdir(parents=True)
            with self.assertRaises(FileExistsError):
                create_release_staging(fixture.output_dir)

    def test_run_and_selection_manifests_validate_exact_stage_allowlists(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            self.assertEqual(
                validate_run_manifest(fixture.root, staging, stage="run"), []
            )
            self.assertEqual(
                {path.name for path in staging.iterdir()},
                set(RUN_ARTIFACT_FILES) | {"run-manifest.json"},
            )

            fixture.write_valid_selection_summary()
            stage_selection_summary(staging, fixture.selection_source)
            write_selection_manifest(project_root=fixture.root, staging_dir=staging)
            self.assertEqual(validate_selection_manifest(fixture.root, staging), [])
            self.assertEqual(
                {path.name for path in staging.iterdir()}, set(FINAL_OUTPUT_FILES)
            )

            published = publish_staged_release(
                project_root=fixture.root,
                staging_dir=staging,
                output_dir=fixture.output_dir,
            )
            self.assertEqual(published, fixture.output_dir.absolute())
            self.assertFalse(staging.exists())
            self.assertEqual(validate_selection_manifest(fixture.root, published), [])

    def test_publish_race_never_replaces_a_concurrently_created_destination(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            fixture.write_valid_selection_summary()
            stage_selection_summary(staging, fixture.selection_source)
            write_selection_manifest(project_root=fixture.root, staging_dir=staging)
            original_validate = release.validate_selection_manifest

            def validate_then_race(project_root, output_dir):
                issues = original_validate(project_root, output_dir)
                fixture.output_dir.mkdir(parents=True)
                return issues

            with (
                mock.patch.object(
                    release,
                    "validate_selection_manifest",
                    side_effect=validate_then_race,
                ),
                self.assertRaises(FileExistsError),
            ):
                publish_staged_release(
                    project_root=fixture.root,
                    staging_dir=staging,
                    output_dir=fixture.output_dir,
                )
            self.assertTrue(staging.is_dir())
            self.assertTrue(fixture.output_dir.is_dir())

    def test_manifest_write_race_never_replaces_a_concurrently_created_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "run-manifest.json"
            real_named_temporary = release.tempfile.NamedTemporaryFile

            class RacingHandle:
                def __init__(self, handle):
                    self._handle = handle
                    self.name = handle.name

                def __getattr__(self, name):
                    return getattr(self._handle, name)

                def __enter__(self):
                    self._handle.__enter__()
                    return self

                def __exit__(self, *arguments):
                    result = self._handle.__exit__(*arguments)
                    destination.write_text("racer\n", encoding="utf-8")
                    return result

            def racing_named_temporary(*arguments, **keywords):
                return RacingHandle(real_named_temporary(*arguments, **keywords))

            with (
                mock.patch.object(
                    release.tempfile,
                    "NamedTemporaryFile",
                    side_effect=racing_named_temporary,
                ),
                self.assertRaises(FileExistsError),
            ):
                release._atomic_json(destination, {"valid": True})
            self.assertEqual(destination.read_text(encoding="utf-8"), "racer\n")

    def test_rejects_hash_tampering_missing_and_unexpected_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            (staging / "primary_ranking.csv").write_text("changed\n", encoding="utf-8")
            issues = validate_run_manifest(fixture.root, staging, stage="run")
            self.assertIn("RUN_OUTPUT_HASH_MISMATCH:primary_ranking.csv", issues)

            (staging / "citation_hits.parquet").unlink()
            (staging / "unexpected.txt").write_text("extra\n", encoding="utf-8")
            issues = validate_run_manifest(fixture.root, staging, stage="run")
            self.assertIn("RUN_STAGE_FILE_MISSING:citation_hits.parquet", issues)
            self.assertIn("RUN_STAGE_UNEXPECTED_FILE:unexpected.txt", issues)

    def test_rejects_csv_cell_drift_even_before_manifest_is_written(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            path = fixture.source_dir / "primary_ranking.csv"
            with path.open(encoding="utf-8", newline="") as source:
                rows = list(csv.reader(source))
            rows[1][0] = "TAMPERED"
            with path.open("w", encoding="utf-8", newline="") as target:
                csv.writer(target, lineterminator="\n").writerows(rows)
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            with self.assertRaisesRegex(
                ReleaseValidationError, "CSV_CONTENT_MISMATCH:primary_ranking.csv"
            ):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_rejects_same_named_directory_in_place_of_required_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            target = staging / "citation_hits.parquet"
            target.unlink()
            target.mkdir()
            self.assertIn(
                "RUN_STAGE_FILE_MISSING:citation_hits.parquet",
                validate_run_manifest(fixture.root, staging, stage="run"),
            )

    def test_rejects_parquet_row_descriptor_tampering(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            manifest_path = staging / "run-manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["outputs"]["structural_candidates.parquet"]["rows"] += 1
            _write_json(manifest_path, manifest)
            self.assertIn(
                "RUN_OUTPUT_ROWS_MISMATCH:structural_candidates.parquet",
                validate_run_manifest(fixture.root, staging, stage="run"),
            )

    def test_rejects_false_no_target_status_count_and_selected_target(self):
        mutations = (
            lambda summary: summary["counts"].__setitem__("numeric_pass_pairs", 1),
            lambda summary: summary.__setitem__(
                "run_status", "RECENT_BOUNDARY_AUDITED_CANDIDATE"
            ),
            lambda summary: summary.__setitem__(
                "selected_target", {"code_a": "X", "code_b": "Y"}
            ),
            lambda summary: summary.__setitem__("audit_queue_exhausted", False),
        )
        for mutate in mutations:
            with (
                self.subTest(mutate=mutate),
                tempfile.TemporaryDirectory() as temporary,
            ):
                fixture = ReleaseFixture(Path(temporary))
                summary_path = fixture.source_dir / "run-summary.json"
                summary = json.loads(summary_path.read_text(encoding="utf-8"))
                mutate(summary)
                _write_json(summary_path, summary)
                staging = create_release_staging(fixture.output_dir)
                stage_run_artifacts(staging, fixture.run_sources())
                with self.assertRaises(ReleaseValidationError):
                    write_run_manifest(
                        project_root=fixture.root,
                        staging_dir=staging,
                        core_receipts=fixture.receipts,
                    )

    def test_audit_queue_exhausted_is_rejected_when_numeric_queue_is_nonempty(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            fixture._write_run_sources(numeric=True)
            summary_path = fixture.source_dir / "run-summary.json"
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            summary["audit_queue_exhausted"] = True
            _write_json(summary_path, summary)
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            with self.assertRaisesRegex(
                ReleaseValidationError,
                "AUDIT_QUEUE_EXHAUSTED_WITH_NONEMPTY_NUMERIC_QUEUE",
            ):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_rejects_status_flag_and_semantic_state_contradiction(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            pq.write_table(
                pa.table(
                    {
                        "code_a": ["A01B1"],
                        "code_b": ["A01C1"],
                        "numeric_gate_pass": [False],
                        "status": ["RECENT_NUMERIC_PASS"],
                        "semantic_audit_status": ["PENDING"],
                    }
                ),
                fixture.source_dir / "candidate_assessment.parquet",
            )
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            with self.assertRaisesRegex(
                ReleaseValidationError, "ASSESSMENT_TERMINAL_STATE_CONTRADICTION"
            ):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_rejects_invalid_or_nonexact_core_receipt_map(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            fixture.receipts["validate-citation"]["status"] = "FAIL"
            fixture.receipts["validate-citation"]["issues"] = ["tampered"]
            fixture.receipts["extra-stage"] = {
                "spec_version": SPEC,
                "stage": "extra-stage",
                "status": "PASS",
                "issues": [],
            }
            with self.assertRaises(ReleaseValidationError):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_rejects_duplicate_wipo_source_and_live_md5_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            wipo = fixture.receipts["validate-version-audit"]["wipo_sources"]
            wipo["sources"].append(dict(wipo["sources"][0]))
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            with self.assertRaisesRegex(
                ReleaseValidationError, "WIPO_RECEIPT_SOURCE_ALLOWLIST_MISMATCH"
            ):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_rejects_wipo_absolute_or_symlink_path_escape(self):
        for use_symlink in (False, True):
            with (
                self.subTest(use_symlink=use_symlink),
                tempfile.TemporaryDirectory() as temporary,
            ):
                fixture = ReleaseFixture(Path(temporary))
                external = fixture.root.parent / f"external-{fixture.root.name}.zip"
                external.write_bytes(b"external\n")
                source = fixture.receipts["validate-version-audit"]["wipo_sources"][
                    "sources"
                ][0]
                if use_symlink:
                    link = (
                        fixture.root
                        / "06-runtime/recency-v0.2/wipo-2024.01/escaped.zip"
                    )
                    link.symlink_to(external)
                    source["local_relative_path"] = link.relative_to(
                        fixture.root
                    ).as_posix()
                else:
                    source["local_relative_path"] = str(external)
                source["bytes"] = external.stat().st_size
                source["zip_sha256"] = _sha256(external)
                md5 = hashlib.md5(external.read_bytes()).hexdigest()
                source["actual_md5"] = md5
                source["expected_md5"] = md5
                staging = create_release_staging(fixture.output_dir)
                stage_run_artifacts(staging, fixture.run_sources())
                with self.assertRaisesRegex(
                    ReleaseValidationError, "WIPO_SOURCE_PATH_INVALID:scheme_en"
                ):
                    write_run_manifest(
                        project_root=fixture.root,
                        staging_dir=staging,
                        core_receipts=fixture.receipts,
                    )
                external.unlink()

        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            source = fixture.receipts["validate-version-audit"]["wipo_sources"][
                "sources"
            ][0]
            path = fixture.root / source["local_relative_path"]
            path.write_bytes(b"x" * path.stat().st_size)
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            with self.assertRaisesRegex(
                ReleaseValidationError, "WIPO_SOURCE_ZIP_INVALID:scheme_en"
            ):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_rejects_same_size_raw_zip_md5_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            path = (
                fixture.root
                / "03-data/raw/patentsview-2024/g_us_patent_citation.tsv.zip"
            )
            path.write_bytes(b"x" * path.stat().st_size)
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            with self.assertRaisesRegex(
                ReleaseValidationError,
                "RAW_FILE_MD5_MISMATCH:g_us_patent_citation.tsv.zip",
            ):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_rejects_raw_contract_filename_path_escape(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            contract_path = (
                fixture.root
                / "04-experiment/variants/recency-v0.2/source-contract.json"
            )
            contract = json.loads(contract_path.read_text(encoding="utf-8"))
            contract["filename"] = "../../../../external.zip"
            _write_json(contract_path, contract)
            source_manifest_path = (
                fixture.root / "03-data/raw/patentsview-2024/source-manifest.json"
            )
            source_manifest = json.loads(
                source_manifest_path.read_text(encoding="utf-8")
            )
            source_manifest["files"][0]["name"] = contract["filename"]
            _write_json(source_manifest_path, source_manifest)
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            with self.assertRaisesRegex(
                ReleaseValidationError, "RAW_CONTRACT_PATH_INVALID"
            ):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_binds_each_core_receipt_by_canonical_hash(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            manifest_path = staging / "run-manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(
                set(manifest["core_receipt_hashes"]), set(CORE_RECEIPT_STAGES)
            )
            manifest["core_receipt_hashes"]["validate-citation"] = "0" * 64
            _write_json(manifest_path, manifest)
            self.assertIn(
                "CORE_RECEIPT_HASH_MISMATCH:validate-citation",
                validate_run_manifest(fixture.root, staging, stage="run"),
            )

    def test_rejects_nonexact_sealed_baseline_hash_set(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            baseline_path = (
                fixture.root / "04-experiment/variants/recency-v0.2/baseline-v0.1.json"
            )
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
            baseline["hashes"].pop("config/screening.toml")
            _write_json(baseline_path, baseline)
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())
            with self.assertRaisesRegex(
                ReleaseValidationError, "SEALED_BASELINE_HASH_ALLOWLIST_MISMATCH"
            ):
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

    def test_rejects_coordinated_sealed_report_and_receipt_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            report_relative = "05-writing/目标专利域识别报告.md"
            report = fixture.root / report_relative
            report.write_text("coordinated tamper\n", encoding="utf-8")
            baseline_path = (
                fixture.root / "04-experiment/variants/recency-v0.2/baseline-v0.1.json"
            )
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
            baseline["hashes"][report_relative] = _sha256(report)
            _write_json(baseline_path, baseline)
            staging = create_release_staging(fixture.output_dir)
            stage_run_artifacts(staging, fixture.run_sources())

            with self.assertRaises(ReleaseValidationError) as raised:
                write_run_manifest(
                    project_root=fixture.root,
                    staging_dir=staging,
                    core_receipts=fixture.receipts,
                )

            message = str(raised.exception)
            self.assertIn(
                f"SEALED_BASELINE_RECEIPT_HASH_MISMATCH:{report_relative}", message
            )
            self.assertIn(f"SEALED_BASELINE_HASH_MISMATCH:{report_relative}", message)

    def test_rejects_forged_wipo_source_url_member_and_access_date(self):
        cases = (
            (
                "source_url",
                "https://example.invalid/forged.zip",
                "WIPO_SOURCE_URL_MISMATCH",
            ),
            ("member", "forged.xml", "WIPO_SOURCE_MEMBER_MISMATCH"),
            ("accessed_on", None, "WIPO_SOURCE_ACCESSED_ON_MISMATCH"),
            (
                "accessed_on",
                "2026-08-08",
                "WIPO_SOURCE_ACCESSED_ON_MISMATCH",
            ),
        )
        for field, value, issue in cases:
            with (
                self.subTest(field=field, value=value),
                tempfile.TemporaryDirectory() as temporary,
            ):
                fixture = ReleaseFixture(Path(temporary))
                source = fixture.receipts["validate-version-audit"]["wipo_sources"][
                    "sources"
                ][0]
                if value is None:
                    source.pop(field)
                else:
                    source[field] = value
                staging = create_release_staging(fixture.output_dir)
                stage_run_artifacts(staging, fixture.run_sources())

                with self.assertRaisesRegex(
                    ReleaseValidationError, f"{issue}:scheme_en"
                ):
                    write_run_manifest(
                        project_root=fixture.root,
                        staging_dir=staging,
                        core_receipts=fixture.receipts,
                    )

    def test_rejects_symlinked_release_artifact_even_with_identical_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            artifact = staging / "structural_candidates.parquet"
            external = fixture.root / "outside-release/structural_candidates.parquet"
            external.parent.mkdir(parents=True, exist_ok=True)
            external.write_bytes(artifact.read_bytes())
            artifact.unlink()
            artifact.symlink_to(external)

            self.assertIn(
                "RUN_STAGE_SYMLINK:structural_candidates.parquet",
                validate_run_manifest(fixture.root, staging, stage="run"),
            )

    def test_rejects_symlinked_release_directory_even_with_identical_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            linked_release = fixture.root / "06-runtime/recency-v0.2/linked-release"
            linked_release.symlink_to(staging, target_is_directory=True)

            self.assertIn(
                "RUN_STAGE_DIRECTORY_SYMLINK",
                validate_run_manifest(fixture.root, linked_release, stage="run"),
            )

    def test_rejects_extra_selected_target_at_manifest_top_level(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            run_manifest_path = staging / "run-manifest.json"
            run_manifest = json.loads(run_manifest_path.read_text(encoding="utf-8"))
            run_manifest["selected_target"] = {"code_a": "X", "code_b": "Y"}
            _write_json(run_manifest_path, run_manifest)
            self.assertIn(
                "RUN_MANIFEST_TOP_LEVEL_KEYS_MISMATCH",
                validate_run_manifest(fixture.root, staging, stage="run"),
            )

        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            fixture.write_valid_selection_summary()
            stage_selection_summary(staging, fixture.selection_source)
            selection_manifest_path = write_selection_manifest(
                project_root=fixture.root, staging_dir=staging
            )
            selection_manifest = json.loads(
                selection_manifest_path.read_text(encoding="utf-8")
            )
            selection_manifest["selected_target"] = {"code_a": "X", "code_b": "Y"}
            _write_json(selection_manifest_path, selection_manifest)
            self.assertIn(
                "SELECTION_MANIFEST_TOP_LEVEL_KEYS_MISMATCH",
                validate_selection_manifest(fixture.root, staging),
            )

    def test_broken_destination_symlink_cannot_redirect_staging_or_publish_outside_parent(
        self,
    ):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project = base / "project"
            output = project / "04-experiment/output/recency-v0.2"
            output.parent.mkdir(parents=True)
            outside = base / "outside-create/redirected"
            output.symlink_to(outside, target_is_directory=True)

            with self.assertRaisesRegex(
                ReleaseValidationError, "OUTPUT_DESTINATION_SYMLINK"
            ):
                create_release_staging(output)

            self.assertFalse(outside.parent.exists())

        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            fixture = ReleaseFixture(base / "project")
            staging = fixture.stage_valid_run()
            fixture.write_valid_selection_summary()
            stage_selection_summary(staging, fixture.selection_source)
            write_selection_manifest(project_root=fixture.root, staging_dir=staging)
            outside = base / "outside-publish/redirected"
            fixture.output_dir.symlink_to(outside, target_is_directory=True)

            with self.assertRaisesRegex(
                ReleaseValidationError, "OUTPUT_DESTINATION_SYMLINK"
            ):
                publish_staged_release(
                    project_root=fixture.root,
                    staging_dir=staging,
                    output_dir=fixture.output_dir,
                )

            self.assertFalse(outside.parent.exists())

    def test_selection_rejects_invalid_core_run_receipt_and_false_pair(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            fixture.write_valid_selection_summary()
            stage_selection_summary(staging, fixture.selection_source)

            run_manifest = json.loads(
                (staging / "run-manifest.json").read_text(encoding="utf-8")
            )
            run_manifest["core_receipts"]["validate-assessment"]["status"] = "FAIL"
            _write_json(staging / "run-manifest.json", run_manifest)
            with self.assertRaises(ReleaseValidationError):
                write_selection_manifest(project_root=fixture.root, staging_dir=staging)

            (staging / "run-manifest.json").unlink()
            (staging / "selection-summary.json").unlink()
            write_run_manifest(
                project_root=fixture.root,
                staging_dir=staging,
                core_receipts=fixture.receipts,
            )
            stage_selection_summary(staging, fixture.selection_source)
            selection = json.loads(
                (staging / "selection-summary.json").read_text(encoding="utf-8")
            )
            selection["selected_pair"] = {"code_a": "X", "code_b": "Y"}
            _write_json(staging / "selection-summary.json", selection)
            with self.assertRaises(ReleaseValidationError):
                write_selection_manifest(project_root=fixture.root, staging_dir=staging)

    def test_zero_numeric_shortlist_requires_zero_parquet_rows_and_header_only_csv(
        self,
    ):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = ReleaseFixture(Path(temporary))
            staging = fixture.stage_valid_run()
            self.assertEqual(
                pq.ParquetFile(
                    staging / "numeric_pass_shortlist.parquet"
                ).metadata.num_rows,
                0,
            )
            with (staging / "numeric_pass_shortlist.csv").open(
                encoding="utf-8", newline=""
            ) as source:
                rows = list(csv.reader(source))
            self.assertEqual(len(rows), 1)
            self.assertEqual(
                validate_run_manifest(fixture.root, staging, stage="run"), []
            )


if __name__ == "__main__":
    unittest.main()
