# ruff: noqa: I001

import csv
import io
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

import recency_test_bootstrap  # noqa: F401
from recency_domain import citation_pipeline
from recency_domain.citation_pipeline import (
    build_citation_outputs,
    validate_citation_outputs,
)
from recency_domain.config import load_and_validate_config

PROJECT_ROOT = Path(__file__).resolve().parents[4]
SOURCE_COLUMNS = (
    "patent_id",
    "citation_sequence",
    "citation_patent_id",
    "citation_date",
    "record_name",
    "wipo_kind",
    "citation_category",
)


class CitationPipelineTests(unittest.TestCase):
    def test_streams_distinct_focal_edges_and_keeps_only_complete_window_denominators(
        self,
    ):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = self._paths(root)
            members = [
                {
                    "code_a": "A01A1",
                    "code_b": "B01B1",
                    "patent_id": f"P{index:02d}",
                    "patent_date": (
                        date(2021, 12, 31) if index < 15 else date(2024, 6, 1)
                    ),
                }
                for index in range(30)
            ]
            pairs = [
                {
                    "code_a": "A01A1",
                    "code_b": "B01B1",
                    "origin_date": date(2021, 1, 1),
                    "patent_count": 30,
                    "meets_primary_scale_30": True,
                }
            ]
            clocks = [
                {"patent_id": row["patent_id"], "patent_date": row["patent_date"]}
                for row in members
            ] + [
                {
                    "patent_id": "DESIGN_CITER",
                    "patent_date": date(2022, 12, 31),
                },
                {"patent_id": "C_AFTER", "patent_date": date(2023, 1, 1)},
                {"patent_id": "C_SAME", "patent_date": date(2021, 12, 31)},
            ]
            citation_rows = [
                self._citation("DESIGN_CITER", "P00", 1),
                self._citation("C_AFTER", "P00", 3),
                self._citation("C_SAME", "P00", 4),
                self._citation("C_MISSING", "P00", 5),
                self._citation("DESIGN_CITER", "OUTSIDE", 6),
                self._citation("DESIGN_CITER", "P00", 2),
            ]
            self._write_inputs(paths, pairs, members, clocks, citation_rows)

            real_zip_open = citation_pipeline.zipfile.ZipFile.open
            citation_member_opens = 0

            def counting_zip_open(archive, name, *args, **kwargs):
                nonlocal citation_member_opens
                if name == "g_us_patent_citation.tsv":
                    citation_member_opens += 1
                return real_zip_open(archive, name, *args, **kwargs)

            with patch.object(
                citation_pipeline.zipfile.ZipFile,
                "open",
                new=counting_zip_open,
            ):
                result = build_citation_outputs(
                    structural_pairs_path=paths["pairs"],
                    structural_membership_path=paths["members"],
                    all_grant_clock_path=paths["clock"],
                    citation_zip_path=paths["citations"],
                    citation_zip_member="g_us_patent_citation.tsv",
                    filtered_hits_output_path=paths["hits"],
                    member_window_output_path=paths["member_windows"],
                    pair_window_output_path=paths["pair_windows"],
                    primary_ranking_output_path=paths["ranking"],
                    config=self._config(),
                    block_size=256,
                )

            self.assertEqual(result.source_row_count, 6)
            self.assertGreater(result.source_batch_count, 1)
            self.assertEqual(citation_member_opens, 1)
            self.assertEqual(result.raw_focal_hit_row_count, 5)
            self.assertEqual(result.distinct_focal_edge_count, 4)
            self.assertEqual(result.duplicate_focal_edge_count, 1)
            self.assertEqual(result.missing_grant_date_edge_count, 1)
            self.assertEqual(result.nonpositive_time_edge_count, 1)

            hits = pq.read_table(paths["hits"]).to_pylist()
            self.assertEqual(len(hits), 4)
            self.assertEqual(
                sum(row["citing_patent_id"] == "DESIGN_CITER" for row in hits), 1
            )
            self.assertNotIn("OUTSIDE", {row["cited_patent_id"] for row in hits})

            windows = {
                (row["patent_id"], row["window_years"]): row
                for row in pq.read_table(paths["member_windows"]).to_pylist()
            }
            self.assertEqual(windows[("P00", 1)]["forward_citation_count"], 1)
            self.assertEqual(windows[("P00", 2)]["forward_citation_count"], 2)
            self.assertEqual(windows[("P00", 3)]["forward_citation_count"], 2)
            self.assertEqual(windows[("P01", 1)]["forward_citation_count"], 0)
            self.assertTrue(windows[("P01", 1)]["window_complete"])
            self.assertIsNone(windows[("P20", 1)]["forward_citation_count"])
            self.assertFalse(windows[("P20", 1)]["window_complete"])

            pair_windows = {
                row["window_years"]: row
                for row in pq.read_table(paths["pair_windows"]).to_pylist()
            }
            self.assertEqual(pair_windows[1]["eligible_patent_count"], 15)
            self.assertEqual(pair_windows[1]["zero_citation_share"], 14 / 15)
            self.assertEqual(pair_windows[1]["median_forward_citations"], 0.0)

            ranking = pq.read_table(paths["ranking"]).to_pylist()
            self.assertEqual(len(ranking), 1)
            self.assertEqual(ranking[0]["origin_year_peer_count_1y"], 1)
            self.assertEqual(ranking[0]["status"], "RECENT_STRUCTURAL_CANDIDATE")
            self.assertIn("ORIGIN_YEAR_PEER_SET_TOO_SMALL", ranking[0]["reason_codes"])
            validation_arguments = {
                "structural_pairs_path": paths["pairs"],
                "structural_membership_path": paths["members"],
                "all_grant_clock_path": paths["clock"],
                "citation_zip_path": paths["citations"],
                "citation_zip_member": "g_us_patent_citation.tsv",
                "filtered_hits_output_path": paths["hits"],
                "member_window_output_path": paths["member_windows"],
                "pair_window_output_path": paths["pair_windows"],
                "primary_ranking_output_path": paths["ranking"],
                "config": self._config(),
                "block_size": 256,
            }
            self.assertEqual(validate_citation_outputs(**validation_arguments), [])
            tampered = pq.read_table(paths["ranking"]).to_pylist()
            tampered[0]["status"] = "RECENT_NUMERIC_PASS"
            pq.write_table(
                pa.Table.from_pylist(tampered, schema=pq.read_schema(paths["ranking"])),
                paths["ranking"],
            )
            self.assertEqual(
                validate_citation_outputs(**validation_arguments),
                ["CITATION_PRIMARY_RANKING_OUTPUT_MISMATCH"],
            )

            with self.assertRaises(FileExistsError):
                build_citation_outputs(
                    structural_pairs_path=paths["pairs"],
                    structural_membership_path=paths["members"],
                    all_grant_clock_path=paths["clock"],
                    citation_zip_path=paths["citations"],
                    citation_zip_member="g_us_patent_citation.tsv",
                    filtered_hits_output_path=paths["hits"],
                    member_window_output_path=paths["member_windows"],
                    pair_window_output_path=paths["pair_windows"],
                    primary_ranking_output_path=paths["ranking"],
                    config=self._config(),
                )

    def test_uses_same_year_lower_midrank_but_codes_alone_stabilize_origin_ties(
        self,
    ):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = self._paths(root)
            specifications = [
                ("NEW1", "NEW2", date(2022, 5, 1), 15, "singleton"),
                ("ZPASS1", "ZPASS2", date(2021, 11, 29), 15, "late_only"),
                ("AFAIL1", "AFAIL2", date(2021, 11, 29), 15, "one"),
                ("BPASS1", "BPASS2", date(2021, 10, 1), 15, "zero"),
                ("DFAIL1", "DFAIL2", date(2021, 9, 1), 15, "two"),
                ("IMM1", "IMM2", date(2020, 1, 1), 14, "immature"),
            ]
            pairs = []
            members = []
            clocks = []
            citation_rows = []
            sequence = 0
            for code_a, code_b, origin, mature_count, pattern in specifications:
                pairs.append(
                    {
                        "code_a": code_a,
                        "code_b": code_b,
                        "origin_date": origin,
                        "patent_count": 30,
                        "meets_primary_scale_30": True,
                    }
                )
                for index in range(30):
                    patent_id = f"{code_a}-P{index:02d}"
                    if index < mature_count:
                        grant = (
                            date(2023, 1, 1)
                            if origin.year in {2020, 2022}
                            else date(2021, 1, 1)
                        )
                    else:
                        grant = date(2024, 1, 1)
                    member = {
                        "code_a": code_a,
                        "code_b": code_b,
                        "patent_id": patent_id,
                        "patent_date": grant,
                    }
                    members.append(member)
                    clocks.append({"patent_id": patent_id, "patent_date": grant})
                    if index >= mature_count:
                        continue
                    if pattern in {"one", "two"}:
                        sequence += 1
                        citation_rows.append(
                            self._citation("C_ONE_2021", patent_id, sequence)
                        )
                    if pattern == "two":
                        sequence += 1
                        citation_rows.append(
                            self._citation("C_TWO_2021", patent_id, sequence)
                        )
                    if pattern == "late_only":
                        sequence += 1
                        citation_rows.append(
                            self._citation("C_AFTER_ONE", patent_id, sequence)
                        )
                        sequence += 1
                        citation_rows.append(
                            self._citation("C_TWO_YEAR_END", patent_id, sequence)
                        )
            clocks.extend(
                [
                    {"patent_id": "C_ONE_2021", "patent_date": date(2021, 6, 1)},
                    {"patent_id": "C_TWO_2021", "patent_date": date(2022, 1, 1)},
                    {"patent_id": "C_AFTER_ONE", "patent_date": date(2022, 1, 2)},
                    {
                        "patent_id": "C_TWO_YEAR_END",
                        "patent_date": date(2023, 1, 1),
                    },
                ]
            )
            self._write_inputs(paths, pairs, members, clocks, citation_rows)

            build_citation_outputs(
                structural_pairs_path=paths["pairs"],
                structural_membership_path=paths["members"],
                all_grant_clock_path=paths["clock"],
                citation_zip_path=paths["citations"],
                citation_zip_member="g_us_patent_citation.tsv",
                filtered_hits_output_path=paths["hits"],
                member_window_output_path=paths["member_windows"],
                pair_window_output_path=paths["pair_windows"],
                primary_ranking_output_path=paths["ranking"],
                config=self._config(),
                block_size=512,
            )

            ranking_rows = pq.read_table(paths["ranking"]).to_pylist()
            ranking = {row["code_a"]: row for row in ranking_rows}
            self.assertEqual(ranking["ZPASS1"]["origin_year_peer_count_1y"], 4)
            self.assertEqual(ranking["BPASS1"]["origin_year_peer_count_1y"], 4)
            self.assertEqual(ranking["ZPASS1"]["low_citation_midrank_1y"], 0.25)
            self.assertEqual(ranking["BPASS1"]["low_citation_midrank_1y"], 0.25)
            self.assertEqual(ranking["AFAIL1"]["low_citation_midrank_1y"], 0.625)
            self.assertEqual(ranking["DFAIL1"]["low_citation_midrank_1y"], 0.875)
            self.assertEqual(ranking["ZPASS1"]["status"], "RECENT_NUMERIC_PASS")
            self.assertEqual(ranking["BPASS1"]["status"], "RECENT_NUMERIC_PASS")
            self.assertEqual(ranking["AFAIL1"]["status"], "RECENT_STRUCTURAL_CANDIDATE")
            self.assertIn(
                "ZERO_CITATION_SHARE_TOO_LOW", ranking["AFAIL1"]["reason_codes"]
            )
            self.assertEqual(
                ranking["NEW1"]["reason_codes"], ["ORIGIN_YEAR_PEER_SET_TOO_SMALL"]
            )
            self.assertEqual(ranking["IMM1"]["status"], "RECENT_CITATION_NOT_MATURE")

            ordered_codes = [row["code_a"] for row in ranking_rows]
            self.assertEqual(
                ordered_codes,
                ["NEW1", "AFAIL1", "ZPASS1", "BPASS1", "DFAIL1", "IMM1"],
            )
            self.assertEqual(ranking["AFAIL1"]["same_origin_date_rank"], 1)
            self.assertEqual(ranking["ZPASS1"]["same_origin_date_rank"], 2)
            self.assertNotIn("weighted_score", ranking["ZPASS1"])

            pair_windows = {
                (row["code_a"], row["window_years"]): row
                for row in pq.read_table(paths["pair_windows"]).to_pylist()
            }
            self.assertEqual(
                pair_windows[("ZPASS1", 1)]["median_forward_citations"], 0.0
            )
            self.assertEqual(
                pair_windows[("ZPASS1", 2)]["median_forward_citations"], 2.0
            )
            self.assertEqual(ranking["ZPASS1"]["status"], "RECENT_NUMERIC_PASS")

    def test_rejects_snapshot_header_drift_before_publishing_any_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = self._paths(root)
            pairs = [
                {
                    "code_a": "A01A1",
                    "code_b": "B01B1",
                    "origin_date": date(2021, 1, 1),
                    "patent_count": 30,
                    "meets_primary_scale_30": True,
                }
            ]
            members = [
                {
                    "code_a": "A01A1",
                    "code_b": "B01B1",
                    "patent_id": f"P{index:02d}",
                    "patent_date": date(2021, 1, 1),
                }
                for index in range(30)
            ]
            clocks = [
                {"patent_id": row["patent_id"], "patent_date": row["patent_date"]}
                for row in members
            ]
            self._write_inputs(paths, pairs, members, clocks, [])
            drifted_columns = (
                "patent_id",
                "citation_patent_id",
                "citation_sequence",
                "citation_date",
                "record_name",
                "wipo_kind",
                "citation_category",
            )
            buffer = io.StringIO(newline="")
            writer = csv.DictWriter(
                buffer,
                fieldnames=drifted_columns,
                delimiter="\t",
                lineterminator="\n",
            )
            writer.writeheader()
            with zipfile.ZipFile(
                paths["citations"], "w", zipfile.ZIP_DEFLATED
            ) as archive:
                archive.writestr("g_us_patent_citation.tsv", buffer.getvalue())

            with self.assertRaisesRegex(ValueError, "citation source header mismatch"):
                build_citation_outputs(
                    structural_pairs_path=paths["pairs"],
                    structural_membership_path=paths["members"],
                    all_grant_clock_path=paths["clock"],
                    citation_zip_path=paths["citations"],
                    citation_zip_member="g_us_patent_citation.tsv",
                    filtered_hits_output_path=paths["hits"],
                    member_window_output_path=paths["member_windows"],
                    pair_window_output_path=paths["pair_windows"],
                    primary_ranking_output_path=paths["ranking"],
                    config=self._config(),
                )
            self.assertFalse(
                any(
                    paths[name].exists()
                    for name in ("hits", "member_windows", "pair_windows", "ranking")
                )
            )

    def test_publish_failure_rolls_back_every_output_created_by_the_call(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first.parquet"
            second = root / "second.parquet"
            schema = pa.schema([("value", pa.int64())])
            rows = [{"value": 1}]
            real_link = citation_pipeline.os.link
            real_replace = citation_pipeline.os.replace
            link_calls = 0
            replace_calls = 0

            def fail_second_link(source, target, **kwargs):
                nonlocal link_calls
                link_calls += 1
                if link_calls == 2:
                    raise OSError("injected second publish failure")
                return real_link(source, target, **kwargs)

            def fail_second_replace(source, target):
                nonlocal replace_calls
                replace_calls += 1
                if replace_calls == 2:
                    raise OSError("injected second publish failure")
                return real_replace(source, target)

            with (
                patch.object(
                    citation_pipeline.os, "link", side_effect=fail_second_link
                ),
                patch.object(
                    citation_pipeline.os,
                    "replace",
                    side_effect=fail_second_replace,
                ),
                self.assertRaisesRegex(OSError, "injected second publish failure"),
            ):
                citation_pipeline._publish_parquet_set(
                    ((rows, schema, first), (rows, schema, second))
                )

            self.assertFalse(first.exists())
            self.assertFalse(second.exists())
            self.assertEqual(list(root.glob(".*.tmp")), [])

    def test_publish_race_never_overwrites_a_newly_created_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first.parquet"
            second = root / "second.parquet"
            schema = pa.schema([("value", pa.int64())])
            rows = [{"value": 1}]
            marker = b"concurrent-owner"
            real_link = citation_pipeline.os.link
            real_replace = citation_pipeline.os.replace

            def racing_link(source, target, **kwargs):
                Path(target).write_bytes(marker)
                return real_link(source, target, **kwargs)

            def racing_replace(source, target):
                Path(target).write_bytes(marker)
                return real_replace(source, target)

            with (
                patch.object(citation_pipeline.os, "link", side_effect=racing_link),
                patch.object(
                    citation_pipeline.os, "replace", side_effect=racing_replace
                ),
                self.assertRaises(FileExistsError),
            ):
                citation_pipeline._publish_parquet_set(
                    ((rows, schema, first), (rows, schema, second))
                )

            self.assertEqual(first.read_bytes(), marker)
            self.assertFalse(second.exists())
            self.assertEqual(list(root.glob(".*.tmp")), [])

    def _config(self):
        return load_and_validate_config(
            PROJECT_ROOT / "config/screening-recency-v0.2.toml"
        )

    def _paths(self, root):
        return {
            "pairs": root / "pairs.parquet",
            "members": root / "members.parquet",
            "clock": root / "clock.parquet",
            "citations": root / "g_us_patent_citation.tsv.zip",
            "hits": root / "hits.parquet",
            "member_windows": root / "member-windows.parquet",
            "pair_windows": root / "pair-windows.parquet",
            "ranking": root / "ranking.parquet",
        }

    def _citation(self, citing, cited, sequence):
        return {
            "patent_id": citing,
            "citation_sequence": str(sequence),
            "citation_patent_id": cited,
            "citation_date": "2022-01-01",
            "record_name": "test",
            "wipo_kind": "B2",
            "citation_category": "cited by examiner",
        }

    def _write_inputs(self, paths, pairs, members, clocks, citation_rows):
        pq.write_table(pa.Table.from_pylist(pairs), paths["pairs"])
        pq.write_table(pa.Table.from_pylist(members), paths["members"])
        pq.write_table(pa.Table.from_pylist(clocks), paths["clock"])
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(
            buffer,
            fieldnames=SOURCE_COLUMNS,
            delimiter="\t",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(citation_rows)
        with zipfile.ZipFile(paths["citations"], "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("g_us_patent_citation.tsv", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
