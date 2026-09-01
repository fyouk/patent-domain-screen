from __future__ import annotations

from dataclasses import asdict
from datetime import date
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


VARIANT_ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = VARIANT_ROOT / "code"
sys.path.insert(0, str(CODE_ROOT))

from cn_ipc4.gates import IPC4Thresholds  # noqa: E402
from cn_ipc4.screen import OUTPUT_FILES, run_ipc4_screen  # noqa: E402


def _load_main():
    path = CODE_ROOT / "main.py"
    spec = importlib.util.spec_from_file_location("cn_ipc4_resume_cli", path)
    if spec is None or spec.loader is None:
        raise AssertionError("IPC4 CLI is not loadable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class IPC4ResumeIntegrityTests(unittest.TestCase):
    def test_resume_anchors_artifacts_and_recomputes_summary_counts(self):
        module = _load_main()
        for name in (
            "_artifact_descriptor",
            "_digest",
            "_result_receipt_payload",
            "_validate_resume",
        ):
            if not hasattr(module, name):
                self.fail(f"resume integrity helper is missing: {name}")

        grants = [
            {
                "patent_id": "CN600000001B",
                "application_id": "CN201510000001.0",
                "filing_date": date(2015, 1, 1),
                "patent_date": date(2017, 1, 1),
                "patent_title": "N precursor",
                "wipo_kind": "B",
            },
            {
                "patent_id": "CN600000002B",
                "application_id": "CN201510000002.0",
                "filing_date": date(2015, 1, 1),
                "patent_date": date(2017, 1, 2),
                "patent_title": "V precursor",
                "wipo_kind": "B",
            },
            {
                "patent_id": "CN600000010B",
                "application_id": "CN202010000010.0",
                "filing_date": date(2020, 1, 1),
                "patent_date": date(2022, 1, 1),
                "patent_title": "Origin",
                "wipo_kind": "B",
            },
            {
                "patent_id": "CN600000020B",
                "application_id": "CN202110000020.0",
                "filing_date": date(2021, 1, 1),
                "patent_date": date(2023, 1, 1),
                "patent_title": "Follow on",
                "wipo_kind": "B",
            },
        ]
        ipc_rows = [
            {
                "patent_id": patent_id,
                "ipc_main_group": ipc,
                "has_inventive": None,
                "has_additional": None,
            }
            for patent_id, ipc in (
                ("CN600000001B", "G06N3"),
                ("CN600000002B", "G06V10"),
                ("CN600000010B", "G06N3"),
                ("CN600000010B", "G06V10"),
                ("CN600000020B", "G06N3"),
                ("CN600000020B", "G06V10"),
            )
        ]
        thresholds = IPC4Thresholds(
            min_component_prior_applications=1,
            tier_a_total=2,
            tier_a_follow_on=1,
            tier_a_recent=2,
            tier_b_total=2,
            tier_b_follow_on=1,
            tier_b_recent=2,
            watchlist_total=1,
            watchlist_follow_on=1,
            watchlist_recent=1,
        )

        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            final_root = runtime / "results"
            grants_path = runtime / "grants.parquet"
            ipc_path = runtime / "ipc.parquet"
            pq.write_table(pa.Table.from_pylist(grants), grants_path)
            pq.write_table(pa.Table.from_pylist(ipc_rows), ipc_path)
            result = run_ipc4_screen(
                canonical_grants_path=grants_path,
                patent_ipc_path=ipc_path,
                output_root=final_root,
                thresholds=thresholds,
                semantic_sample_per_stratum=2,
            )
            expected_names = set(OUTPUT_FILES)
            input_binding = {"fixture": "bound"}
            input_digest = module._digest(input_binding)
            threshold_payload = module._threshold_payload(thresholds)
            artifacts = [
                module._artifact_descriptor(final_root / name)
                for name in sorted(expected_names)
            ]
            payload = {
                "schema_version": (
                    "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1/"
                    "run-summary-1"
                ),
                **asdict(result),
                "configuration_identity": "STRICT_PRE_DATA",
                "threshold_changes": {},
                "thresholds": threshold_payload,
                "semantic_sample_per_stratum": 2,
                "result_name": "results",
                "global_name": "global",
                "input_digest": input_digest,
                "input_binding": input_binding,
                "artifacts": artifacts,
            }
            summary_path = final_root / "run-summary.json"
            summary_path.write_text(
                json.dumps(payload, sort_keys=True, default=str) + "\n",
                encoding="utf-8",
            )
            receipt_path = runtime / "results.receipt.json"
            receipt = module._result_receipt_payload(
                summary_path=summary_path,
                input_digest=input_digest,
                artifact_descriptors=artifacts,
                result_name="results",
            )
            receipt_path.write_text(
                json.dumps(receipt, sort_keys=True) + "\n", encoding="utf-8"
            )

            resumed = module._validate_resume(
                final_root=final_root,
                receipt_path=receipt_path,
                expected_names=expected_names,
                input_binding=input_binding,
                input_digest=input_digest,
                threshold_payload=threshold_payload,
                semantic_sample_per_stratum=2,
                configuration_identity="STRICT_PRE_DATA",
                threshold_changes={},
                result_name="results",
                global_name="global",
            )
            self.assertEqual(resumed.candidate_a_count, 1)

            tampered = {**payload, "candidate_a_count": 99}
            summary_path.write_text(
                json.dumps(tampered, sort_keys=True, default=str) + "\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "summary anchor drift"):
                module._validate_resume(
                    final_root=final_root,
                    receipt_path=receipt_path,
                    expected_names=expected_names,
                    input_binding=input_binding,
                    input_digest=input_digest,
                    threshold_payload=threshold_payload,
                    semantic_sample_per_stratum=2,
                    configuration_identity="STRICT_PRE_DATA",
                    threshold_changes={},
                    result_name="results",
                    global_name="global",
                )

            receipt_path.write_text(
                json.dumps(
                    module._result_receipt_payload(
                        summary_path=summary_path,
                        input_digest=input_digest,
                        artifact_descriptors=artifacts,
                        result_name="results",
                    ),
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "summary count drift"):
                module._validate_resume(
                    final_root=final_root,
                    receipt_path=receipt_path,
                    expected_names=expected_names,
                    input_binding=input_binding,
                    input_digest=input_digest,
                    threshold_payload=threshold_payload,
                    semantic_sample_per_stratum=2,
                    configuration_identity="STRICT_PRE_DATA",
                    threshold_changes={},
                    result_name="results",
                    global_name="global",
                )


if __name__ == "__main__":
    unittest.main()
