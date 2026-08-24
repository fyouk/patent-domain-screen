# ruff: noqa: I001

import csv
import hashlib
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

import recency_test_bootstrap  # noqa: F401
from recency_domain import assessment
from recency_domain.assessment import (
    build_assessment_outputs,
    validate_assessment_outputs,
)
from recency_domain.config import load_and_validate_config

PROJECT_ROOT = Path(__file__).resolve().parents[4]


class AssessmentTests(unittest.TestCase):
    def test_builds_ordered_assessment_and_recomputes_empty_queue_summary(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_inputs(Path(temporary), numeric_pass=False)

            result = build_assessment_outputs(**self._arguments(paths))

            self.assertEqual(result.primary_candidate_count, 3)
            self.assertEqual(result.numeric_pass_count, 0)
            self.assertEqual(result.citation_not_mature_count, 1)
            assessment_rows = pq.read_table(paths["assessment"]).to_pylist()
            self.assertEqual(
                [(row["code_a"], row["code_b"]) for row in assessment_rows],
                [("A01A1", "B01B1"), ("A01A2", "B01B2"), ("A01A3", "B01B3")],
            )
            self.assertEqual(assessment_rows[0]["eligible_patent_count_2y"], 12)
            self.assertEqual(assessment_rows[0]["median_forward_citations_3y"], 2.0)
            self.assertEqual(pq.read_table(paths["numeric"]).num_rows, 0)
            self.assertEqual(pq.read_table(paths["immature"]).num_rows, 1)
            with paths["numeric_csv"].open(encoding="utf-8", newline="") as source:
                numeric_csv = list(csv.DictReader(source))
                self.assertEqual(numeric_csv, [])
                self.assertEqual(
                    source.seek(0) or source.readline().rstrip("\r\n").split(","),
                    pq.read_schema(paths["numeric"]).names,
                )
            with paths["ranking_csv"].open(encoding="utf-8", newline="") as source:
                reader = csv.DictReader(source)
                ranking_csv = list(reader)
                self.assertEqual(
                    reader.fieldnames, pq.read_schema(paths["ranking"]).names
                )
            self.assertEqual(len(ranking_csv), 3)
            self.assertEqual(ranking_csv[0]["code_a"], "A01A1")

            summary = json.loads(paths["summary"].read_text(encoding="utf-8"))
            self.assertEqual(summary["counts"]["structural_retained_pairs"], 4)
            self.assertEqual(summary["counts"]["primary_scale_pairs"], 3)
            self.assertEqual(summary["counts"]["structural_membership_rows"], 111)
            self.assertEqual(summary["counts"]["distinct_candidate_patents"], 81)
            self.assertEqual(summary["counts"]["primary_distinct_member_sets"], 2)
            self.assertEqual(
                summary["counts"]["largest_exact_member_set_pair_cluster"], 2
            )
            self.assertEqual(len(summary["exact_primary_member_sets"]), 2)
            shared_ids = [f"SHARED-{index:02d}" for index in range(30)]
            expected_fingerprint = hashlib.sha256(
                json.dumps(
                    shared_ids,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
            shared = next(
                item
                for item in summary["exact_primary_member_sets"]
                if item["pair_count"] == 2
            )
            self.assertEqual(shared["member_set_sha256"], expected_fingerprint)
            self.assertEqual(
                summary["counts"]["combined_version_role_audit"],
                {"CONCORDANCE_REQUIRED": 1, "FAIL": 1, "PASS": 1},
            )
            self.assertEqual(
                summary["counts"]["primary_candidate_status"],
                {
                    "RECENT_CITATION_NOT_MATURE": 1,
                    "RECENT_STRUCTURAL_CANDIDATE": 2,
                },
            )
            self.assertEqual(
                summary["date_diagnostics"]["newest_primary_origin_date"],
                "2021-11-29",
            )
            self.assertEqual(
                summary["citation_window_diagnostics"]["1"]["pair_count"], 4
            )
            self.assertTrue(summary["audit_queue_exhausted"])
            self.assertEqual(
                summary["run_status"],
                "NO_RECENT_TARGET_FOUND_UNDER_RECENCY_V0.2",
            )
            self.assertIsNone(summary["selected_target"])

    def test_numeric_pass_shortlist_is_generic_and_keeps_run_nonterminal(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_inputs(Path(temporary), numeric_pass=True)

            result = build_assessment_outputs(**self._arguments(paths))

            self.assertEqual(result.numeric_pass_count, 1)
            numeric = pq.read_table(paths["numeric"]).to_pylist()
            self.assertEqual(
                [(row["code_a"], row["code_b"]) for row in numeric],
                [("A01A1", "B01B1")],
            )
            summary = json.loads(paths["summary"].read_text(encoding="utf-8"))
            self.assertFalse(summary["audit_queue_exhausted"])
            self.assertIsNone(summary["run_status"])
            self.assertTrue(summary["semantic_audit_required"])
            self.assertEqual(
                summary["semantic_audit_reason"], "NUMERIC_PASS_QUEUE_PENDING"
            )
            self.assertIsNone(summary["selected_target"])

    def test_validator_rebuilds_all_outputs_and_rejects_tampering(self):
        cases = (
            ("candidate", "ASSESSMENT_CANDIDATE_OUTPUT_MISMATCH"),
            ("numeric", "ASSESSMENT_NUMERIC_SHORTLIST_OUTPUT_MISMATCH"),
            ("immature", "ASSESSMENT_CITATION_NOT_MATURE_OUTPUT_MISMATCH"),
            ("summary", "ASSESSMENT_RUN_SUMMARY_OUTPUT_MISMATCH"),
            ("fake_selected", "ASSESSMENT_SELECTED_TARGET_FORBIDDEN"),
            ("ranking_csv", "ASSESSMENT_PRIMARY_RANKING_CSV_MISMATCH"),
            ("numeric_csv", "ASSESSMENT_NUMERIC_SHORTLIST_CSV_MISMATCH"),
            ("immature_csv", "ASSESSMENT_CITATION_NOT_MATURE_CSV_MISMATCH"),
        )
        for tamper, expected_issue in cases:
            with (
                self.subTest(tamper=tamper),
                tempfile.TemporaryDirectory() as temporary,
            ):
                paths = self._write_inputs(Path(temporary), numeric_pass=True)
                arguments = self._arguments(paths)
                build_assessment_outputs(**arguments)
                self.assertEqual(validate_assessment_outputs(**arguments), [])

                if tamper in {"candidate", "numeric", "immature"}:
                    target = {
                        "candidate": paths["assessment"],
                        "numeric": paths["numeric"],
                        "immature": paths["immature"],
                    }[tamper]
                    table = pq.read_table(target)
                    rows = table.to_pylist()
                    rows[0]["status"] = "RECENT_BOUNDARY_AUDITED_CANDIDATE"
                    pq.write_table(
                        pa.Table.from_pylist(rows, schema=table.schema), target
                    )
                elif tamper in {"summary", "fake_selected"}:
                    summary = json.loads(paths["summary"].read_text(encoding="utf-8"))
                    if tamper == "summary":
                        summary["counts"]["primary_scale_pairs"] = 999
                    else:
                        summary["selected_target"] = {
                            "code_a": "A01A1",
                            "code_b": "B01B1",
                        }
                    paths["summary"].write_text(json.dumps(summary), encoding="utf-8")
                else:
                    target = paths[tamper]
                    target.write_text(
                        target.read_text(encoding="utf-8") + "tampered\n",
                        encoding="utf-8",
                    )

                self.assertEqual(
                    validate_assessment_outputs(**arguments), [expected_issue]
                )

    def test_publish_is_fail_if_exists_and_rolls_back_partial_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_inputs(Path(temporary), numeric_pass=False)
            paths["output_dir"].mkdir()
            paths["numeric"].write_bytes(b"owner")
            with self.assertRaises(FileExistsError):
                build_assessment_outputs(**self._arguments(paths))
            self.assertFalse(paths["assessment"].exists())
            self.assertEqual(paths["numeric"].read_bytes(), b"owner")
            self.assertFalse(paths["immature"].exists())
            self.assertFalse(paths["summary"].exists())

        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_inputs(Path(temporary), numeric_pass=False)
            real_link = os.link
            calls = 0

            def fail_third_link(source, destination, *args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 3:
                    raise OSError("synthetic publish interruption")
                return real_link(source, destination, *args, **kwargs)

            with (
                patch.object(assessment.os, "link", side_effect=fail_third_link),
                self.assertRaisesRegex(OSError, "synthetic publish interruption"),
            ):
                build_assessment_outputs(**self._arguments(paths))
            for key in (
                "assessment",
                "numeric",
                "immature",
                "summary",
                "ranking_csv",
                "numeric_csv",
                "immature_csv",
            ):
                self.assertFalse(paths[key].exists(), key)
            self.assertEqual(list(paths["output_dir"].glob(".*.tmp")), [])

        with tempfile.TemporaryDirectory() as temporary:
            paths = self._write_inputs(Path(temporary), numeric_pass=False)
            real_write_table = assessment.pq.write_table
            calls = 0

            def fail_second_stage(table, destination, *args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 2:
                    Path(destination).write_bytes(b"partial stage")
                    raise OSError("synthetic staging interruption")
                return real_write_table(table, destination, *args, **kwargs)

            with (
                patch.object(
                    assessment.pq, "write_table", side_effect=fail_second_stage
                ),
                self.assertRaisesRegex(OSError, "synthetic staging interruption"),
            ):
                build_assessment_outputs(**self._arguments(paths))
            for key in (
                "assessment",
                "numeric",
                "immature",
                "summary",
                "ranking_csv",
                "numeric_csv",
                "immature_csv",
            ):
                self.assertFalse(paths[key].exists(), key)
            self.assertEqual(list(paths["output_dir"].glob(".*.tmp")), [])

    def _config(self):
        return load_and_validate_config(
            PROJECT_ROOT / "config" / "screening-recency-v0.2.toml"
        )

    def _arguments(self, paths):
        return {
            "structural_pairs_path": paths["pairs"],
            "structural_membership_path": paths["members"],
            "version_pair_audit_path": paths["version"],
            "primary_ranking_path": paths["ranking"],
            "pair_citation_windows_path": paths["windows"],
            "candidate_assessment_output_path": paths["assessment"],
            "numeric_pass_output_path": paths["numeric"],
            "citation_not_mature_output_path": paths["immature"],
            "run_summary_output_path": paths["summary"],
            "primary_ranking_csv_output_path": paths["ranking_csv"],
            "numeric_pass_csv_output_path": paths["numeric_csv"],
            "citation_not_mature_csv_output_path": paths["immature_csv"],
            "config": self._config(),
        }

    def _write_inputs(self, root: Path, *, numeric_pass: bool):
        input_dir = root / "input"
        output_dir = root / "output"
        input_dir.mkdir()
        paths = {
            "pairs": input_dir / "structural.parquet",
            "members": input_dir / "membership.parquet",
            "version": input_dir / "version.parquet",
            "ranking": input_dir / "ranking.parquet",
            "windows": input_dir / "windows.parquet",
            "assessment": output_dir / "candidate_assessment.parquet",
            "numeric": output_dir / "numeric_pass_shortlist.parquet",
            "immature": output_dir / "citation_not_mature_candidates.parquet",
            "summary": output_dir / "run-summary.json",
            "ranking_csv": output_dir / "primary_ranking.csv",
            "numeric_csv": output_dir / "numeric_pass_shortlist.csv",
            "immature_csv": output_dir / "citation_not_mature_candidates.csv",
            "output_dir": output_dir,
        }
        pairs = [
            self._pair("A01A1", "B01B1", date(2021, 11, 29), 30, 2, True, False),
            self._pair("A01A2", "B01B2", date(2021, 11, 29), 30, 2, True, False),
            self._pair("A01A3", "B01B3", date(2020, 1, 23), 30, 1, True, False),
            self._pair("A01A4", "B01B4", date(2020, 1, 1), 21, 1, False, False),
        ]
        pq.write_table(pa.Table.from_pylist(pairs), paths["pairs"])

        members = []
        for code_a, code_b, prefix, count in (
            ("A01A1", "B01B1", "SHARED", 30),
            ("A01A2", "B01B2", "SHARED", 30),
            ("A01A3", "B01B3", "THIRD", 30),
            ("A01A4", "B01B4", "SMALL", 21),
        ):
            members.extend(
                {
                    "code_a": code_a,
                    "code_b": code_b,
                    "patent_id": f"{prefix}-{index:02d}",
                }
                for index in range(count)
            )
        pq.write_table(pa.Table.from_pylist(members), paths["members"])

        version_rows = [
            self._version("A01A1", "B01B1", date(2021, 11, 29), "PASS", "PASS", "PASS"),
            self._version(
                "A01A2",
                "B01B2",
                date(2021, 11, 29),
                "CONCORDANCE_REQUIRED",
                "PASS",
                "CONCORDANCE_REQUIRED",
            ),
            self._version("A01A3", "B01B3", date(2020, 1, 23), "FAIL", "FAIL", "FAIL"),
        ]
        pq.write_table(pa.Table.from_pylist(version_rows), paths["version"])

        first_median = 0.0 if numeric_pass else 2.0
        first_zero = 1.0 if numeric_pass else 0.4
        first_midrank = 0.25 if numeric_pass else 0.5
        ranking_rows = [
            self._ranking(
                1,
                1,
                "A01A1",
                "B01B1",
                date(2021, 11, 29),
                15,
                first_median,
                first_zero,
                first_midrank,
                numeric_pass,
                "RECENT_NUMERIC_PASS"
                if numeric_pass
                else "RECENT_STRUCTURAL_CANDIDATE",
                []
                if numeric_pass
                else [
                    "MEDIAN_CITATIONS_TOO_HIGH",
                    "ZERO_CITATION_SHARE_TOO_LOW",
                    "CITATION_PERCENTILE_TOO_HIGH",
                ],
            ),
            self._ranking(
                2,
                2,
                "A01A2",
                "B01B2",
                date(2021, 11, 29),
                15,
                2.0,
                0.4,
                0.75 if numeric_pass else 0.5,
                False,
                "RECENT_STRUCTURAL_CANDIDATE",
                [
                    "MEDIAN_CITATIONS_TOO_HIGH",
                    "ZERO_CITATION_SHARE_TOO_LOW",
                    "CITATION_PERCENTILE_TOO_HIGH",
                ],
            ),
            self._ranking(
                3,
                1,
                "A01A3",
                "B01B3",
                date(2020, 1, 23),
                14,
                0.0,
                1.0,
                None,
                False,
                "RECENT_CITATION_NOT_MATURE",
                ["CITATION_WINDOW_SAMPLE_TOO_SMALL"],
                peer_count=0,
            ),
        ]
        pq.write_table(pa.Table.from_pylist(ranking_rows), paths["ranking"])

        windows = []
        for pair in pairs:
            for years, eligible, median in ((1, 15, 0.0), (2, 12, 1.0), (3, 8, 2.0)):
                if pair["code_a"] == "A01A1" and years == 1:
                    median = first_median
                elif pair["code_a"] == "A01A2" and years == 1:
                    median = 2.0
                elif pair["code_a"] == "A01A3" and years == 1:
                    eligible = 14
                    median = 0.0
                zero = 1.0 if median == 0 else 0.4
                windows.append(
                    {
                        "code_a": pair["code_a"],
                        "code_b": pair["code_b"],
                        "origin_date": pair["origin_date"],
                        "patent_count": pair["patent_count"],
                        "meets_primary_scale_30": pair["meets_primary_scale_30"],
                        "window_years": years,
                        "eligible_patent_count": eligible,
                        "mean_forward_citations": float(median),
                        "median_forward_citations": float(median),
                        "p90_forward_citations": int(median),
                        "zero_citation_share": zero,
                    }
                )
        pq.write_table(pa.Table.from_pylist(windows), paths["windows"])
        return paths

    @staticmethod
    def _pair(code_a, code_b, origin, patents, origin_count, primary, scale_50):
        return {
            "code_a": code_a,
            "code_b": code_b,
            "origin_date": origin,
            "patent_count": patents,
            "origin_patent_count": origin_count,
            "follow_on_patent_count": patents - origin_count,
            "recent_member_grant_count": 2,
            "recent_follow_on_grant_count": 1,
            "recent_member_grant_share": 2 / patents,
            "last_filing_date": date(2024, 1, 1),
            "last_filing_lag_days": 365,
            "meets_scale_20": True,
            "meets_primary_scale_30": primary,
            "meets_scale_50": scale_50,
            "meets_scale_100": False,
        }

    @staticmethod
    def _version(code_a, code_b, origin, version, role, combined):
        return {
            "code_a": code_a,
            "code_b": code_b,
            "origin_date": origin,
            "version_batch_id": 1,
            "version_disposition": version,
            "origin_role_disposition": role,
            "audit_disposition": combined,
            "audit_blockers": [] if combined == "PASS" else [combined],
        }

    @staticmethod
    def _ranking(
        display_rank,
        tie_rank,
        code_a,
        code_b,
        origin,
        eligible,
        median,
        zero,
        midrank,
        numeric,
        status,
        reasons,
        *,
        peer_count=2,
    ):
        return {
            "display_rank": display_rank,
            "same_origin_date_rank": tie_rank,
            "code_a": code_a,
            "code_b": code_b,
            "origin_date": origin,
            "origin_year": origin.year,
            "patent_count": 30,
            "eligible_patent_count_1y": eligible,
            "origin_year_peer_count_1y": peer_count,
            "mean_forward_citations_1y": median,
            "median_forward_citations_1y": median,
            "p90_forward_citations_1y": int(median),
            "zero_citation_share_1y": zero,
            "low_citation_midrank_1y": midrank,
            "numeric_gate_pass": numeric,
            "status": status,
            "reason_codes": reasons,
        }


if __name__ == "__main__":
    unittest.main()
