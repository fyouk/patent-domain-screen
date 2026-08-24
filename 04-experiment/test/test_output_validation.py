import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
PUBLIC_SOURCE_MANIFEST = (
    Path(__file__).resolve().parents[2]
    / "examples/fixtures/patentsview-2024/source-manifest.json"
)
sys.path.insert(0, str(CODE_DIR))

import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.provenance import write_run_manifest
from patent_domain.validation import (
    validate_output_directory,
    validate_pre_citation_outputs,
)


class OutputValidationTests(unittest.TestCase):
    def test_accepts_consistent_pair_and_membership_counts(self):
        with tempfile.TemporaryDirectory() as temporary:
            pairs, members = self._write_fixture(Path(temporary), duplicate=False)
            self.assertEqual(validate_pre_citation_outputs(pairs, members), [])

    def test_reports_duplicate_membership_and_count_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            pairs, members = self._write_fixture(Path(temporary), duplicate=True)
            issues = validate_pre_citation_outputs(pairs, members)
            self.assertIn("DUPLICATE_PAIR_PATENT_MEMBERSHIP", issues)
            self.assertIn("PAIR_MEMBERSHIP_COUNT_MISMATCH", issues)

    def test_final_stage_fails_closed_when_post_citation_outputs_are_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            pairs, members = self._write_fixture(directory, duplicate=False)
            pairs.replace(directory / "candidate_pairs_pre_citation.parquet")
            members.replace(directory / "candidate_membership_pre_citation.parquet")

            issues = validate_output_directory(directory, stage="final")

            self.assertIn(
                "MISSING_OUTPUT:candidate_member_citation_metrics.parquet",
                issues,
            )
            self.assertIn("MISSING_OUTPUT:candidate_ranking.parquet", issues)

    def test_final_stage_without_project_root_is_not_full_evidence_validation(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self._write_final_fixture(directory, shortlist_status="NUMERIC_PASS")

            self.assertIn(
                "FINAL_PROJECT_ROOT_REQUIRED",
                validate_output_directory(directory, stage="final"),
            )

    def test_final_stage_without_project_root_fails_before_shortlist_claims(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self._write_final_fixture(directory, shortlist_status="REJECTED")

            issues = validate_output_directory(directory, stage="final")

            self.assertIn("FINAL_PROJECT_ROOT_REQUIRED", issues)

    def _write_fixture(self, directory: Path, duplicate: bool):
        pairs = directory / "pairs.parquet"
        members = directory / "members.parquet"
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "code_a": "A01K67",
                        "code_b": "H03M7",
                        "origin_date": date(2015, 1, 1),
                        "patent_count": 2,
                        "origin_patent_count": 1,
                        "follow_on_patent_count": 1,
                        "code_a_first_observed_date": date(2000, 1, 1),
                        "code_b_first_observed_date": date(2000, 1, 1),
                        "code_a_prior_patent_count": 50,
                        "code_b_prior_patent_count": 50,
                    }
                ]
            ),
            pairs,
        )
        rows = [
            {"code_a": "A01K67", "code_b": "H03M7", "patent_id": "P1"},
            {"code_a": "A01K67", "code_b": "H03M7", "patent_id": "P2"},
        ]
        if duplicate:
            rows.append(rows[0])
        pq.write_table(pa.Table.from_pylist(rows), members)
        return pairs, members

    def _write_final_fixture(self, directory: Path, shortlist_status: str):
        pair_row = {
            "code_a": "A01K67",
            "code_b": "H03M7",
            "origin_date": date(2015, 1, 1),
            "patent_count": 30,
            "origin_patent_count": 1,
            "follow_on_patent_count": 29,
            "code_a_first_observed_date": date(2000, 1, 1),
            "code_b_first_observed_date": date(2000, 1, 1),
            "code_a_prior_patent_count": 50,
            "code_b_prior_patent_count": 50,
        }
        pq.write_table(
            pa.Table.from_pylist([pair_row]),
            directory / "candidate_pairs_pre_citation.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "code_a": "A01K67",
                        "code_b": "H03M7",
                        "patent_id": f"P{index:02d}",
                    }
                    for index in range(30)
                ]
            ),
            directory / "candidate_membership_pre_citation.parquet",
        )

        member_rows = [
            {
                "code_a": "A01K67",
                "code_b": "H03M7",
                "patent_id": f"P{index:02d}",
                "forward_citations_3y": 0 if index < 10 else 1,
            }
            for index in range(15)
        ]
        pair_metric = {
            **pair_row,
            "eligible_patent_count": 15,
            "mean_forward_citations_3y": 1 / 3,
            "median_forward_citations_3y": 0.0,
            "p90_forward_citations_3y": 1,
            "zero_citation_share_3y": 2 / 3,
        }
        ranking = {
            **pair_metric,
            "low_citation_percentile": 0.25,
            "numeric_status": "NUMERIC_PASS",
            "meets_scale_20": True,
            "meets_primary_scale_30": True,
            "meets_scale_50": False,
            "meets_scale_100": False,
        }
        shortlist = {**ranking, "numeric_status": shortlist_status}
        pq.write_table(
            pa.Table.from_pylist(member_rows),
            directory / "candidate_member_citation_metrics.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist([pair_metric]),
            directory / "candidate_pair_citation_metrics.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist([ranking]),
            directory / "candidate_ranking.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist([shortlist]),
            directory / "numeric_shortlist.parquet",
        )
        write_run_manifest(
            project_root=Path(__file__).resolve().parents[2],
            output_dir=directory,
            include_inputs=False,
            source_manifest_path=PUBLIC_SOURCE_MANIFEST,
        )


if __name__ == "__main__":
    unittest.main()
