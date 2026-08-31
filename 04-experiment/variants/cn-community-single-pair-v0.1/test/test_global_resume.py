from __future__ import annotations

from dataclasses import asdict
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class GlobalResumeIntegrityTests(unittest.TestCase):
    def test_global_resume_anchors_paths_metadata_and_audit_metrics(self):
        try:
            from main import (
                GLOBAL_OUTPUT_NAMES,
                _global_artifact_descriptor,
                _global_receipt_payload,
                _validate_global_resume,
                canonical_digest,
            )
            from cn_single_pair.global_tables import GlobalBuildResult
        except (ImportError, AttributeError) as error:
            self.fail(f"global resume integrity feature is missing: {error}")

        result = GlobalBuildResult(
            source_observation_count=1,
            potential_grant_observation_count=1,
            canonical_grant_count=1,
            held_identity_group_count=0,
            patent_ipc_count=1,
            held_ipc_token_count=0,
            primary_ipc_count=1,
            held_primary_ipc_count=0,
            invalid_citation_observation_count=0,
        )
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            final_root = runtime / "global-bound"
            final_root.mkdir()
            pq.write_table(
                pa.Table.from_pylist([
                    {"patent_id": "CN1B", "source_row_count": 1}
                ]),
                final_root / "canonical-grants.parquet",
            )
            pq.write_table(
                pa.table(
                    {
                        "patent_id": pa.array([], type=pa.string()),
                        "source_row_count": pa.array([], type=pa.int64()),
                    }
                ),
                final_root / "identity-conflicts.parquet",
            )
            pq.write_table(
                pa.Table.from_pylist([{"patent_id": "CN1B"}]),
                final_root / "patent-clock.parquet",
            )
            pq.write_table(
                pa.Table.from_pylist([
                    {"patent_id": "CN1B", "ipc_main_group": "G06N20"}
                ]),
                final_root / "patent-ipc.parquet",
            )
            pq.write_table(
                pa.Table.from_pylist([
                    {
                        "patent_id": "CN1B",
                        "primary_ipc_main_group": "G06N20",
                    }
                ]),
                final_root / "patent-primary-ipc.parquet",
            )
            pq.write_table(
                pa.table({"patent_id": pa.array([], type=pa.string())}),
                final_root / "primary-ipc-conflicts.parquet",
            )
            pq.write_table(
                pa.Table.from_pylist([asdict(result)]),
                final_root / "global-audit-metrics.parquet",
            )
            input_binding = {"global_name": "global-bound", "fixture": "bound"}
            input_digest = canonical_digest(input_binding)
            artifacts = [
                _global_artifact_descriptor(final_root / name)
                for name in sorted(GLOBAL_OUTPUT_NAMES)
            ]
            payload = {
                "schema_version": "cn-community-single-pair-v0.1/global-summary-4",
                **asdict(result),
                "global_name": "global-bound",
                "input_digest": input_digest,
                "input_binding": input_binding,
                "artifacts": artifacts,
            }
            summary_path = final_root / "global-build-summary.json"
            summary_path.write_text(
                json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8"
            )
            receipt_path = runtime / "global-bound.receipt.json"
            receipt = _global_receipt_payload(
                summary_path=summary_path,
                input_digest=input_digest,
                artifact_descriptors=artifacts,
                global_name="global-bound",
            )
            receipt_path.write_text(
                json.dumps(receipt, sort_keys=True) + "\n", encoding="utf-8"
            )

            resumed = _validate_global_resume(
                final_root=final_root,
                receipt_path=receipt_path,
                expected_names=set(GLOBAL_OUTPUT_NAMES),
                input_binding=input_binding,
                input_digest=input_digest,
                global_name="global-bound",
            )
            self.assertEqual(resumed, result)

            tampered = {**payload, "canonical_grant_count": 99}
            summary_path.write_text(
                json.dumps(tampered, sort_keys=True) + "\n", encoding="utf-8"
            )
            receipt_path.write_text(
                json.dumps(
                    _global_receipt_payload(
                        summary_path=summary_path,
                        input_digest=input_digest,
                        artifact_descriptors=tampered["artifacts"],
                        global_name="global-bound",
                    ),
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "summary count drift"):
                _validate_global_resume(
                    final_root=final_root,
                    receipt_path=receipt_path,
                    expected_names=set(GLOBAL_OUTPUT_NAMES),
                    input_binding=input_binding,
                    input_digest=input_digest,
                    global_name="global-bound",
                )

            payload["artifacts"][0]["path"] = str(
                runtime / Path(payload["artifacts"][0]["path"]).name
            )
            payload["canonical_grant_count"] = 1
            summary_path.write_text(
                json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8"
            )
            receipt_path.write_text(
                json.dumps(
                    _global_receipt_payload(
                        summary_path=summary_path,
                        input_digest=input_digest,
                        artifact_descriptors=payload["artifacts"],
                        global_name="global-bound",
                    ),
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "artifact path drift"):
                _validate_global_resume(
                    final_root=final_root,
                    receipt_path=receipt_path,
                    expected_names=set(GLOBAL_OUTPUT_NAMES),
                    input_binding=input_binding,
                    input_digest=input_digest,
                    global_name="global-bound",
                )


if __name__ == "__main__":
    unittest.main()
