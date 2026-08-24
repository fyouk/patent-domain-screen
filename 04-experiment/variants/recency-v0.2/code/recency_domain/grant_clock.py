"""Build an all-US-grant date clock for external citation timing."""

from __future__ import annotations

import csv
import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

PATENT_SOURCE_COLUMNS = (
    "patent_id",
    "patent_type",
    "patent_date",
    "patent_title",
    "wipo_kind",
    "num_claims",
    "withdrawn",
    "filename",
)


@dataclass(frozen=True)
class GrantClockBuildResult:
    source_row_count: int
    source_batch_count: int
    valid_grant_date_count: int
    invalid_or_missing_grant_date_count: int
    duplicate_patent_id_count: int


def build_all_grant_clock(
    *,
    zip_path: Path,
    zip_member: str,
    output_path: Path,
    block_size: int = 16 * 1024 * 1024,
) -> GrantClockBuildResult:
    """Keep grant dates for every patent type so outside-domain citers remain visible."""

    if block_size <= 0:
        raise ValueError("block_size must be positive")
    output = Path(output_path)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix=f".{output.name}.",
        suffix=".tmp",
        dir=output.parent,
        delete=False,
    ) as handle:
        temporary = Path(handle.name)
    writer: pq.ParquetWriter | None = None
    source_rows = 0
    source_batches = 0
    valid_dates = 0
    try:
        with zipfile.ZipFile(zip_path) as archive:
            if zip_member not in archive.namelist():
                raise ValueError(f"patent ZIP member missing: {zip_member}")
            with archive.open(zip_member) as source:
                raw_header = source.readline().decode("utf-8-sig").rstrip("\r\n")
                observed_header = tuple(next(csv.reader([raw_header], delimiter="\t")))
                if observed_header != PATENT_SOURCE_COLUMNS:
                    raise ValueError("patent source header mismatch")
                reader = pacsv.open_csv(
                    source,
                    read_options=pacsv.ReadOptions(
                        block_size=max(block_size, 64 * 1024),
                        column_names=list(PATENT_SOURCE_COLUMNS),
                    ),
                    parse_options=pacsv.ParseOptions(delimiter="\t"),
                    convert_options=pacsv.ConvertOptions(
                        include_columns=["patent_id", "patent_date"],
                        column_types={
                            "patent_id": pa.string(),
                            "patent_date": pa.string(),
                        },
                        strings_can_be_null=True,
                        null_values=[""],
                    ),
                )
                schema = pa.schema(
                    [("patent_id", pa.string()), ("patent_date", pa.date32())]
                )
                writer = pq.ParquetWriter(temporary, schema, compression="zstd")
                for batch in reader:
                    parsed = pc.strptime(
                        batch.column("patent_date"),
                        format="%Y-%m-%d",
                        unit="s",
                        error_is_null=True,
                    ).cast(pa.date32())
                    output_batch = pa.RecordBatch.from_arrays(
                        [batch.column("patent_id"), parsed], schema=schema
                    )
                    writer.write_batch(output_batch)
                    source_rows += batch.num_rows
                    source_batches += 1
                    valid_dates += int(pc.sum(pc.is_valid(parsed)).as_py() or 0)
        if writer is None:
            raise ValueError("patent source contains no data")
        writer.close()
        writer = None
        connection = duckdb.connect()
        try:
            escaped = str(temporary.resolve()).replace("'", "''")
            null_ids, duplicate_ids = connection.execute(
                f"""
                SELECT
                    count(*) FILTER (WHERE patent_id IS NULL),
                    count(*) - count(DISTINCT patent_id)
                FROM read_parquet('{escaped}')
                """
            ).fetchone()
        finally:
            connection.close()
        if null_ids:
            raise ValueError("all-grant clock contains null patent ids")
        if duplicate_ids:
            raise ValueError("all-grant clock contains duplicate patent ids")
        os.link(temporary, output, follow_symlinks=False)
        temporary.unlink()
    except BaseException:
        if writer is not None:
            writer.close()
        temporary.unlink(missing_ok=True)
        raise
    return GrantClockBuildResult(
        source_row_count=source_rows,
        source_batch_count=source_batches,
        valid_grant_date_count=valid_dates,
        invalid_or_missing_grant_date_count=source_rows - valid_dates,
        duplicate_patent_id_count=int(duplicate_ids),
    )


def validate_all_grant_clock(
    *,
    zip_path: Path,
    zip_member: str,
    output_path: Path,
    block_size: int = 16 * 1024 * 1024,
) -> list[str]:
    """Rebuild the complete grant clock and compare every published field."""

    if not Path(zip_path).is_file() or not Path(output_path).is_file():
        return ["GRANT_CLOCK_REQUIRED_INPUT_MISSING"]
    try:
        with tempfile.TemporaryDirectory() as temporary:
            expected_path = Path(temporary) / "all_grant_clock.parquet"
            build_all_grant_clock(
                zip_path=zip_path,
                zip_member=zip_member,
                output_path=expected_path,
                block_size=block_size,
            )
            actual = pq.read_table(output_path).combine_chunks()
            expected = pq.read_table(expected_path).combine_chunks()
            if not actual.equals(expected):
                return ["GRANT_CLOCK_OUTPUT_MISMATCH"]
    except (OSError, RuntimeError, TypeError, ValueError, pa.ArrowException):
        return ["GRANT_CLOCK_RECOMPUTE_FAILED"]
    return []
