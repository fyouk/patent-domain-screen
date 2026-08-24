"""Stream selected TSV columns from ZIP archives into Parquet."""

import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq


@dataclass(frozen=True)
class StreamResult:
    output_path: Path
    row_count: int
    batch_count: int


def stream_tsv_zip_to_parquet(
    *,
    zip_path: Path,
    zip_member: str,
    output_path: Path,
    columns: Sequence[str],
    column_types: Mapping[str, pa.DataType],
    block_size: int = 16 * 1024 * 1024,
    overwrite: bool = False,
) -> StreamResult:
    """Convert selected columns without materializing the enclosed TSV."""

    zip_path = Path(zip_path)
    output_path = Path(output_path)
    if output_path.exists() and not overwrite:
        raise FileExistsError(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    temporary_handle = tempfile.NamedTemporaryFile(
        prefix=f".{output_path.name}.",
        suffix=".tmp",
        dir=output_path.parent,
        delete=False,
    )
    temporary_path = Path(temporary_handle.name)
    temporary_handle.close()

    row_count = 0
    batch_count = 0
    writer: pq.ParquetWriter | None = None
    try:
        with zipfile.ZipFile(zip_path) as archive:
            with archive.open(zip_member) as source:
                reader = pacsv.open_csv(
                    source,
                    read_options=pacsv.ReadOptions(block_size=block_size),
                    parse_options=pacsv.ParseOptions(delimiter="\t"),
                    convert_options=pacsv.ConvertOptions(
                        include_columns=list(columns),
                        column_types=dict(column_types),
                        strings_can_be_null=True,
                        null_values=[""],
                    ),
                )
                for batch in reader:
                    if writer is None:
                        writer = pq.ParquetWriter(
                            temporary_path,
                            batch.schema,
                            compression="zstd",
                        )
                    writer.write_table(pa.Table.from_batches([batch]))
                    row_count += batch.num_rows
                    batch_count += 1

        if writer is None:
            raise ValueError(f"no data rows found in {zip_path}:{zip_member}")
        writer.close()
        writer = None
        os.replace(temporary_path, output_path)
    except BaseException:
        if writer is not None:
            writer.close()
        temporary_path.unlink(missing_ok=True)
        raise

    return StreamResult(output_path, row_count, batch_count)
