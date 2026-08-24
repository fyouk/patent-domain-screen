import sys
import unittest
from pathlib import Path
from unittest import mock


CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import main
from patent_domain.source_contract import SourceContractError


class StageSourceValidationTests(unittest.TestCase):
    def test_prepare_validates_the_exact_source_before_writing(self):
        with mock.patch.object(
            main,
            "validate_registered_sources",
            side_effect=SourceContractError("bad source"),
        ) as validate, mock.patch.object(main, "prepare_source_table") as prepare:
            with self.assertRaisesRegex(SourceContractError, "bad source"):
                main.prepare("application", overwrite=True)

        validate.assert_called_once_with(
            main.RAW_DIR,
            ("g_application.tsv.zip",),
        )
        prepare.assert_not_called()

    def test_citation_filter_validates_the_citation_source_before_scanning(self):
        with mock.patch.object(
            main,
            "validate_registered_sources",
            side_effect=SourceContractError("bad citation source"),
        ) as validate, mock.patch.object(
            main, "stream_filter_candidate_citations"
        ) as stream:
            with self.assertRaisesRegex(SourceContractError, "bad citation source"):
                main.filter_citations(overwrite=True)

        validate.assert_called_once_with(
            main.RAW_DIR,
            ("g_us_patent_citation.tsv.zip",),
        )
        stream.assert_not_called()

    def test_manifest_revalidates_all_sources_before_publication(self):
        with mock.patch.object(
            main,
            "validate_sources",
            side_effect=SourceContractError("source drift"),
        ), mock.patch.object(main, "write_run_manifest") as write:
            with self.assertRaisesRegex(SourceContractError, "source drift"):
                main.manifest(overwrite=True)

        write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
