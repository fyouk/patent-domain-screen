# ruff: noqa: I001

import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq

import recency_test_bootstrap  # noqa: F401
from recency_domain import version_audit
from recency_domain.version_audit import (
    _assign_batches,
    _write_parquet_set,
    build_version_audit_outputs,
    validate_version_audit_outputs,
)
from recency_domain.wipo import SchemeEntry, ValidityRecord


class VersionAuditPipelineTests(unittest.TestCase):
    def test_multi_output_publish_failure_rolls_back_this_call(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first.parquet"
            second = root / "second.parquet"
            schema = pa.schema([("value", pa.int64())])
            real_link = os.link
            calls = 0

            def fail_second_link(source, target, *, follow_symlinks=False):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated second-output publish failure")
                return real_link(source, target, follow_symlinks=follow_symlinks)

            with (
                mock.patch.object(
                    version_audit.os, "link", side_effect=fail_second_link
                ),
                self.assertRaises(OSError),
            ):
                _write_parquet_set(
                    (
                        ([{"value": 1}], schema, first),
                        ([{"value": 2}], schema, second),
                    )
                )
            self.assertFalse(first.exists())
            self.assertFalse(second.exists())

    def test_version_batches_never_split_an_origin_date_tie(self):
        newest = date(2022, 1, 1)
        rows = [
            {
                "code_a": f"A01B{index + 1}",
                "code_b": "C01B1",
                "origin_date": newest,
            }
            for index in range(26)
        ]
        rows.append(
            {
                "code_a": "A01Z1",
                "code_b": "C01Z1",
                "origin_date": date(2021, 12, 31),
            }
        )
        batches = _assign_batches(rows, 25)
        self.assertEqual(
            {batches[(str(row["code_a"]), str(row["code_b"]))] for row in rows[:26]},
            {1},
        )
        self.assertEqual(batches[("A01Z1", "C01Z1")], 2)

    def test_combines_wipo_version_gate_with_complete_origin_ii_role(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pairs = root / "pairs.parquet"
            membership = root / "membership.parquet"
            detail = root / "detail.parquet"
            components_out = root / "components.parquet"
            pairs_out = root / "pair-audit.parquet"
            roles_out = root / "roles.parquet"
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "code_a": "A01B1",
                            "code_b": "A01B3",
                            "origin_date": date(2021, 1, 1),
                            "patent_count": 30,
                            "origin_patent_count": 1,
                            "meets_primary_scale_30": True,
                        }
                    ]
                ),
                pairs,
            )
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "code_a": "A01B1",
                            "code_b": "A01B3",
                            "patent_id": "origin",
                            "patent_date": date(2022, 1, 1),
                            "is_origin_patent": True,
                        }
                    ]
                ),
                membership,
            )
            detail_rows = []
            for main_group in ("1", "3"):
                detail_rows.append(
                    {
                        "patent_id": "origin",
                        "ipc_sequence": main_group,
                        "classification_level": "A",
                        "section": "A",
                        "ipc_class": "01",
                        "subclass": "B",
                        "main_group": main_group,
                        "subgroup": "00",
                        "classification_value": "I",
                        "classification_status": "B",
                        "classification_data_source": "H",
                        "action_date": "2022-01-01",
                        "ipc_version_indicator": "20060101",
                    }
                )
            pq.write_table(pa.Table.from_pylist(detail_rows), detail)

            scheme = {}
            validity = {}
            for symbol in ("A01B0001000000", "A01B0003000000"):
                scheme[symbol] = SchemeEntry(
                    symbol=symbol,
                    entry_type="K",
                    editions=(date(1968, 9, 1), date(2006, 1, 1)),
                    title=symbol,
                )
                validity[symbol] = (
                    ValidityRecord(
                        symbol,
                        "K",
                        "P",
                        date(1968, 9, 1),
                        date(2005, 12, 31),
                        None,
                    ),
                    ValidityRecord(
                        symbol,
                        "K",
                        "C",
                        date(2006, 1, 1),
                        None,
                        None,
                    ),
                )

            result = build_version_audit_outputs(
                pair_path=pairs,
                membership_path=membership,
                ipc_detail_path=detail,
                component_output_path=components_out,
                pair_output_path=pairs_out,
                origin_role_output_path=roles_out,
                scheme_entries=scheme,
                validity_records=validity,
                warning_symbols=set(),
                snapshot_date=date(2024, 12, 31),
                min_code_age_years=5,
                version_batch_size=25,
            )

            self.assertEqual(result.audited_pair_count, 1)
            pair = pq.read_table(pairs_out).to_pylist()[0]
            self.assertEqual(pair["version_disposition"], "CONCORDANCE_REQUIRED")
            self.assertEqual(pair["origin_role_disposition"], "PASS")
            self.assertEqual(pair["audit_disposition"], "CONCORDANCE_REQUIRED")
            self.assertIn("VERSION_CONCORDANCE_REQUIRED", pair["audit_blockers"])
            self.assertEqual(pair["origin_joint_ii_patent_count"], 1)
            role = pq.read_table(roles_out).to_pylist()[0]
            self.assertEqual(role["pair_role"], "II")
            self.assertTrue(role["action_dates_match_grant_date"])
            validation_arguments = {
                "pair_path": pairs,
                "membership_path": membership,
                "ipc_detail_path": detail,
                "component_output_path": components_out,
                "pair_output_path": pairs_out,
                "origin_role_output_path": roles_out,
                "scheme_entries": scheme,
                "validity_records": validity,
                "warning_symbols": set(),
                "snapshot_date": date(2024, 12, 31),
                "min_code_age_years": 5,
                "version_batch_size": 25,
            }
            self.assertEqual(validate_version_audit_outputs(**validation_arguments), [])
            tampered = pq.read_table(pairs_out).to_pylist()
            tampered[0]["origin_joint_ii_patent_count"] = 999
            pq.write_table(
                pa.Table.from_pylist(tampered, schema=pq.read_schema(pairs_out)),
                pairs_out,
            )
            self.assertEqual(
                validate_version_audit_outputs(**validation_arguments),
                ["VERSION_PAIR_OUTPUT_MISMATCH"],
            )

    def test_invalid_full_symbol_row_holds_origin_role_even_when_other_rows_cover_it(
        self,
    ):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pairs = root / "pairs.parquet"
            membership = root / "membership.parquet"
            detail = root / "detail.parquet"
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "code_a": "A01B1",
                            "code_b": "A01B3",
                            "origin_date": date(2021, 1, 1),
                            "patent_count": 30,
                            "origin_patent_count": 1,
                            "meets_primary_scale_30": True,
                        }
                    ]
                ),
                pairs,
            )
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "code_a": "A01B1",
                            "code_b": "A01B3",
                            "patent_id": "origin",
                            "patent_date": date(2022, 1, 1),
                            "is_origin_patent": True,
                        }
                    ]
                ),
                membership,
            )
            detail_rows = [
                {
                    "patent_id": "origin",
                    "ipc_sequence": "1",
                    "classification_level": "A",
                    "section": "A",
                    "ipc_class": "01",
                    "subclass": "B",
                    "main_group": "1",
                    "subgroup": "00",
                    "classification_value": "I",
                    "classification_status": "B",
                    "classification_data_source": "H",
                    "action_date": "2022-01-01",
                    "ipc_version_indicator": "20060101",
                },
                {
                    "patent_id": "origin",
                    "ipc_sequence": "2",
                    "classification_level": "A",
                    "section": "A",
                    "ipc_class": "01",
                    "subclass": "B",
                    "main_group": "1",
                    "subgroup": None,
                    "classification_value": "I",
                    "classification_status": "B",
                    "classification_data_source": "H",
                    "action_date": "2022-01-01",
                    "ipc_version_indicator": "20060101",
                },
                {
                    "patent_id": "origin",
                    "ipc_sequence": "3",
                    "classification_level": "A",
                    "section": "A",
                    "ipc_class": "01",
                    "subclass": "B",
                    "main_group": "3",
                    "subgroup": "00",
                    "classification_value": "I",
                    "classification_status": "B",
                    "classification_data_source": "H",
                    "action_date": "2022-01-01",
                    "ipc_version_indicator": "20060101",
                },
            ]
            pq.write_table(pa.Table.from_pylist(detail_rows), detail)
            scheme = {}
            validity = {}
            for symbol in ("A01B0001000000", "A01B0003000000"):
                scheme[symbol] = SchemeEntry(
                    symbol=symbol,
                    entry_type="K",
                    editions=(date(1968, 9, 1), date(2006, 1, 1)),
                    title=symbol,
                )
                validity[symbol] = (
                    ValidityRecord(
                        symbol, "K", "P", date(1968, 9, 1), date(2005, 12, 31), None
                    ),
                    ValidityRecord(symbol, "K", "C", date(2006, 1, 1), None, None),
                )

            build_version_audit_outputs(
                pair_path=pairs,
                membership_path=membership,
                ipc_detail_path=detail,
                component_output_path=root / "components.parquet",
                pair_output_path=root / "pair-audit.parquet",
                origin_role_output_path=root / "roles.parquet",
                scheme_entries=scheme,
                validity_records=validity,
                warning_symbols=set(),
                snapshot_date=date(2024, 12, 31),
                min_code_age_years=5,
                version_batch_size=25,
            )

            pair = pq.read_table(root / "pair-audit.parquet").to_pylist()[0]
            self.assertEqual(pair["origin_role_disposition"], "HOLD")
            self.assertIn(
                "ORIGIN_FULL_SYMBOL_EVIDENCE_INCOMPLETE",
                pair["origin_role_reason_codes"],
            )


if __name__ == "__main__":
    unittest.main()
