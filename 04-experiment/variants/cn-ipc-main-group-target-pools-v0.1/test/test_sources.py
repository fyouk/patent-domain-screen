from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
import zipfile


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class WipoSourceTests(unittest.TestCase):
    def test_validates_exact_member_digest_and_records_zip_identity(self):
        try:
            from cn_main_group.sources import (
                WipoSourceSpec,
                validate_wipo_bundle,
            )
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"WIPO source validation feature is missing: {error}")

        payload = b"wipo evidence"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "scheme.zip"
            with zipfile.ZipFile(archive, "w") as handle:
                handle.writestr("scheme.xml", payload)
            spec = WipoSourceSpec(
                source_id="scheme_en",
                filename="scheme.zip",
                member="scheme.xml",
                expected_member_md5=hashlib.md5(
                    payload, usedforsecurity=False
                ).hexdigest(),
                source_url="https://www.wipo.int/example/scheme.zip",
            )

            issues, receipt = validate_wipo_bundle(
                source_root=root, specs=(spec,)
            )

            self.assertEqual(issues, [])
            self.assertEqual(receipt["status"], "PASS")
            source = receipt["sources"][0]
            self.assertEqual(source["actual_member_md5"], spec.expected_member_md5)
            self.assertEqual(len(source["zip_sha256"]), 64)
            self.assertEqual(source["bytes"], archive.stat().st_size)


if __name__ == "__main__":
    unittest.main()
