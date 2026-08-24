import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.citation_stream import stream_filter_candidate_citations


class CitationStreamTests(unittest.TestCase):
    def test_streams_only_edges_whose_cited_patent_is_a_candidate_member(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            membership_path = directory / "membership.parquet"
            citation_zip = directory / "citation.tsv.zip"
            output_path = directory / "hits.parquet"
            pq.write_table(
                pa.table(
                    {
                        "code_a": ["A", "A", "B", "A"],
                        "code_b": ["B", "B", "C", "B"],
                        "patent_id": ["F1", "F2", "F1", "F_IMMATURE"],
                        "patent_date": [
                            date(2020, 1, 1),
                            date(2021, 12, 31),
                            date(2020, 1, 1),
                            date(2022, 1, 1),
                        ],
                    }
                ),
                membership_path,
            )
            with zipfile.ZipFile(citation_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "citation.tsv",
                    '"patent_id"\t"citation_patent_id"\t"citation_sequence"\n'
                    '"C1"\t"F1"\t0\n'
                    '"C2"\t"X"\t0\n'
                    '"C3"\t"F2"\t0\n'
                    '"C3"\t"F2"\t1\n'
                    '"C4"\t"F_IMMATURE"\t0\n',
                )

            result = stream_filter_candidate_citations(
                citation_zip=citation_zip,
                zip_member="citation.tsv",
                candidate_membership_parquet=membership_path,
                output_parquet=output_path,
                snapshot_date=date(2024, 12, 31),
                window_years=3,
                block_size=64,
            )

            self.assertEqual(result.candidate_patent_count, 2)
            self.assertEqual(result.source_row_count, 5)
            self.assertEqual(result.hit_row_count, 3)
            self.assertEqual(
                pq.read_table(output_path).to_pylist(),
                [
                    {"patent_id": "C1", "citation_patent_id": "F1"},
                    {"patent_id": "C3", "citation_patent_id": "F2"},
                    {"patent_id": "C3", "citation_patent_id": "F2"},
                ],
            )
            self.assertFalse((directory / "citation.tsv").exists())


if __name__ == "__main__":
    unittest.main()
