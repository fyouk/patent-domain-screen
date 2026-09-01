from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


VARIANT_ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = VARIANT_ROOT / "code"


def _load_main():
    path = CODE_ROOT / "main.py"
    spec = importlib.util.spec_from_file_location("cn_ipc4_post_hoc_cli", path)
    if spec is None or spec.loader is None:
        raise AssertionError("IPC4 CLI is not loadable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class PostHocParentIntegrityTests(unittest.TestCase):
    def test_strict_parent_from_a_different_global_input_is_rejected(self):
        module = _load_main()
        if not hasattr(module, "_validate_strict_parent_compatibility"):
            self.fail("strict-parent global compatibility check is missing")

        with self.assertRaisesRegex(ValueError, "different global input"):
            module._validate_strict_parent_compatibility(
                {
                    "global_name": "other-global",
                    "global_input_digest": "old",
                    "canonical_grants": {"sha256": "old-grants"},
                    "patent_ipc": {"sha256": "old-ipc"},
                },
                global_name="current-global",
                global_input_digest="current",
                canonical_grants={"sha256": "current-grants"},
                patent_ipc={"sha256": "current-ipc"},
            )

    def test_forged_strict_summary_and_receipt_are_rejected(self):
        module = _load_main()
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            strict_root = runtime / "strict-parent"
            strict_root.mkdir()
            (strict_root / "run-summary.json").write_text(
                json.dumps({"configuration_identity": "STRICT_PRE_DATA"}) + "\n",
                encoding="utf-8",
            )
            (runtime / "strict-parent.receipt.json").write_text(
                "{}\n", encoding="utf-8"
            )
            args = module._parser().parse_args(
                [
                    "screen",
                    "--runtime-root",
                    str(runtime),
                    "--result-name",
                    "post-hoc-result",
                    "--strict-result-name",
                    "strict-parent",
                    "--tier-a-total",
                    "1200",
                    "--post-hoc-reason",
                    "engineering sensitivity",
                ]
            )

            with self.assertRaisesRegex(ValueError, "strict parent"):
                module._configuration_binding(
                    args=args,
                    runtime=runtime,
                    thresholds=module._thresholds_from_args(args),
                )


if __name__ == "__main__":
    unittest.main()
