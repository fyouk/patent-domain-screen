from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
MAIN = CODE_ROOT / "main.py"


class PortablePreprocessCliTests(unittest.TestCase):
    def test_inspect_archive_emits_json_without_creating_output_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            nested_buffer = io.BytesIO()
            with zipfile.ZipFile(nested_buffer, "w", zipfile.ZIP_STORED) as nested:
                nested.writestr("record.xml", b"<record/>")
            source = root / "20231003.zip"
            with zipfile.ZipFile(source, "w", zipfile.ZIP_STORED) as outer:
                outer.writestr("index.xml", b"<index/>")
                outer.writestr("shard.zip", nested_buffer.getvalue())

            completed = subprocess.run(
                [
                    sys.executable,
                    str(MAIN),
                    "inspect-archive",
                    "--source",
                    str(source),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={"PYTHONDONTWRITEBYTECODE": "1"},
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            payload = json.loads(completed.stdout)
            self.assertEqual(payload["xml_members"], ["index.xml"])
            self.assertEqual(payload["nested_xml_counts"], {"shard.zip": 1})
            self.assertEqual(
                sorted(path.name for path in root.iterdir()), ["20231003.zip"]
            )


if __name__ == "__main__":
    unittest.main()
