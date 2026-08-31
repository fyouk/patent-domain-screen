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

from cn_main_group.gates import MainGroupThresholds  # noqa: E402
from cn_main_group.screen import OUTPUT_FILES, run_main_group_screen  # noqa: E402
from cn_main_group.vintage import CodeVintageEvidence  # noqa: E402


def _load_main():
    path = CODE_ROOT / "main.py"
    spec = importlib.util.spec_from_file_location("cn_main_group_resume_cli", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load main-group CLI")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ResumeIntegrityTests(unittest.TestCase):
    def test_resume_anchors_summary_paths_metadata_and_recomputed_counts(self):
        module = _load_main()
        for name in (
            "_artifact_descriptor",
            "_result_receipt_payload",
            "_validate_resume",
        ):
            if not hasattr(module, name):
                self.fail(f"resume integrity helper is missing: {name}")

        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            final_root = runtime / "results"
            grants_path = runtime / "grants.parquet"
            primary_path = runtime / "primary.parquet"
            pq.write_table(
                pa.Table.from_pylist([
                    {
                        "patent_id": "CN500000001B",
                        "application_id": "CN202010000501.0",
                        "filing_date": date(2021, 1, 1),
                        "patent_date": date(2022, 1, 1),
                        "patent_title": "fixture",
                        "wipo_kind": "B",
                    }
                ]),
                grants_path,
            )
            pq.write_table(
                pa.Table.from_pylist([
                    {
                        "patent_id": "CN500000001B",
                        "primary_ipc_main_group": "G06N20",
                    }
                ]),
                primary_path,
            )
            thresholds = MainGroupThresholds(
                tier_a_total=1,
                tier_a_recent=1,
                tier_b_total=1,
                tier_b_recent=1,
                watchlist_total=1,
                watchlist_recent=1,
            )
            result = run_main_group_screen(
                canonical_grants_path=grants_path,
                patent_primary_ipc_path=primary_path,
                output_root=final_root,
                code_vintage_evidence=(CodeVintageEvidence(
                    ipc_main_group="G06N20",
                    wipo_symbol="G06N0020000000",
                    scheme_entry_type="K",
                    scheme_title="Machine learning",
                    symbol_first_appearance_date=date(2019, 1, 1),
                    first_classifying_date=date(2019, 1, 1),
                    current_contiguous_classifying_start=date(2019, 1, 1),
                    entry_type_at_snapshot="K",
                    warning_applies=True,
                    concordance_status="HISTORICAL_RCL_NOT_AUDITED",
                ),),
                thresholds=thresholds,
            )
            (final_root / "wipo-source-receipt.json").write_text(
                "{}\n", encoding="utf-8"
            )
            expected_names = set(OUTPUT_FILES) | {"wipo-source-receipt.json"}
            input_binding = {"fixture": "bound"}
            input_digest = module._digest(input_binding)
            threshold_payload = {
                key: value.isoformat() if isinstance(value, date) else value
                for key, value in asdict(thresholds).items()
            }
            payload = {
                "schema_version": "cn-ipc-main-group-target-pools-v0.1/run-summary-2",
                **asdict(result),
                "thresholds": threshold_payload,
                "wipo_snapshot_date": "2025-01-01",
                "result_name": "results",
                "global_name": "global",
                "input_digest": input_digest,
                "input_binding": input_binding,
                "artifacts": [
                    module._artifact_descriptor(final_root / name)
                    for name in sorted(expected_names)
                ],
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
                artifact_descriptors=payload["artifacts"],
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
                    result_name="results",
                    global_name="global",
                )

            receipt_path.write_text(
                json.dumps(
                    module._result_receipt_payload(
                        summary_path=summary_path,
                        input_digest=input_digest,
                        artifact_descriptors=tampered["artifacts"],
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
                    result_name="results",
                    global_name="global",
                )

            payload["artifacts"][0]["path"] = str(
                runtime / Path(payload["artifacts"][0]["path"]).name
            )
            summary_path.write_text(
                json.dumps(payload, sort_keys=True, default=str) + "\n",
                encoding="utf-8",
            )
            receipt_path.write_text(
                json.dumps(
                    module._result_receipt_payload(
                        summary_path=summary_path,
                        input_digest=input_digest,
                        artifact_descriptors=payload["artifacts"],
                        result_name="results",
                    ),
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "artifact path drift"):
                module._validate_resume(
                    final_root=final_root,
                    receipt_path=receipt_path,
                    expected_names=expected_names,
                    input_binding=input_binding,
                    input_digest=input_digest,
                    threshold_payload=threshold_payload,
                    result_name="results",
                    global_name="global",
                )


if __name__ == "__main__":
    unittest.main()
