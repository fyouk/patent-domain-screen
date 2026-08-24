import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path


CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.provenance import (
    RUN_INPUT_PATHS,
    write_run_manifest,
)
from patent_domain.validation import validate_output_directory


class FinalEvidenceValidationTests(unittest.TestCase):
    def test_accepts_a_complete_recomputable_final_fixture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)

            self.assertEqual(
                validate_output_directory(
                    output,
                    stage="final",
                    project_root=root,
                ),
                [],
            )

    def test_requires_the_project_evidence_root_for_final_validation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)

            issues = validate_output_directory(output, stage="final")

            self.assertIn("FINAL_PROJECT_ROOT_REQUIRED", issues)

    def test_rejects_invalid_origin_follow_on_and_component_maturity_gates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)
            updates = {
                "origin_date": date(2024, 1, 1),
                "origin_patent_count": 29,
                "follow_on_patent_count": 1,
                "code_a_first_observed_date": date(2023, 1, 1),
                "code_b_first_observed_date": date(2023, 1, 1),
                "code_a_prior_patent_count": 0,
                "code_b_prior_patent_count": 0,
            }
            for filename in (
                "candidate_pairs_pre_citation.parquet",
                "candidate_pair_citation_metrics.parquet",
                "candidate_ranking.parquet",
                "numeric_shortlist.parquet",
            ):
                self._update_pair_a(output / filename, updates)
            self._refresh_manifest(root, output)

            issues = validate_output_directory(
                output,
                stage="final",
                project_root=root,
            )

            self.assertIn("ORIGIN_WINDOW_GATE_INVALID", issues)
            self.assertIn("FOLLOW_ON_GATE_INVALID", issues)
            self.assertIn("COMPONENT_MATURITY_GATE_INVALID", issues)

    def test_rejects_a_member_outside_the_complete_citation_window(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)
            membership_rows = pq.read_table(
                output / "candidate_membership_pre_citation.parquet"
            ).to_pylist()
            late_member = next(
                row
                for row in membership_rows
                if row["code_a"] == "A01K67" and row["patent_id"] == "A29"
            )
            metric_rows = pq.read_table(
                output / "candidate_member_citation_metrics.parquet"
            ).to_pylist()
            metric_rows.append({**late_member, "forward_citations_3y": 0})
            pq.write_table(
                pa.Table.from_pylist(metric_rows),
                output / "candidate_member_citation_metrics.parquet",
            )
            metric_updates = {
                "eligible_patent_count": 16,
                "mean_forward_citations_3y": 5 / 16,
                "median_forward_citations_3y": 0.0,
                "p90_forward_citations_3y": 1,
                "zero_citation_share_3y": 11 / 16,
            }
            for filename in (
                "candidate_pair_citation_metrics.parquet",
                "candidate_ranking.parquet",
                "numeric_shortlist.parquet",
            ):
                self._update_pair_a(output / filename, metric_updates)
            self._refresh_manifest(root, output)

            issues = validate_output_directory(
                output,
                stage="final",
                project_root=root,
            )

            self.assertIn("ELIGIBLE_MEMBER_SET_MISMATCH", issues)

    def test_recomputes_member_citations_from_hits_and_grant_dates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)
            metric_path = output / "candidate_member_citation_metrics.parquet"
            metric_rows = pq.read_table(metric_path).to_pylist()
            for row in metric_rows:
                if row["code_a"] == "A01K67" and row["patent_id"] == "A00":
                    row["forward_citations_3y"] = 1
            pq.write_table(pa.Table.from_pylist(metric_rows), metric_path)
            aggregate_updates = {
                "mean_forward_citations_3y": 6 / 15,
                "median_forward_citations_3y": 0.0,
                "p90_forward_citations_3y": 1,
                "zero_citation_share_3y": 9 / 15,
            }
            for filename in (
                "candidate_pair_citation_metrics.parquet",
                "candidate_ranking.parquet",
                "numeric_shortlist.parquet",
            ):
                self._update_pair_a(output / filename, aggregate_updates)
            self._refresh_manifest(root, output)

            issues = validate_output_directory(
                output,
                stage="final",
                project_root=root,
            )

            self.assertIn("MEMBER_CITATION_RECOMPUTE_MISMATCH", issues)

    def test_recomputes_same_year_midrank_and_numeric_status(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)
            updates = {
                "origin_year_peer_count": 99,
                "low_citation_percentile": 0.20,
            }
            for filename in (
                "candidate_ranking.parquet",
                "numeric_shortlist.parquet",
            ):
                self._update_pair_a(output / filename, updates)
            self._refresh_manifest(root, output)

            issues = validate_output_directory(
                output,
                stage="final",
                project_root=root,
            )

            self.assertIn("RANKING_RECOMPUTE_MISMATCH", issues)

    def test_recomputes_numeric_shortlist_membership_with_full_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)
            shortlist_path = output / "numeric_shortlist.parquet"
            rows = pq.read_table(shortlist_path).to_pylist()
            rows[0]["numeric_status"] = "REJECTED"
            pq.write_table(pa.Table.from_pylist(rows), shortlist_path)
            self._refresh_manifest(root, output)

            issues = validate_output_directory(
                output,
                stage="final",
                project_root=root,
            )

            self.assertIn("NUMERIC_SHORTLIST_MISMATCH", issues)

    def test_rejects_membership_clock_fields_that_disagree_with_patent_clock(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)
            for filename in (
                "candidate_membership_pre_citation.parquet",
                "candidate_member_citation_metrics.parquet",
            ):
                path = output / filename
                rows = pq.read_table(path).to_pylist()
                for row in rows:
                    if row["code_a"] == "A01K67" and row["patent_id"] == "A00":
                        row["patent_date"] = date(2017, 1, 1)
                pq.write_table(pa.Table.from_pylist(rows), path)
            self._refresh_manifest(root, output)

            issues = validate_output_directory(
                output,
                stage="final",
                project_root=root,
            )

            self.assertIn("MEMBERSHIP_CLOCK_MISMATCH", issues)

    def test_rejects_member_metric_base_fields_that_disagree_with_membership(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)
            metric_path = output / "candidate_member_citation_metrics.parquet"
            rows = pq.read_table(metric_path).to_pylist()
            for row in rows:
                if row["code_a"] == "A01K67" and row["patent_id"] == "A00":
                    row["patent_title"] = "tampered member evidence"
            pq.write_table(pa.Table.from_pylist(rows), metric_path)
            self._refresh_manifest(root, output)

            issues = validate_output_directory(
                output,
                stage="final",
                project_root=root,
            )

            self.assertIn("MEMBER_METRIC_BASE_FIELDS_MISMATCH", issues)

    def test_rejects_null_reported_pair_aggregate_when_members_exist(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)
            for filename in (
                "candidate_pair_citation_metrics.parquet",
                "candidate_ranking.parquet",
                "numeric_shortlist.parquet",
            ):
                self._update_pair_a(
                    output / filename,
                    {"mean_forward_citations_3y": None},
                )
            self._refresh_manifest(root, output)

            issues = validate_output_directory(
                output,
                stage="final",
                project_root=root,
            )

            self.assertIn("PAIR_CITATION_METRICS_MISMATCH", issues)

    def test_recomputes_component_history_from_patent_ipc_and_clock(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)
            updates = {
                "code_a_first_observed_date": date(1999, 1, 1),
                "code_b_first_observed_date": date(1999, 1, 1),
                "code_a_prior_patent_count": 51,
                "code_b_prior_patent_count": 51,
            }
            for filename in (
                "candidate_pairs_pre_citation.parquet",
                "candidate_pair_citation_metrics.parquet",
                "candidate_ranking.parquet",
                "numeric_shortlist.parquet",
            ):
                self._update_pair_a(output / filename, updates)
            self._refresh_manifest(root, output)

            issues = validate_output_directory(
                output,
                stage="final",
                project_root=root,
            )

            self.assertIn("COMPONENT_HISTORY_RECOMPUTE_MISMATCH", issues)

    def test_rejects_ranking_base_metrics_that_differ_from_pair_metrics(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = self._write_final_fixture(root)
            for filename in (
                "candidate_ranking.parquet",
                "numeric_shortlist.parquet",
            ):
                self._update_pair_a(
                    output / filename,
                    {"mean_forward_citations_3y": 0.1},
                )
            self._refresh_manifest(root, output)

            issues = validate_output_directory(
                output,
                stage="final",
                project_root=root,
            )

            self.assertIn("RANKING_BASE_FIELDS_MISMATCH", issues)

    def _write_final_fixture(self, root: Path) -> Path:
        self._write_project_skeleton(root)
        output = root / "04-experiment/output/pilot-v0.1"
        output.mkdir(parents=True)

        pair_specs = (
            ("A", "A01K67", "H03M7", [0] * 10 + [1] * 5),
            ("B", "A01K68", "H03M8", [2] * 15),
        )
        pair_rows = []
        membership_rows = []
        member_metric_rows = []
        pair_metric_rows = []
        ranking_rows = []
        source_patent_rows = []
        citation_rows = []
        patent_clock_rows = []
        patent_ipc_rows = []

        for prefix, code_a, code_b, citation_counts in pair_specs:
            pair_row = {
                "code_a": code_a,
                "code_b": code_b,
                "origin_date": date(2015, 1, 1),
                "patent_count": 30,
                "origin_patent_count": 1,
                "follow_on_patent_count": 29,
                "code_a_first_observed_date": date(2000, 1, 1),
                "code_b_first_observed_date": date(2000, 1, 1),
                "code_a_prior_patent_count": 50,
                "code_b_prior_patent_count": 50,
            }
            pair_rows.append(pair_row)
            for index in range(30):
                patent_id = f"{prefix}{index:02d}"
                patent_date = (
                    date(2018, 1, 1) if index < 15 else date(2023, 1, 1)
                )
                member = {
                    "code_a": code_a,
                    "code_b": code_b,
                    "patent_id": patent_id,
                    "filing_date": date(2015, 1, 1) + timedelta(days=index),
                    "patent_date": patent_date,
                    "patent_title": f"fixture {patent_id}",
                    "wipo_kind": "B2",
                    "is_origin_patent": index == 0,
                }
                membership_rows.append(member)
                patent_clock_rows.append(
                    {
                        "patent_id": patent_id,
                        "filing_date": member["filing_date"],
                        "patent_date": patent_date,
                        "patent_title": member["patent_title"],
                        "wipo_kind": member["wipo_kind"],
                    }
                )
                patent_ipc_rows.extend(
                    (
                        {
                            "patent_id": patent_id,
                            "ipc_main_group": code_a,
                            "has_inventive": True,
                            "has_additional": False,
                        },
                        {
                            "patent_id": patent_id,
                            "ipc_main_group": code_b,
                            "has_inventive": True,
                            "has_additional": False,
                        },
                    )
                )
                source_patent_rows.append(
                    {"patent_id": patent_id, "patent_date": patent_date}
                )
                if index >= 15:
                    continue
                forward_count = citation_counts[index]
                member_metric_rows.append(
                    {**member, "forward_citations_3y": forward_count}
                )
                for sequence in range(forward_count):
                    citing_id = f"C{prefix}{index:02d}{sequence}"
                    source_patent_rows.append(
                        {"patent_id": citing_id, "patent_date": date(2019, 1, 1)}
                    )
                    citation_rows.append(
                        {
                            "patent_id": citing_id,
                            "citation_patent_id": patent_id,
                        }
                    )

            if prefix == "A":
                metrics = {
                    "eligible_patent_count": 15,
                    "mean_forward_citations_3y": 5 / 15,
                    "median_forward_citations_3y": 0.0,
                    "p90_forward_citations_3y": 1,
                    "zero_citation_share_3y": 10 / 15,
                }
                ranking_fields = {
                    "origin_year": 2015,
                    "origin_year_peer_count": 2,
                    "low_citation_percentile": 0.25,
                    "numeric_status": "NUMERIC_PASS",
                    "numeric_reason_codes": "",
                }
            else:
                metrics = {
                    "eligible_patent_count": 15,
                    "mean_forward_citations_3y": 2.0,
                    "median_forward_citations_3y": 2.0,
                    "p90_forward_citations_3y": 2,
                    "zero_citation_share_3y": 0.0,
                }
                ranking_fields = {
                    "origin_year": 2015,
                    "origin_year_peer_count": 2,
                    "low_citation_percentile": 0.75,
                    "numeric_status": "REJECTED",
                    "numeric_reason_codes": (
                        "MEDIAN_CITATIONS_TOO_HIGH|ZERO_CITATION_SHARE_TOO_LOW|"
                        "CITATION_PERCENTILE_TOO_HIGH"
                    ),
                }
            pair_metric = {**pair_row, **metrics}
            pair_metric_rows.append(pair_metric)
            ranking_rows.append(
                {
                    **pair_metric,
                    **ranking_fields,
                    "meets_scale_20": True,
                    "meets_primary_scale_30": True,
                    "meets_scale_50": False,
                    "meets_scale_100": False,
                }
            )

            for code in (code_a, code_b):
                for index in range(50):
                    prior_id = f"PRIOR-{code}-{index:02d}"
                    patent_clock_rows.append(
                        {
                            "patent_id": prior_id,
                            "filing_date": date(2000, 1, 1),
                            "patent_date": date(2002, 1, 1),
                            "patent_title": f"prior {code} {index}",
                            "wipo_kind": "B2",
                        }
                    )
                    patent_ipc_rows.append(
                        {
                            "patent_id": prior_id,
                            "ipc_main_group": code,
                            "has_inventive": True,
                            "has_additional": False,
                        }
                    )

        pq.write_table(
            pa.Table.from_pylist(pair_rows),
            output / "candidate_pairs_pre_citation.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(membership_rows),
            output / "candidate_membership_pre_citation.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(member_metric_rows),
            output / "candidate_member_citation_metrics.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(pair_metric_rows),
            output / "candidate_pair_citation_metrics.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(ranking_rows),
            output / "candidate_ranking.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(
                [row for row in ranking_rows if row["numeric_status"] == "NUMERIC_PASS"]
            ),
            output / "numeric_shortlist.parquet",
        )

        self._write_required_inputs(
            root,
            source_patent_rows=source_patent_rows,
            citation_rows=citation_rows,
            patent_clock_rows=patent_clock_rows,
            patent_ipc_rows=patent_ipc_rows,
            pair_rows=pair_rows,
        )
        write_run_manifest(project_root=root, output_dir=output)
        return output

    def _write_project_skeleton(self, root: Path) -> None:
        (root / "config").mkdir(parents=True)
        (root / "04-experiment/code").mkdir(parents=True)
        (root / "03-data/raw/patentsview-2024").mkdir(parents=True)
        (root / "config/screening.toml").write_text(
            "[snapshot]\ndate='2024-12-31'\n", encoding="utf-8"
        )
        (root / "04-experiment/code/example.py").write_text(
            "VALUE = 1\n", encoding="utf-8"
        )
        (root / "uv.lock").write_text("version = 1\n", encoding="utf-8")
        (root / "03-data/raw/patentsview-2024/source-manifest.json").write_text(
            json.dumps({"files": []}), encoding="utf-8"
        )

    def _write_required_inputs(
        self,
        root: Path,
        *,
        source_patent_rows: list[dict],
        citation_rows: list[dict],
        patent_clock_rows: list[dict],
        patent_ipc_rows: list[dict],
        pair_rows: list[dict],
    ) -> None:
        for relative in RUN_INPUT_PATHS:
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.table({"value": [relative]}), path)
        pq.write_table(
            pa.Table.from_pylist(source_patent_rows),
            root / "03-data/processed/pv-2024-12-31/v1/source_patent.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(citation_rows),
            root / "06-runtime/pilot-v0.1/candidate_citation_hits.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(patent_clock_rows),
            root / "03-data/processed/pv-2024-12-31/v1/patent_clock.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(patent_ipc_rows),
            root
            / "03-data/processed/pv-2024-12-31/v1/patent_ipc_main_group.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "code_a": row["code_a"],
                        "code_b": row["code_b"],
                        "origin_date": row["origin_date"],
                        "patent_count": row["patent_count"],
                    }
                    for row in pair_rows
                ]
            ),
            root / "03-data/processed/pv-2024-12-31/v1/pair_stats_basic.parquet",
        )

    def _update_pair_a(self, path: Path, updates: dict) -> None:
        rows = pq.read_table(path).to_pylist()
        for row in rows:
            if row["code_a"] == "A01K67" and row["code_b"] == "H03M7":
                row.update(updates)
        pq.write_table(pa.Table.from_pylist(rows), path)

    def _refresh_manifest(self, root: Path, output: Path) -> None:
        write_run_manifest(
            project_root=root,
            output_dir=output,
            overwrite=True,
        )


if __name__ == "__main__":
    unittest.main()
