from __future__ import annotations

import copy
from datetime import date
import importlib
import inspect
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


VARIANT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = VARIANT_ROOT.parents[2]
CODE_ROOT = VARIANT_ROOT / "code"
BINDINGS_MODULE = CODE_ROOT / "cn_ipc4_proximity/bindings.py"
sys.path.insert(0, str(CODE_ROOT))


def _load_bindings():
    if not BINDINGS_MODULE.is_file():
        raise AssertionError("parent B result binding validator is missing")
    return importlib.import_module("cn_ipc4_proximity.bindings")


def create_parent_fixture(bindings, runtime: Path) -> Path:
    result_name = "ipc4-cooccurrence-trajectory-strict-v0.2"
    root = runtime / result_name
    root.mkdir()
    pair_rows = [
        {
            "code_a": "G06F",
            "code_b": "G06Q",
            "origin_date": date(1997, 8, 15),
            "application_count": 100,
            "follow_on_application_count": 99,
            "recent_application_count": 70,
            "pair_status": "EARLY_LARGE_TRAJECTORY_REFERENCE",
            "scale_tier": "A",
        },
        {
            "code_a": "G06Q",
            "code_b": "G16H",
            "origin_date": date(2005, 2, 6),
            "application_count": 60,
            "follow_on_application_count": 59,
            "recent_application_count": 40,
            "pair_status": "EARLY_LARGE_TRAJECTORY_REFERENCE",
            "scale_tier": "B",
        },
        {
            "code_a": "G06Q",
            "code_b": "H02J",
            "origin_date": date(2005, 9, 13),
            "application_count": 50,
            "follow_on_application_count": 49,
            "recent_application_count": 35,
            "pair_status": "EARLY_LARGE_TRAJECTORY_REFERENCE",
            "scale_tier": "B",
        },
        {
            "code_a": "H01B",
            "code_b": "H10F",
            "origin_date": date(2020, 10, 22),
            "application_count": 30,
            "follow_on_application_count": 29,
            "recent_application_count": 25,
            "pair_status": "IPC4_TRAJECTORY_SCALE_INSUFFICIENT",
            "scale_tier": None,
        },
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
    pair_schema = pa.Table.from_pylist(pair_rows).schema
    for name in sorted(bindings.PARENT_ARTIFACT_NAMES):
        path = root / name
        if name == "pair-gate-ledger.parquet":
            table = pa.Table.from_pylist(pair_rows)
        elif name == "semantic-review-sample.parquet":
            table = pa.Table.from_pylist(sample_rows)
        elif name == "early-large-trajectory-reference.parquet":
            table = pa.Table.from_pylist(pair_rows[:3])
        elif name in {
            "selected-pairs-a.parquet",
            "selected-pairs-b.parquet",
            "selected-pairs-watchlist.parquet",
        }:
            table = pa.Table.from_pylist([], schema=pair_schema)
        else:
            table = pa.table(
                {"placeholder": pa.array([], type=pa.string())}
            )
        pq.write_table(table, path)
    input_binding = {
        "code": bindings.current_parent_code_binding(PROJECT_ROOT),
        "fixture": "bound",
    }
    input_digest = bindings.canonical_digest(input_binding)
    artifacts = [
        bindings.artifact_descriptor(root / name)
        for name in sorted(bindings.PARENT_ARTIFACT_NAMES)
    ]
    summary = {
        "schema_version": (
            "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/"
            "run-summary-1"
        ),
        "result_name": result_name,
        "configuration_identity": "STRICT_PRE_DATA",
        "run_status": "NO_IPC4_TARGET_POOL_PASSES",
        "input_binding": input_binding,
        "input_digest": input_digest,
        "thresholds": {
            "origin_start": "2020-01-01",
            "origin_end": "2024-12-31",
        },
        "pair_count": 4,
        "candidate_a_count": 0,
        "candidate_b_count": 0,
        "watchlist_count": 0,
        "early_reference_count": 3,
        "semantic_review_sample_count": 4,
        "artifacts": artifacts,
    }
    summary_path = root / "run-summary.json"
    summary_path.write_text(
        json.dumps(summary, sort_keys=True) + "\n", encoding="utf-8"
    )
    receipt = {
        "schema_version": (
            "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/"
            "result-receipt-1"
        ),
        "result_name": result_name,
        "input_digest": input_digest,
        "run_summary": bindings.file_descriptor(summary_path),
        "artifacts_digest": bindings.canonical_digest(artifacts),
    }
    internal = root / "result-receipt.json"
    internal.write_text(json.dumps(receipt, sort_keys=True) + "\n", encoding="utf-8")
    os.link(internal, runtime / f"{result_name}.receipt.json")
    return root


def expected_parent_identity(bindings, runtime: Path, root: Path) -> dict[str, object]:
    summary_path = root / "run-summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    internal = root / "result-receipt.json"
    sibling = runtime / f"{root.name}.receipt.json"
    artifacts = {Path(row["path"]).name: row for row in summary["artifacts"]}
    return {
        "source_result_name": root.name,
        "run_summary": {
            "expected_bytes": summary_path.stat().st_size,
            "expected_sha256": bindings.sha256_file(summary_path),
            "expected_schema_version": summary["schema_version"],
            "expected_result_name": summary["result_name"],
            "expected_configuration_identity": summary["configuration_identity"],
            "expected_run_status": summary["run_status"],
            "expected_input_digest": summary["input_digest"],
            "expected_artifacts_digest": bindings.canonical_digest(
                summary["artifacts"]
            ),
        },
        "internal_receipt": {
            "expected_bytes": internal.stat().st_size,
            "expected_sha256": bindings.sha256_file(internal),
        },
        "sibling_receipt": {
            "expected_bytes": sibling.stat().st_size,
            "expected_sha256": bindings.sha256_file(sibling),
            "must_be_same_device_and_inode_as_internal_receipt": True
        },
        "required_parent_artifact_count": len(bindings.PARENT_ARTIFACT_NAMES),
        "required_parent_artifact_names": sorted(bindings.PARENT_ARTIFACT_NAMES),
        "scientific_row_inputs": {
            "pair_gate_ledger": {
                "expected_rows": artifacts["pair-gate-ledger.parquet"]["rows"],
                "expected_sha256": artifacts["pair-gate-ledger.parquet"]["sha256"],
            },
            "semantic_review_sample": {
                "expected_rows": artifacts["semantic-review-sample.parquet"]["rows"],
                "expected_sha256": artifacts["semantic-review-sample.parquet"]["sha256"],
            },
        },
    }


class ParentResultBindingTests(unittest.TestCase):
    def test_accepts_complete_receipt_bound_parent_result(self):
        bindings = _load_bindings()
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            root = create_parent_fixture(bindings, runtime)
            expected = expected_parent_identity(bindings, runtime, root)

            payload = bindings.validate_parent_result(
                runtime=runtime,
                source_result_name=root.name,
                project_root=PROJECT_ROOT,
                expected_identity=expected,
            )

            self.assertEqual(payload["pair_count"], 4)
            self.assertEqual(payload["early_reference_count"], 3)

    def test_rejects_parent_artifact_drift(self):
        bindings = _load_bindings()
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            root = create_parent_fixture(bindings, runtime)
            expected = expected_parent_identity(bindings, runtime, root)
            ledger = root / "pair-gate-ledger.parquet"
            table = pq.read_table(ledger)
            pq.write_table(
                pa.concat_tables([table, table.slice(0, 1)]),
                ledger,
                compression="snappy",
            )

            with self.assertRaisesRegex(ValueError, "artifact metadata drift"):
                bindings.validate_parent_result(
                    runtime=runtime,
                    source_result_name=root.name,
                    project_root=PROJECT_ROOT,
                    expected_identity=expected,
                )

    def test_rejects_self_consistent_parent_that_differs_from_pinned_identity(self):
        bindings = _load_bindings()
        if "expected_identity" not in inspect.signature(
            bindings.validate_parent_result
        ).parameters:
            self.fail("pinned parent identity validation is missing")
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            root = create_parent_fixture(bindings, runtime)
            expected = expected_parent_identity(bindings, runtime, root)
            changed = copy.deepcopy(expected)
            changed["run_summary"]["expected_sha256"] = "0" * 64

            with self.assertRaisesRegex(ValueError, "pinned parent"):
                bindings.validate_parent_result(
                    runtime=runtime,
                    source_result_name=root.name,
                    project_root=PROJECT_ROOT,
                    expected_identity=changed,
                )

    def test_rejects_self_consistent_artifact_symlink_escape(self):
        bindings = _load_bindings()
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            root = create_parent_fixture(bindings, runtime)
            ledger = root / "pair-gate-ledger.parquet"
            outside = runtime / "outside" / ledger.name
            outside.parent.mkdir()
            ledger.rename(outside)
            ledger.symlink_to(outside)

            summary_path = root / "run-summary.json"
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            for index, descriptor in enumerate(summary["artifacts"]):
                if Path(descriptor["path"]).name == ledger.name:
                    summary["artifacts"][index] = bindings.artifact_descriptor(
                        ledger
                    )
            summary_path.write_text(
                json.dumps(summary, sort_keys=True) + "\n", encoding="utf-8"
            )
            internal = root / "result-receipt.json"
            receipt = json.loads(internal.read_text(encoding="utf-8"))
            receipt["run_summary"] = bindings.file_descriptor(summary_path)
            receipt["artifacts_digest"] = bindings.canonical_digest(
                summary["artifacts"]
            )
            internal.write_text(
                json.dumps(receipt, sort_keys=True) + "\n", encoding="utf-8"
            )
            expected = expected_parent_identity(bindings, runtime, root)

            with self.assertRaisesRegex(ValueError, "symlink|escapes"):
                bindings.validate_parent_result(
                    runtime=runtime,
                    source_result_name=root.name,
                    project_root=PROJECT_ROOT,
                    expected_identity=expected,
                )


if __name__ == "__main__":
    unittest.main()
