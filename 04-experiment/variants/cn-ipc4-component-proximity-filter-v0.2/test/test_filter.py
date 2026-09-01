from __future__ import annotations

from datetime import date
import importlib
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


VARIANT_ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = VARIANT_ROOT / "code"
FILTER_MODULE = CODE_ROOT / "cn_ipc4_proximity/filter.py"
sys.path.insert(0, str(CODE_ROOT))


def _load_modules():
    if not FILTER_MODULE.is_file():
        raise AssertionError("IPC component-proximity filter engine is missing")
    filter_module = importlib.import_module("cn_ipc4_proximity.filter")
    return filter_module


def _pair(
    code_a: str,
    code_b: str,
    *,
    origin: date,
    applications: int,
    status: str,
) -> dict[str, object]:
    return {
        "code_a": code_a,
        "code_b": code_b,
        "origin_date": origin,
        "application_count": applications,
        "follow_on_application_count": max(applications - 1, 0),
        "recent_application_count": applications // 2,
        "recent_application_share": 0.5,
        "pair_status": status,
        "scale_tier": "A" if applications >= 100 else "B",
        "reason_codes": [],
    }


class ProximityFilterEngineTests(unittest.TestCase):
    def test_filters_complete_pair_ledger_without_silent_deletion(self):
        module = _load_modules()
        early = "EARLY_LARGE_TRAJECTORY_REFERENCE"
        scale_fail = "IPC4_TRAJECTORY_SCALE_INSUFFICIENT"
        pair_rows = [
            _pair("G06F", "G06Q", origin=date(1997, 8, 15), applications=100, status=early),
            _pair("G06N", "G06V", origin=date(2011, 1, 31), applications=80, status=early),
            _pair("G06Q", "G16H", origin=date(2005, 2, 6), applications=60, status=early),
            _pair("G06Q", "H02J", origin=date(2005, 9, 13), applications=50, status=early),
            _pair("H01B", "H01M", origin=date(2021, 1, 1), applications=40, status=scale_fail),
            _pair("H01B", "H10F", origin=date(2020, 10, 22), applications=30, status=scale_fail),
            _pair("G00F", "H02J", origin=date(2020, 1, 1), applications=20, status=scale_fail),
        ]
        sample_rows = [
            {
                "code_a": row["code_a"],
                "code_b": row["code_b"],
                "pair_status": row["pair_status"],
                "application_id": f"APP-{index}",
                "representative_patent_title": f"sample {index}",
                "sample_stratum": "RECENT",
            }
            for index, row in enumerate(pair_rows, start=1)
        ]

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger_path = root / "pair-gate-ledger.parquet"
            sample_path = root / "semantic-review-sample.parquet"
            output = root / "result"
            pq.write_table(pa.Table.from_pylist(pair_rows), ledger_path)
            pq.write_table(pa.Table.from_pylist(sample_rows), sample_path)

            result = module.run_proximity_filter(
                pair_ledger_path=ledger_path,
                semantic_sample_path=sample_path,
                output_root=output,
                strict_origin_start=date(2020, 1, 1),
                strict_origin_end=date(2024, 12, 31),
            )

            self.assertEqual(result.run_status, "PROXIMITY_FILTER_COMPLETED")
            self.assertEqual(result.source_pair_count, 7)
            self.assertEqual(result.same_class_excluded_count, 3)
            self.assertEqual(result.same_section_review_count, 2)
            self.assertEqual(result.cross_section_retained_count, 1)
            self.assertEqual(result.invalid_hold_count, 1)
            self.assertEqual(result.retained_pair_count, 3)
            self.assertEqual(result.source_early_reference_count, 4)
            self.assertEqual(result.retained_early_reference_count, 2)
            self.assertEqual(result.source_strict_origin_pair_count, 3)
            self.assertEqual(result.retained_strict_origin_pair_count, 1)
            self.assertEqual(result.source_pair_membership_sum, 380)
            self.assertEqual(result.retained_pair_membership_sum, 140)
            self.assertEqual(result.source_early_membership_sum, 290)
            self.assertEqual(result.retained_early_membership_sum, 110)
            self.assertEqual(result.source_sample_count, 7)
            self.assertEqual(result.retained_sample_count, 3)
            self.assertEqual(result.excluded_sample_count, 4)
            if not hasattr(result, "partition_metrics"):
                self.fail("complete proximity partition metrics are missing")
            if not hasattr(result, "sample_partition_metrics"):
                self.fail("semantic sample partition metrics are missing")
            self.assertEqual(
                result.partition_metrics["all_pairs"],
                {
                    "pair_count": 7,
                    "application_membership_sum": 380,
                    "follow_on_membership_sum": 373,
                    "recent_membership_sum": 190,
                },
            )
            self.assertEqual(
                result.partition_metrics["same_class_excluded"],
                {
                    "pair_count": 3,
                    "application_membership_sum": 220,
                    "follow_on_membership_sum": 217,
                    "recent_membership_sum": 110,
                },
            )
            self.assertEqual(
                result.partition_metrics["invalid_held"]["pair_count"], 1
            )
            self.assertEqual(
                result.partition_metrics["retained"],
                {
                    "pair_count": 3,
                    "application_membership_sum": 140,
                    "follow_on_membership_sum": 137,
                    "recent_membership_sum": 70,
                },
            )
            self.assertEqual(
                result.partition_metrics["early_all"]["pair_count"], 4
            )
            self.assertEqual(
                result.partition_metrics["early_retained"]["application_membership_sum"],
                110,
            )
            self.assertEqual(
                result.partition_metrics["strict_origin_all"]["pair_count"], 3
            )
            self.assertEqual(
                result.partition_metrics["strict_origin_retained"]["pair_count"],
                1,
            )
            self.assertEqual(
                result.sample_partition_metrics,
                {
                    "source": 7,
                    "excluded_same_class": 3,
                    "invalid_held": 1,
                    "retained": 3,
                    "retained_same_section_review": 2,
                    "retained_cross_section": 1,
                },
            )
            self.assertEqual(
                {path.name for path in output.iterdir() if path.is_file()},
                set(module.OUTPUT_FILES),
            )

            ledger = pq.read_table(
                output / "pair-proximity-ledger.parquet"
            ).to_pylist()
            self.assertEqual(len(ledger), 7)
            by_pair = {(row["code_a"], row["code_b"]): row for row in ledger}
            self.assertEqual(
                by_pair[("G06F", "G06Q")]["filter_disposition"],
                "EXCLUDED_SAME_IPC_CLASS",
            )
            self.assertEqual(
                by_pair[("G06Q", "G16H")]["filter_disposition"],
                "RETAINED_SEMANTIC_REVIEW_REQUIRED",
            )
            self.assertEqual(
                by_pair[("G06Q", "H02J")]["filter_disposition"],
                "RETAINED_CROSS_SECTION",
            )
            self.assertTrue(
                all(
                    row["citation_qualification_status"]
                    == "NOT_EVALUATED_BY_PROXIMITY_FILTER"
                    for row in ledger
                )
            )

            retained_table = pq.read_table(output / "retained-pairs.parquet")
            retained = retained_table.to_pylist()
            retained_keys = {(row["code_a"], row["code_b"]) for row in retained}
            self.assertNotIn(("G06F", "G06Q"), retained_keys)
            self.assertEqual(
                retained_keys,
                {("G06Q", "G16H"), ("G06Q", "H02J"), ("H01B", "H10F")},
            )

            retained_sample = pq.read_table(
                output / "retained-semantic-review-sample.parquet"
            ).to_pylist()
            excluded_sample = pq.read_table(
                output / "excluded-semantic-review-sample.parquet"
            ).to_pylist()
            self.assertEqual(len(retained_sample), 3)
            self.assertEqual(len(excluded_sample), 4)

            output_ledger_path = output / "pair-proximity-ledger.parquet"
            output_ledger = pq.read_table(output_ledger_path)
            application_counts = output_ledger.column(
                "application_count"
            ).to_pylist()
            application_counts[0] += 1
            tampered_ledger = output_ledger.set_column(
                output_ledger.schema.get_field_index("application_count"),
                "application_count",
                pa.array(application_counts, type=pa.int64()),
            )
            pq.write_table(tampered_ledger, output_ledger_path)
            with self.assertRaisesRegex(ValueError, "preserve the parent ledger"):
                module.recompute_summary_from_outputs(
                    output,
                    strict_origin_start=date(2020, 1, 1),
                    strict_origin_end=date(2024, 12, 31),
                    parent_pair_ledger_path=ledger_path,
                    parent_semantic_sample_path=sample_path,
                )
            pq.write_table(output_ledger, output_ledger_path)

            pq.write_table(
                retained_table.slice(0, 0),
                output / "retained-pairs.parquet",
            )
            if not hasattr(module, "recompute_summary_from_outputs"):
                self.fail("output partition recomputation helper is missing")
            with self.assertRaisesRegex(ValueError, "partition"):
                module.recompute_summary_from_outputs(
                    output,
                    strict_origin_start=date(2020, 1, 1),
                    strict_origin_end=date(2024, 12, 31),
                    parent_pair_ledger_path=ledger_path,
                    parent_semantic_sample_path=sample_path,
                )

    def test_rejects_duplicate_pair_keys_and_existing_outputs(self):
        module = _load_modules()
        row = _pair(
            "G06Q",
            "H02J",
            origin=date(2005, 9, 13),
            applications=50,
            status="EARLY_LARGE_TRAJECTORY_REFERENCE",
        )
        sample = {
            "code_a": "G06Q",
            "code_b": "H02J",
            "pair_status": "EARLY_LARGE_TRAJECTORY_REFERENCE",
            "application_id": "APP-1",
            "representative_patent_title": "sample",
            "sample_stratum": "RECENT",
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger_path = root / "ledger.parquet"
            sample_path = root / "sample.parquet"
            pq.write_table(pa.Table.from_pylist([row, row]), ledger_path)
            pq.write_table(pa.Table.from_pylist([sample]), sample_path)
            with self.assertRaisesRegex(ValueError, "duplicate pair key"):
                module.run_proximity_filter(
                    pair_ledger_path=ledger_path,
                    semantic_sample_path=sample_path,
                    output_root=root / "result",
                )

            output = root / "occupied"
            output.mkdir()
            (output / "pair-proximity-ledger.parquet").write_bytes(b"occupied")
            pq.write_table(pa.Table.from_pylist([row]), ledger_path)
            with self.assertRaisesRegex(FileExistsError, "overwrite"):
                module.run_proximity_filter(
                    pair_ledger_path=ledger_path,
                    semantic_sample_path=sample_path,
                    output_root=output,
                )

    def test_null_pair_key_is_a_parent_contract_failure(self):
        module = _load_modules()
        row = _pair(
            "G06Q",
            "H02J",
            origin=date(2005, 9, 13),
            applications=50,
            status="EARLY_LARGE_TRAJECTORY_REFERENCE",
        )
        row["code_b"] = None
        sample = {
            "code_a": "G06Q",
            "code_b": "H02J",
            "pair_status": "EARLY_LARGE_TRAJECTORY_REFERENCE",
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger_path = root / "ledger.parquet"
            sample_path = root / "sample.parquet"
            pq.write_table(pa.Table.from_pylist([row]), ledger_path)
            pq.write_table(pa.Table.from_pylist([sample]), sample_path)

            with self.assertRaisesRegex(ValueError, "null or non-string pair key"):
                module.run_proximity_filter(
                    pair_ledger_path=ledger_path,
                    semantic_sample_path=sample_path,
                    output_root=root / "result",
                )


if __name__ == "__main__":
    unittest.main()
