import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_DIR))

import pyarrow as pa
import pyarrow.parquet as pq

from patent_domain.zip_stream import stream_tsv_zip_to_parquet


class ZipStreamTests(unittest.TestCase):
    def test_selects_typed_columns_and_never_extracts_source_tsv(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / "mini.tsv.zip"
            output = directory / "mini.parquet"
            with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "mini.tsv",
                    '"patent_id"\t"filing_date"\t"unused"\n'
                    '"001"\t"2018-01-02"\t"x"\n'
                    '"002"\t""\t"y"\n',
                )

            result = stream_tsv_zip_to_parquet(
                zip_path=source,
                zip_member="mini.tsv",
                output_path=output,
                columns=("patent_id", "filing_date"),
                column_types={
                    "patent_id": pa.string(),
                    "filing_date": pa.string(),
                },
                block_size=64,
            )

            self.assertEqual(result.row_count, 2)
            self.assertEqual(
                pq.read_table(output).to_pydict(),
                {
                    "patent_id": ["001", "002"],
                    "filing_date": ["2018-01-02", None],
                },
            )
            self.assertFalse((directory / "mini.tsv").exists())

    def test_refuses_to_overwrite_existing_output_by_default(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / "mini.tsv.zip"
            output = directory / "mini.parquet"
            output.write_text("keep", encoding="utf-8")
            with zipfile.ZipFile(source, "w") as zf:
                zf.writestr("mini.tsv", '"patent_id"\n"1"\n')

            with self.assertRaises(FileExistsError):
                stream_tsv_zip_to_parquet(
                    zip_path=source,
                    zip_member="mini.tsv",
                    output_path=output,
                    columns=("patent_id",),
                    column_types={"patent_id": pa.string()},
                )

            self.assertEqual(output.read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
