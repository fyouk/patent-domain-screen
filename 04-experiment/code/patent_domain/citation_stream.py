"""Single-pass filtering of the large PatentsView citation ZIP."""

import os
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from .dates import add_years


@dataclass(frozen=True)
class CitationFilterResult:
    candidate_patent_count: int
    source_row_count: int
    hit_row_count: int
    batch_count: int
    output_parquet: Path


def stream_filter_candidate_citations(
    *,
    citation_zip: Path,
    zip_member: str,
    candidate_membership_parquet: Path,
    output_parquet: Path,
    snapshot_date: date | None = None,
    window_years: int | None = None,
    block_size: int = 32 * 1024 * 1024,
    overwrite: bool = False,
) -> CitationFilterResult:
    """Keep citation rows directed at any member of the shortlisted pair sets."""

    output_parquet = Path(output_parquet)
    if output_parquet.exists() and not overwrite:
        raise FileExistsError(output_parquet)
    output_parquet.parent.mkdir(parents=True, exist_ok=True)

    if (snapshot_date is None) != (window_years is None):
        raise ValueError("snapshot_date and window_years must be provided together")
    membership_columns = ["patent_id"]
    if snapshot_date is not None:
        membership_columns.append("patent_date")
    membership = pq.read_table(
        candidate_membership_parquet, columns=membership_columns
    ).to_pylist()
    eligible_ids = {
        row["patent_id"]
        for row in membership
        if row["patent_id"] is not None
        and (
            snapshot_date is None
            or (
                row["patent_date"] is not None
                and add_years(row["patent_date"], int(window_years)) <= snapshot_date
            )
        )
    }
    candidate_ids = pa.array(sorted(eligible_ids), type=pa.string())
    candidate_count = len(candidate_ids)

    temporary_handle = tempfile.NamedTemporaryFile(
        prefix=f".{output_parquet.name}.",
        suffix=".tmp",
        dir=output_parquet.parent,
        delete=False,
    )
    temporary_path = Path(temporary_handle.name)
    temporary_handle.close()

    schema = pa.schema(
        [
            ("patent_id", pa.string()),
            ("citation_patent_id", pa.string()),
        ]
    )
    source_rows = 0
    hit_rows = 0
    batch_count = 0
    writer: pq.ParquetWriter | None = None
    try:
        writer = pq.ParquetWriter(temporary_path, schema, compression="zstd")
        if candidate_count:
            with zipfile.ZipFile(citation_zip) as archive:
                with archive.open(zip_member) as source:
                    reader = pacsv.open_csv(
                        source,
                        read_options=pacsv.ReadOptions(block_size=block_size),
                        parse_options=pacsv.ParseOptions(delimiter="\t"),
                        convert_options=pacsv.ConvertOptions(
                            include_columns=["patent_id", "citation_patent_id"],
                            column_types={
                                "patent_id": pa.string(),
                                "citation_patent_id": pa.string(),
                            },
                            strings_can_be_null=True,
                            null_values=[""],
                        ),
                    )
                    for batch in reader:
                        source_rows += batch.num_rows
                        batch_count += 1
                        mask = pc.is_in(
                            batch.column("citation_patent_id"),
                            value_set=candidate_ids,
                        )
                        hits = batch.filter(mask)
                        if hits.num_rows:
                            writer.write_table(pa.Table.from_batches([hits], schema=schema))
                            hit_rows += hits.num_rows

        writer.close()
        writer = None
        os.replace(temporary_path, output_parquet)
    except BaseException:
        if writer is not None:
            writer.close()
        temporary_path.unlink(missing_ok=True)
        raise

    return CitationFilterResult(
        candidate_patent_count=candidate_count,
        source_row_count=source_rows,
        hit_row_count=hit_rows,
        batch_count=batch_count,
        output_parquet=output_parquet,
    )
