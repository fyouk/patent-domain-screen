import hashlib
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

from patent_domain.source_contract import (
    SourceContractError,
    SourceFileContract,
    validate_source_file,
)


class SourceContractTests(unittest.TestCase):
    def _make_zip(self, directory: Path, header: str = '"patent_id"\t"filing_date"'):
        path = directory / "mini.tsv.zip"
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("mini.tsv", f"{header}\n\"P1\"\t\"2018-01-02\"\n")
        return path

    def _contract(self, path: Path, **overrides):
        values = {
            "name": path.name,
            "bytes": path.stat().st_size,
            "md5": hashlib.md5(path.read_bytes()).hexdigest(),
            "zip_member": "mini.tsv",
            "required_columns": ("patent_id", "filing_date"),
        }
        values.update(overrides)
        return SourceFileContract(**values)

    def test_validates_hash_size_member_and_required_header_without_extracting(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            path = self._make_zip(directory)

            result = validate_source_file(path, self._contract(path))

            self.assertEqual(result.header, ("patent_id", "filing_date"))
            self.assertFalse((directory / "mini.tsv").exists())

    def test_wrong_md5_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = self._make_zip(Path(temporary))
            with self.assertRaisesRegex(SourceContractError, "MD5"):
                validate_source_file(path, self._contract(path, md5="0" * 32))

    def test_wrong_zip_member_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = self._make_zip(Path(temporary))
            with self.assertRaisesRegex(SourceContractError, "ZIP member"):
                validate_source_file(
                    path, self._contract(path, zip_member="missing.tsv")
                )

    def test_missing_required_column_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = self._make_zip(Path(temporary), header='"patent_id"\t"wrong"')
            with self.assertRaisesRegex(SourceContractError, "missing required columns"):
                validate_source_file(path, self._contract(path))


if __name__ == "__main__":
    unittest.main()
