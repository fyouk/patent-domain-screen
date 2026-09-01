from __future__ import annotations

from dataclasses import asdict
import importlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


VARIANT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = VARIANT_ROOT.parents[2]
CODE_ROOT = VARIANT_ROOT / "code"
UPSTREAM_CODE_ROOT = PROJECT_ROOT / (
    "04-experiment/variants/cn-community-single-pair-v0.1/code"
)
sys.path.insert(0, str(CODE_ROOT))
sys.path.insert(0, str(UPSTREAM_CODE_ROOT))


def _load_upstream_main():
    path = UPSTREAM_CODE_ROOT / "main.py"
    spec = importlib.util.spec_from_file_location("ipc4_test_upstream_main", path)
    if spec is None or spec.loader is None:
        raise AssertionError("upstream global builder CLI is not loadable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_bindings():
    path = CODE_ROOT / "cn_ipc4/bindings.py"
    if not path.is_file():
        raise AssertionError("relocatable global contract validator is missing")
    return importlib.import_module("cn_ipc4.bindings")


class RelocatableGlobalContractTests(unittest.TestCase):
    def _write_contract(self, runtime: Path):
        bindings = _load_bindings()
        upstream = _load_upstream_main()
        from cn_single_pair.global_tables import build_global_tables

        observation = {
            "source_record_id": "2022:1",
            "source_partition": "2022",
            "patent_type": "发明授权",
            "application_id": "CN202110000001.0",
            "filing_date": "2021-01-01",
            "publication_id": "CN114000001B",
            "publication_date": "2022-01-01",
            "grant_publication_id": "CN114000001B",
            "grant_publication_date": "2022-01-01",
            "ipc_symbols": "G06N20/00;G06V10/00",
            "primary_ipc_symbol": "G06N20/00",
            "title": "fixture",
            "forward_citation_count": None,
        }
        source = runtime / "observations.parquet"
        global_root = runtime / "global-bound"
        pq.write_table(pa.Table.from_pylist([observation]), source)
        result = build_global_tables(
            observation_paths=(source,), output_root=global_root
        )
        logical_code = bindings.current_upstream_code_binding(PROJECT_ROOT)
        recorded_code = [
            {
                **descriptor,
                "path": str(Path("/retired/checkout") / descriptor["path"]),
            }
            for descriptor in logical_code
        ]
        input_binding = {
            "code": recorded_code,
            "global_name": "global-bound",
            "fixture": "bound",
        }
        input_digest = upstream.canonical_digest(input_binding)
        artifacts = [
            upstream._global_artifact_descriptor(global_root / name)
            for name in sorted(upstream.GLOBAL_OUTPUT_NAMES)
        ]
        payload = {
            "schema_version": "cn-community-single-pair-v0.1/global-summary-4",
            **asdict(result),
            "global_name": "global-bound",
            "input_digest": input_digest,
            "input_binding": input_binding,
            "artifacts": artifacts,
        }
        summary_path = global_root / "global-build-summary.json"
        summary_path.write_text(
            json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8"
        )
        receipt_path = runtime / "global-bound.receipt.json"
        receipt_path.write_text(
            json.dumps(
                upstream._global_receipt_payload(
                    summary_path=summary_path,
                    input_digest=input_digest,
                    artifact_descriptors=artifacts,
                    global_name="global-bound",
                ),
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        return bindings, upstream, global_root, payload, summary_path, receipt_path

    def test_relocated_identical_upstream_code_is_accepted(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            bindings, _, global_root, payload, _, _ = self._write_contract(runtime)

            validated = bindings.validate_global_contract(
                runtime=runtime,
                global_root=global_root,
                global_name="global-bound",
                project_root=PROJECT_ROOT,
            )

            self.assertEqual(validated["input_digest"], payload["input_digest"])
            self.assertEqual(validated["canonical_grant_count"], 1)

    def test_relocated_code_hash_drift_is_rejected_even_with_a_fresh_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            (
                bindings,
                upstream,
                global_root,
                payload,
                summary_path,
                receipt_path,
            ) = self._write_contract(runtime)
            payload["input_binding"]["code"][0]["sha256"] = "0" * 64
            payload["input_digest"] = upstream.canonical_digest(
                payload["input_binding"]
            )
            summary_path.write_text(
                json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8"
            )
            receipt_path.write_text(
                json.dumps(
                    upstream._global_receipt_payload(
                        summary_path=summary_path,
                        input_digest=payload["input_digest"],
                        artifact_descriptors=payload["artifacts"],
                        global_name="global-bound",
                    ),
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "upstream code binding drift"):
                bindings.validate_global_contract(
                    runtime=runtime,
                    global_root=global_root,
                    global_name="global-bound",
                    project_root=PROJECT_ROOT,
                )


if __name__ == "__main__":
    unittest.main()
