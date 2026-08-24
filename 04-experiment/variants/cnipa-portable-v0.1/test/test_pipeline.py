from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))

from cnipa_portable.config import PipelineConfig  # noqa: E402
from cnipa_portable.pipeline import run_all  # noqa: E402


class PortableCnipaPipelineTests(unittest.TestCase):
    def test_runs_four_stages_from_configured_roots_and_applies_latest_gates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_root = root / "source"
            output_root = root / "run"
            self._write_source_tree(source_root)
            config = PipelineConfig(
                input_root=source_root,
                output_root=output_root,
                citation_roots=(source_root,),
                start_date=date(2024, 1, 1),
                end_date=date(2024, 12, 31),
                min_members=2,
                min_follow_on=1,
                min_prior_patents=0,
                min_origin_date=date(2024, 1, 1),
                max_median_observed_fc=1.0,
                min_zero_fc_share=0.5,
                require_different_subclass=True,
            )

            summary = run_all(config)

            self.assertEqual(summary["status"], "PASS")
            self.assertEqual(summary["candidate_count"], 1)
            ranking = pq.read_table(output_root / "ranking.parquet").to_pylist()
            self.assertEqual(ranking[0]["code_a"], "A01K1")
            self.assertEqual(ranking[0]["code_b"], "H03M7")
            self.assertEqual(ranking[0]["zero_fc_share"], 0.5)
            self.assertTrue(
                all(
                    path.is_relative_to(output_root)
                    for path in output_root.rglob("*")
                    if path.is_file()
                )
            )

    def test_refuses_to_overwrite_an_existing_stage_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_root = root / "source"
            output_root = root / "run"
            self._write_source_tree(source_root)
            config = PipelineConfig(
                input_root=source_root,
                output_root=output_root,
                citation_roots=(source_root,),
                min_members=2,
                min_follow_on=1,
                min_prior_patents=0,
                min_origin_date=date(2024, 1, 1),
            )

            run_all(config)
            with self.assertRaises(FileExistsError):
                run_all(config)

    def _write_source_tree(self, source_root: Path) -> None:
        batch = source_root / "release_date=2024-08-01/batches/part-0/batch-0"
        batch.mkdir(parents=True)
        documents = [
            {
                "source_record_id": "R1",
                "grant_publication_id": "CN123456789B",
                "application_id_standard": "APP1",
                "grant_publication_date": date(2024, 8, 1),
                "filing_date": date(2024, 1, 1),
                "title": "fixture one",
                "package_date": "20240801",
                "release_date": "2024-08-01",
                "legal_type": "invention",
            },
            {
                "source_record_id": "R2",
                "grant_publication_id": "CN987654321B",
                "application_id_standard": "APP2",
                "grant_publication_date": date(2024, 9, 1),
                "filing_date": date(2024, 2, 1),
                "title": "fixture two",
                "package_date": "20240901",
                "release_date": "2024-09-01",
                "legal_type": "invention",
            },
        ]
        pq.write_table(pa.Table.from_pylist(documents), batch / "documents.parquet")
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {"source_record_id": "R1", "record_status": "PARSE_PASS"},
                    {"source_record_id": "R2", "record_status": "PARSE_PASS"},
                ]
            ),
            batch / "record_status.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "source_record_id": "R1",
                        "ipc_main_group": "A01K1",
                        "ipc_version_date": date(2024, 1, 1),
                    },
                    {
                        "source_record_id": "R1",
                        "ipc_main_group": "H03M7",
                        "ipc_version_date": date(2024, 1, 1),
                    },
                    {
                        "source_record_id": "R2",
                        "ipc_main_group": "A01K1",
                        "ipc_version_date": date(2024, 1, 1),
                    },
                    {
                        "source_record_id": "R2",
                        "ipc_main_group": "H03M7",
                        "ipc_version_date": date(2024, 1, 1),
                    },
                ]
            ),
            batch / "ipc_observations.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "source_record_id": "R2",
                        "cited_country": "CN",
                        "cited_document_number": "123456789",
                        "cited_kind": "B",
                    },
                    {
                        "source_record_id": "R2",
                        "cited_country": "US",
                        "cited_document_number": "123456789",
                        "cited_kind": "B",
                    },
                    {
                        "source_record_id": "R2",
                        "cited_country": "CN",
                        "cited_document_number": "bad",
                        "cited_kind": "B",
                    },
                ]
            ),
            batch / "citation_observations.parquet",
        )


if __name__ == "__main__":
    unittest.main()
