from __future__ import annotations

from dataclasses import asdict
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
NEW_CODE_ROOT = VARIANT_ROOT / "code"
UPSTREAM_CODE_ROOT = PROJECT_ROOT / (
    "04-experiment/variants/cn-community-single-pair-v0.1/code"
)
sys.path.insert(0, str(NEW_CODE_ROOT))
sys.path.insert(0, str(UPSTREAM_CODE_ROOT))


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GlobalContractTests(unittest.TestCase):
    def test_d1_requires_current_code_bound_global_contract(self):
        d1 = _load(NEW_CODE_ROOT / "main.py", "d1_global_contract_cli")
        upstream = _load(
            UPSTREAM_CODE_ROOT / "main.py", "upstream_global_contract_cli"
        )
        if not hasattr(d1, "_validate_global_contract"):
            self.fail("D1 global contract validation is missing")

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
            "ipc_symbols": "G06N20/00",
            "primary_ipc_symbol": "G06N20/00",
            "title": "fixture",
            "forward_citation_count": None,
        }
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            source = runtime / "observations.parquet"
            global_root = runtime / "global-bound"
            pq.write_table(pa.Table.from_pylist([observation]), source)
            result = build_global_tables(
                observation_paths=(source,), output_root=global_root
            )
            input_binding = {
                "code": d1._upstream_code_binding(),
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

            contract = d1._validate_global_contract(
                runtime=runtime,
                global_root=global_root,
                global_name="global-bound",
            )
            self.assertEqual(contract["input_digest"], input_digest)

            payload["schema_version"] = "old-global-summary"
            summary_path.write_text(
                json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8"
            )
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
            with self.assertRaisesRegex(ValueError, "global summary schema"):
                d1._validate_global_contract(
                    runtime=runtime,
                    global_root=global_root,
                    global_name="global-bound",
                )


if __name__ == "__main__":
    unittest.main()
