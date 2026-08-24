import csv
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch


CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.selection import (
    validate_selection_artifacts,
    write_selection_manifest,
)


class SelectionArtifactTests(unittest.TestCase):
    def test_accepts_bound_seed_core_metrics_and_boundary_sample(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_fixture(root)
            write_selection_manifest(project_root=root, output_dir=output)

            self.assertEqual(
                self._validate_selection_only(root, output),
                [],
            )

    def test_hash_binding_detects_a_changed_selection_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_fixture(root)
            write_selection_manifest(project_root=root, output_dir=output)
            with (output / "selected_target_domain_core.csv").open(
                "a", encoding="utf-8"
            ) as target:
                target.write("tampered\n")

            issues = self._validate_selection_only(root, output)

            self.assertIn(
                "SELECTION_FILE_HASH_MISMATCH:selected_target_domain_core.csv",
                issues,
            )

    def test_semantic_validation_detects_a_missing_included_core_member(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_fixture(root)
            core_path = output / "selected_target_domain_core.parquet"
            core_rows = pq.read_table(core_path).to_pylist()
            pq.write_table(pa.Table.from_pylist(core_rows[1:]), core_path)
            self._write_csv(
                output / "selected_target_domain_core.csv",
                core_rows[1:],
            )
            write_selection_manifest(project_root=root, output_dir=output)

            issues = self._validate_selection_only(root, output)

            self.assertIn("SELECTION_CORE_SET_MISMATCH", issues)

    def test_rejects_an_invalid_core_run_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_fixture(root)
            write_selection_manifest(project_root=root, output_dir=output)

            issues = validate_selection_artifacts(
                project_root=root,
                output_dir=output,
            )

            self.assertTrue(
                any(issue.startswith("CORE_OUTPUT_INVALID:") for issue in issues),
                issues,
            )

    def test_rejects_csv_field_tampering_even_after_manifest_refresh(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_fixture(root)
            csv_path = output / "selected_target_domain_members.csv"
            with csv_path.open(encoding="utf-8", newline="") as source:
                rows = list(csv.DictReader(source))
            rows[0]["patent_title"] = "FABRICATED TITLE"
            self._write_csv(csv_path, rows)
            write_selection_manifest(project_root=root, output_dir=output)

            issues = self._validate_selection_only(root, output)

            self.assertIn("SELECTION_SEED_CSV_PARQUET_MISMATCH", issues)

    def test_rejects_core_field_tampering_even_after_manifest_refresh(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_fixture(root)
            core_path = output / "selected_target_domain_core.parquet"
            rows = pq.read_table(core_path).to_pylist()
            rows[0]["patent_title"] = "FABRICATED CORE TITLE"
            pq.write_table(pa.Table.from_pylist(rows), core_path)
            self._write_csv(output / "selected_target_domain_core.csv", rows)
            write_selection_manifest(project_root=root, output_dir=output)

            issues = self._validate_selection_only(root, output)

            self.assertIn("SELECTION_CORE_ROWS_MISMATCH", issues)

    def test_rejects_seed_citation_tampering_after_manifest_refresh(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_fixture(root)
            seed_path = output / "selected_target_domain_members.parquet"
            rows = pq.read_table(seed_path).to_pylist()
            rows[0]["forward_citations_3y"] = 99
            pq.write_table(pa.Table.from_pylist(rows), seed_path)
            self._write_csv(output / "selected_target_domain_members.csv", rows)
            write_selection_manifest(project_root=root, output_dir=output)

            issues = self._validate_selection_only(root, output)

            self.assertIn("SELECTION_MEMBER_CITATION_MISMATCH", issues)

    def test_rejects_ipc_role_tampering_after_manifest_refresh(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_fixture(root)
            for filename in (
                "selected_target_domain_members.parquet",
                "selected_target_domain_core.parquet",
            ):
                path = output / filename
                rows = pq.read_table(path).to_pylist()
                for row in rows:
                    if row["patent_id"] == "10386651":
                        row["h02k33_invention_information"] = False
                pq.write_table(pa.Table.from_pylist(rows), path)
                csv_name = filename.replace(".parquet", ".csv")
                self._write_csv(output / csv_name, rows)
            metrics_path = output / "selected_target_domain_metrics.json"
            metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
            metrics[0]["h02k33_invention_information_count"] -= 1
            metrics[0]["both_codes_invention_information_count"] -= 1
            metrics_path.write_text(json.dumps(metrics), encoding="utf-8")
            write_selection_manifest(project_root=root, output_dir=output)

            issues = self._validate_selection_only(root, output)

            self.assertIn("SELECTION_IPC_ROLE_MISMATCH", issues)

    def test_rejects_false_origin_and_component_metrics_after_manifest_refresh(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_fixture(root)
            metrics_path = output / "selected_target_domain_metrics.json"
            metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
            metrics[0].update(
                {
                    "origin_date": "2024-12-31",
                    "origin_patent_count": 999,
                    "code_a_prior_patent_count": 0,
                }
            )
            metrics_path.write_text(json.dumps(metrics), encoding="utf-8")
            write_selection_manifest(project_root=root, output_dir=output)

            issues = self._validate_selection_only(root, output)

            self.assertIn("SELECTION_METRICS_RANKING_MISMATCH", issues)

    def test_rejects_an_overclaimed_interpretation_status(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_fixture(root)
            metrics_path = output / "selected_target_domain_metrics.json"
            metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
            metrics[0]["interpretation_status"] += "; FINAL_VALIDATED_TECH_DOMAIN"
            metrics_path.write_text(json.dumps(metrics), encoding="utf-8")
            write_selection_manifest(project_root=root, output_dir=output)

            issues = self._validate_selection_only(root, output)

            self.assertIn("SELECTION_INTERPRETATION_METADATA_MISMATCH", issues)

    def _write_fixture(self, root: Path) -> Path:
        output = root / "04-experiment/output/pilot-v0.1"
        output.mkdir(parents=True)
        (root / "04-experiment/sql").mkdir(parents=True)
        (root / "05-writing").mkdir(parents=True)
        (root / "04-experiment/sql/export-selected-target.sql").write_text(
            "SELECT 1;\n", encoding="utf-8"
        )
        (root / "05-writing/目标专利域识别报告.md").write_text(
            "# report\n", encoding="utf-8"
        )
        (output / "run-manifest.json").write_text(
            json.dumps({"schema_version": 1}), encoding="utf-8"
        )

        included_ids = ["10386651"] + [f"P{index:02d}" for index in range(10)]
        seed_ids = included_ids + ["11405718"]
        source_rows = []
        selected_rows = []
        for index, patent_id in enumerate(seed_ids):
            included = patent_id != "11405718"
            base = {
                "code_a": "H02K33",
                "code_b": "H04N5",
                "patent_id": patent_id,
                "filing_date": date(2015, 1, 1),
                "patent_date": date(2018, 1, 1),
                "patent_title": f"fixture {patent_id}",
                "wipo_kind": "B2",
                "is_origin_patent": index == 0,
            }
            source_rows.append(base)
            selected_rows.append(
                {
                    **base,
                    "candidate_domain_label_en": (
                        "Electromagnetic motion actuation in camera and "
                        "imaging-optics systems"
                    ),
                    "candidate_domain_label_zh": "相机与成像光学系统中的电磁运动致动专利集合",
                    "grant_date": base["patent_date"],
                    "has_complete_3y_citation_window": included,
                    "forward_citations_3y": 0 if included else None,
                    "h02k33_invention_information": True,
                    "h02k33_non_invention_information": False,
                    "h04n5_invention_information": True,
                    "h04n5_non_invention_information": False,
                    "included_in_preliminary_audited_core": included,
                    "boundary_audit_status": (
                        "SYSTEMATIC_SAMPLE_IN"
                        if included
                        else "FULL_TEXT_ADJACENT_EXCLUDED"
                    ),
                    "boundary_rule_version": (
                        "dd1-ipc-pair-plus-dd3-functional-exclusion-v1"
                    ),
                }
            )

        pq.write_table(
            pa.Table.from_pylist(source_rows),
            output / "candidate_membership_pre_citation.parquet",
        )
        ipc_path = (
            root
            / "03-data/processed/pv-2024-12-31/v1/patent_ipc_main_group.parquet"
        )
        ipc_path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "patent_id": patent_id,
                        "ipc_main_group": code,
                        "has_inventive": True,
                        "has_additional": False,
                    }
                    for patent_id in seed_ids
                    for code in ("H02K33", "H04N5")
                ]
            ),
            ipc_path,
        )
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {**row, "forward_citations_3y": 0}
                    for row in source_rows
                    if row["patent_id"] in included_ids
                ]
            ),
            output / "candidate_member_citation_metrics.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "code_a": "H02K33",
                        "code_b": "H04N5",
                        "origin_date": date(2015, 1, 1),
                        "patent_count": len(seed_ids),
                        "origin_patent_count": 1,
                        "follow_on_patent_count": len(seed_ids) - 1,
                        "code_a_first_observed_date": date(2000, 1, 1),
                        "code_b_first_observed_date": date(2000, 1, 1),
                        "code_a_prior_patent_count": 50,
                        "code_b_prior_patent_count": 50,
                        "eligible_patent_count": len(included_ids),
                        "mean_forward_citations_3y": 0.0,
                        "median_forward_citations_3y": 0.0,
                        "p90_forward_citations_3y": 0,
                        "zero_citation_share_3y": 1.0,
                        "origin_year": 2015,
                        "origin_year_peer_count": 2,
                        "low_citation_percentile": 0.25,
                        "meets_scale_20": False,
                        "meets_primary_scale_30": False,
                        "meets_scale_50": False,
                        "meets_scale_100": False,
                        "numeric_status": "NUMERIC_PASS",
                        "numeric_reason_codes": "",
                    }
                ]
            ),
            output / "candidate_ranking.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(selected_rows),
            output / "selected_target_domain_members.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(
                [row for row in selected_rows if row["included_in_preliminary_audited_core"]]
            ),
            output / "selected_target_domain_core.parquet",
        )
        self._write_csv(
            output / "selected_target_domain_members.csv",
            selected_rows,
        )
        self._write_csv(
            output / "selected_target_domain_core.csv",
            [row for row in selected_rows if row["included_in_preliminary_audited_core"]],
        )
        metrics = [
            {
                "code_a": "H02K33",
                "code_b": "H04N5",
                "patent_count": len(seed_ids),
                "origin_date": "2015-01-01",
                "origin_patent_count": 1,
                "follow_on_patent_count": len(seed_ids) - 1,
                "code_a_first_observed_date": "2000-01-01",
                "code_b_first_observed_date": "2000-01-01",
                "code_a_prior_patent_count": 50,
                "code_b_prior_patent_count": 50,
                "eligible_patent_count": len(included_ids),
                "mean_forward_citations_3y": 0.0,
                "median_forward_citations_3y": 0.0,
                "p90_forward_citations_3y": 0,
                "zero_citation_share_3y": 1.0,
                "low_citation_percentile": 0.25,
                "origin_year": 2015,
                "origin_year_peer_count": 2,
                "meets_scale_20": False,
                "meets_primary_scale_30": False,
                "meets_scale_50": False,
                "meets_scale_100": False,
                "numeric_status": "NUMERIC_PASS",
                "numeric_reason_codes": "",
                "interpretation_status": (
                    "BOUNDARY_AUDITED_CANDIDATE_TARGET_DOMAIN; US grant-level pilot; "
                    "family dedup pending"
                ),
                "boundary_decision": (
                    "H02K33 x H04N5 seed, excluding US11405718 under DD3 because "
                    "the claimed inventive focus is acoustic noise isolation rather "
                    "than optical motion actuation"
                ),
                "exported_member_count": len(seed_ids),
                "distinct_title_count": len(seed_ids),
                "exported_origin_patent_count": 1,
                "exported_complete_window_count": len(included_ids),
                "h02k33_invention_information_count": len(seed_ids),
                "h04n5_invention_information_count": len(seed_ids),
                "both_codes_invention_information_count": len(seed_ids),
                "preliminary_audited_core_count": len(included_ids),
                "core_complete_window_count": len(included_ids),
                "core_mean_forward_citations_3y": 0.0,
                "core_median_forward_citations_3y": 0.0,
                "core_p90_forward_citations_3y": 0,
                "core_zero_citation_share_3y": 1.0,
                "systematic_full_text_sample_count": 12,
                "systematic_sample_in_count": 11,
                "systematic_sample_adjacent_count": 1,
                "systematic_sample_out_count": 0,
                "largest_exact_title_cluster": 1,
            }
        ]
        (output / "selected_target_domain_metrics.json").write_text(
            json.dumps(metrics), encoding="utf-8"
        )
        with (output / "selected_target_domain_boundary_sample.csv").open(
            "w", encoding="utf-8", newline=""
        ) as target:
            writer = csv.DictWriter(
                target,
                fieldnames=("patent_id", "decision"),
            )
            writer.writeheader()
            for patent_id in included_ids:
                writer.writerow({"patent_id": patent_id, "decision": "IN"})
            writer.writerow({"patent_id": "11405718", "decision": "ADJACENT"})
        return output

    def _write_csv(self, path: Path, rows: list[dict]) -> None:
        with path.open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=tuple(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def _validate_selection_only(self, root: Path, output: Path) -> list[str]:
        with patch(
            "patent_domain.selection.validate_output_directory",
            return_value=[],
        ):
            return validate_selection_artifacts(
                project_root=root,
                output_dir=output,
            )


if __name__ == "__main__":
    unittest.main()
