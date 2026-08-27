from __future__ import annotations

import sys
import unittest
from pathlib import Path


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class CanonicalGrantTests(unittest.TestCase):
    def test_folds_stage_and_type_conflicts_into_one_invention_grant(self):
        try:
            from cn_single_pair.canonical import canonicalize_grants
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"canonical grant feature is missing: {error}")

        rows = [
            {
                "source_record_id": "2020:1",
                "patent_type": "发明授权",
                "application_id": "CN201910000001.0",
                "filing_date": "2020-01-02",
                "publication_id": "CN111111111B",
                "grant_publication_id": "CN111111111B",
                "grant_publication_date": "2021-03-04",
                "ipc_symbols": "B22F9/00; C22C1/00",
                "forward_citation_count": None,
            },
            {
                "source_record_id": "2020:2",
                "patent_type": "发明申请",
                "application_id": "CN201910000001.0",
                "filing_date": "2020-01-02",
                "publication_id": "CN111111111B",
                "grant_publication_id": "CN111111111B",
                "grant_publication_date": "2021-03-04",
                "ipc_symbols": "B22F9/00; C22C1/00",
                "forward_citation_count": "2",
            },
            {
                "source_record_id": "2019:9",
                "patent_type": "发明申请",
                "application_id": "CN201910000001.0",
                "filing_date": "2020-01-02",
                "publication_id": "CN110000001A",
                "grant_publication_id": "CN111111111B",
                "grant_publication_date": "2021-03-04",
                "ipc_symbols": "B22F9/00",
                "forward_citation_count": "1",
            },
            {
                "source_record_id": "2020:3",
                "patent_type": "实用新型",
                "application_id": "CN202020000003.0",
                "filing_date": "2020-01-03",
                "publication_id": "CN222222222U",
                "grant_publication_id": "CN222222222U",
                "grant_publication_date": "2021-03-05",
                "ipc_symbols": "B22F9/00; C22C1/00",
                "forward_citation_count": "9",
            },
        ]

        result = canonicalize_grants(rows)

        self.assertEqual(len(result.grants), 1)
        grant = result.grants[0]
        self.assertEqual(grant.grant_publication_id, "CN111111111B")
        self.assertEqual(grant.application_id, "CN201910000001.0")
        self.assertEqual(grant.filing_date.isoformat(), "2020-01-02")
        self.assertEqual(grant.grant_publication_date.isoformat(), "2021-03-04")
        self.assertEqual(grant.forward_citation_count, 2)
        self.assertEqual(grant.source_row_count, 3)
        self.assertEqual(result.excluded_non_invention_rows, 1)

    def test_conflicting_filing_dates_hold_the_grant(self):
        from cn_single_pair.canonical import canonicalize_grants

        common = {
            "patent_type": "发明授权",
            "application_id": "CN201910000001.0",
            "publication_id": "CN111111111B",
            "grant_publication_id": "CN111111111B",
            "grant_publication_date": "2021-03-04",
            "ipc_symbols": "B22F9/00;C22C1/00",
            "forward_citation_count": None,
        }
        rows = [
            {**common, "source_record_id": "A", "filing_date": "2019-01-01"},
            {**common, "source_record_id": "B", "filing_date": "2020-01-01"},
        ]

        result = canonicalize_grants(rows)

        self.assertEqual(result.grants, ())
        self.assertEqual(result.held_conflict_grants, 1)


if __name__ == "__main__":
    unittest.main()
