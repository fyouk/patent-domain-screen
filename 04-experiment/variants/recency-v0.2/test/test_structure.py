# ruff: noqa: I001

import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

import recency_test_bootstrap  # noqa: F401
from recency_domain import structure
from recency_domain.config import load_and_validate_config
from recency_domain.structure import (
    _publish_parquet_set,
    build_structural_outputs,
    validate_structural_outputs,
)

PROJECT_ROOT = Path(__file__).resolve().parents[4]


class StructuralPipelineTests(unittest.TestCase):
    def test_multi_output_publish_failure_rolls_back_this_call(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first.parquet"
            second = root / "second.parquet"
            connection = duckdb.connect()
            real_link = os.link
            calls = 0

            def fail_second_link(source, target, *, follow_symlinks=False):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated second-output publish failure")
                return real_link(source, target, follow_symlinks=follow_symlinks)

            try:
                with (
                    mock.patch.object(
                        structure.os, "link", side_effect=fail_second_link
                    ),
                    self.assertRaises(OSError),
                ):
                    _publish_parquet_set(
                        connection,
                        (
                            ("SELECT 1 AS value", first),
                            ("SELECT 2 AS value", second),
                        ),
                    )
            finally:
                connection.close()
            self.assertFalse(first.exists())
            self.assertFalse(second.exists())

    def test_rebuilds_membership_and_requires_a_recent_follow_on_grant(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            clock_path = root / "clock.parquet"
            ipc_path = root / "ipc.parquet"
            pair_path = root / "pair.parquet"
            output_pairs = root / "structural.parquet"
            output_membership = root / "membership.parquet"

            clocks: list[dict] = []
            ipc_rows: list[dict] = []
            self._add_component_history(clocks, ipc_rows, ("A01A1", "B01B1"), "good")
            self._add_component_history(clocks, ipc_rows, ("C01C1", "D01D1"), "stale")
            self._add_pair_members(
                clocks,
                ipc_rows,
                codes=("A01A1", "B01B1"),
                prefix="good",
                recent_follow_on=True,
            )
            self._add_pair_members(
                clocks,
                ipc_rows,
                codes=("C01C1", "D01D1"),
                prefix="stale",
                recent_follow_on=False,
            )

            pq.write_table(pa.Table.from_pylist(clocks), clock_path)
            pq.write_table(pa.Table.from_pylist(ipc_rows), ipc_path)
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "code_a": "A01A1",
                            "code_b": "B01B1",
                            "origin_date": date(2020, 1, 1),
                            "patent_count": 30,
                        },
                        {
                            "code_a": "C01C1",
                            "code_b": "D01D1",
                            "origin_date": date(2020, 1, 1),
                            "patent_count": 30,
                        },
                    ]
                ),
                pair_path,
            )

            result = build_structural_outputs(
                database_path=root / "work.duckdb",
                pair_stats_path=pair_path,
                patent_clock_path=clock_path,
                patent_ipc_path=ipc_path,
                pair_output_path=output_pairs,
                membership_output_path=output_membership,
                config=load_and_validate_config(
                    PROJECT_ROOT / "config/screening-recency-v0.2.toml"
                ),
            )

            self.assertEqual(result.structural_pair_count, 1)
            self.assertEqual(result.membership_count, 30)
            pair = pq.read_table(output_pairs).to_pylist()[0]
            self.assertEqual((pair["code_a"], pair["code_b"]), ("A01A1", "B01B1"))
            self.assertEqual(pair["origin_patent_count"], 1)
            self.assertEqual(pair["follow_on_patent_count"], 29)
            self.assertEqual(pair["recent_follow_on_grant_count"], 1)
            self.assertEqual(pair["recent_member_grant_count"], 1)
            self.assertTrue(pair["meets_primary_scale_30"])
            self.assertEqual(pair["origin_joint_inventive_patent_count"], 1)

            members = pq.read_table(output_membership).to_pylist()
            self.assertEqual(sum(member["is_origin_patent"] for member in members), 1)
            self.assertEqual(
                sum(member["is_recent_follow_on_grant"] for member in members), 1
            )
            self.assertTrue(all(member["code_a_has_inventive"] for member in members))
            self.assertTrue(all(member["code_b_has_inventive"] for member in members))

            config = load_and_validate_config(
                PROJECT_ROOT / "config/screening-recency-v0.2.toml"
            )
            self.assertEqual(
                validate_structural_outputs(
                    database_path=root / "validate.duckdb",
                    pair_stats_path=pair_path,
                    patent_clock_path=clock_path,
                    patent_ipc_path=ipc_path,
                    pair_output_path=output_pairs,
                    membership_output_path=output_membership,
                    config=config,
                ),
                [],
            )

            table = pq.read_table(output_pairs)
            recent_index = table.schema.get_field_index("recent_follow_on_grant_count")
            table = table.set_column(
                recent_index,
                "recent_follow_on_grant_count",
                pa.array([99], type=table.schema.field(recent_index).type),
            )
            pq.write_table(table, output_pairs)
            self.assertIn(
                "STRUCTURE_PAIR_METRICS_MISMATCH",
                validate_structural_outputs(
                    database_path=root / "validate-tampered.duckdb",
                    pair_stats_path=pair_path,
                    patent_clock_path=clock_path,
                    patent_ipc_path=ipc_path,
                    pair_output_path=output_pairs,
                    membership_output_path=output_membership,
                    config=config,
                ),
            )

    def _add_component_history(self, clocks, ipc_rows, codes, prefix):
        for side, code in enumerate(codes):
            for index in range(50):
                filing = date(2010, 1, 1) + timedelta(days=index)
                patent_id = f"{prefix}-history-{side}-{index}"
                clocks.append(
                    {
                        "patent_id": patent_id,
                        "filing_date": filing,
                        "patent_date": filing + timedelta(days=365),
                        "patent_title": patent_id,
                        "wipo_kind": "B2",
                    }
                )
                ipc_rows.append(
                    {
                        "patent_id": patent_id,
                        "ipc_main_group": code,
                        "has_inventive": True,
                        "has_additional": False,
                    }
                )

    def _add_pair_members(self, clocks, ipc_rows, *, codes, prefix, recent_follow_on):
        for index in range(30):
            filing = date(2020, 1, 1) + timedelta(days=index)
            if index == 0 and not recent_follow_on or index == 29 and recent_follow_on:
                grant = date(2023, 1, 1)
            else:
                grant = date(2022, 1, 1)
            patent_id = f"{prefix}-member-{index}"
            clocks.append(
                {
                    "patent_id": patent_id,
                    "filing_date": filing,
                    "patent_date": grant,
                    "patent_title": patent_id,
                    "wipo_kind": "B2",
                }
            )
            for code in codes:
                ipc_rows.append(
                    {
                        "patent_id": patent_id,
                        "ipc_main_group": code,
                        "has_inventive": True,
                        "has_additional": False,
                    }
                )


if __name__ == "__main__":
    unittest.main()
