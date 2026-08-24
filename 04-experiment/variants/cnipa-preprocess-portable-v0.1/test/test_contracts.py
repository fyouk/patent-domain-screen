from __future__ import annotations

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))

from cnipa_preprocess_portable.archive import ArchiveError, inspect_archive  # noqa: E402
from cnipa_preprocess_portable.multipart import (  # noqa: E402
    MultipartError,
    resolve_companion_layout,
)
from cnipa_preprocess_portable.source import SourceGateError, freeze_identity  # noqa: E402


class PortablePreprocessContractTests(unittest.TestCase):
    def test_freezes_regular_source_identity_and_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "20231003.zip"
            source.write_bytes(b"stable source")

            identity = freeze_identity(source)

            self.assertEqual(identity.size, len(b"stable source"))
            self.assertEqual(
                identity.sha256,
                "38819c94c5bdf6371cecf0506d3b137cca9c6f6d5d70ff636d63f60429f160c7",
            )
            self.assertGreater(identity.inode, 0)
            link = root / "link.zip"
            link.symlink_to(source)
            with self.assertRaises(SourceGateError):
                freeze_identity(link)

    def test_inspects_nested_zip_and_rejects_path_escape(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            nested_buffer = io.BytesIO()
            with zipfile.ZipFile(nested_buffer, "w", zipfile.ZIP_STORED) as nested:
                nested.writestr("record.xml", b"<record id='1'/>")
            outer = root / "20231003.zip"
            with zipfile.ZipFile(outer, "w", zipfile.ZIP_STORED) as archive:
                archive.writestr("index.xml", b"<index/>")
                archive.writestr("nested/part.zip", nested_buffer.getvalue())

            manifest = inspect_archive(outer)

            self.assertEqual(manifest.xml_members, ("index.xml",))
            self.assertEqual(manifest.nested_zip_members, ("nested/part.zip",))
            self.assertEqual(manifest.nested_xml_counts, {"nested/part.zip": 1})

            unsafe = root / "unsafe.zip"
            with zipfile.ZipFile(unsafe, "w", zipfile.ZIP_STORED) as archive:
                archive.writestr("../escape.xml", b"bad")
            with self.assertRaisesRegex(ArchiveError, "unsafe archive member"):
                inspect_archive(unsafe)

    def test_resolves_exact_companion_layout_and_rejects_volume_gaps(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            final = root / "20231003.zip"
            final.write_bytes(b"final")
            z01 = root / "20231003.z01"
            z01.write_bytes(b"companion")

            layout = resolve_companion_layout(final)

            self.assertEqual(layout.status, "MULTIPART")
            self.assertEqual(layout.companions, (z01.resolve(),))

            (root / "20231003.z03").write_bytes(b"gap")
            with self.assertRaisesRegex(MultipartError, "volume gap"):
                resolve_companion_layout(final)


if __name__ == "__main__":
    unittest.main()
