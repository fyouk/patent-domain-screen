import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import recency_test_bootstrap  # noqa: F401
from recency_domain.ipc_detail import IPC_DETAIL_COLUMNS
from recency_domain.source_contract import (
    validate_ipc_source_contract,
    validate_zip_source_contract,
)


class IpcSourceContractTests(unittest.TestCase):
    def test_validates_bytes_md5_member_and_exact_header(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "ipc.zip"
            body = "\t".join(IPC_DETAIL_COLUMNS) + "\n"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("ipc.tsv", body)
            contract = {
                "bytes": archive_path.stat().st_size,
                "filename": "ipc.zip",
                "md5": hashlib.md5(archive_path.read_bytes()).hexdigest(),
                "zip_member": "ipc.tsv",
                "required_exact_columns": list(IPC_DETAIL_COLUMNS),
            }
            contract_path = root / "contract.json"
            contract_path.write_text(json.dumps(contract), encoding="utf-8")

            self.assertEqual(
                validate_ipc_source_contract(
                    archive_path=archive_path, contract_path=contract_path
                ),
                [],
            )

            contract["md5"] = "0" * 32
            contract_path.write_text(json.dumps(contract), encoding="utf-8")
            self.assertEqual(
                validate_ipc_source_contract(
                    archive_path=archive_path, contract_path=contract_path
                ),
                ["IPC_SOURCE_MD5_MISMATCH"],
            )

    def test_generic_contract_uses_caller_specific_stable_issue_prefix(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "citations.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("citations.tsv", "citing\tcited\n")
            contract = {
                "bytes": archive_path.stat().st_size,
                "md5": "0" * 32,
                "zip_member": "citations.tsv",
                "required_exact_columns": ["citing", "cited"],
            }
            contract_path = root / "contract.json"
            contract_path.write_text(json.dumps(contract), encoding="utf-8")
            self.assertEqual(
                validate_zip_source_contract(
                    archive_path=archive_path,
                    contract_path=contract_path,
                    issue_prefix="CITATION_SOURCE",
                ),
                ["CITATION_SOURCE_MD5_MISMATCH"],
            )


if __name__ == "__main__":
    unittest.main()
