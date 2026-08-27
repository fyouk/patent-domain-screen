from __future__ import annotations

import csv
from dataclasses import dataclass
import io
import os
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq


INPUT_COLUMNS = (
    "专利类型",
    "申请号",
    "申请日",
    "公开公告号",
    "公开公告日",
    "授权公告号",
    "授权公告日",
    "IPC分类号",
    "IPC主分类号",
    "专利名称",
    "被引证次数",
)

OUTPUT_NAMES = {
    "专利类型": "patent_type",
    "申请号": "application_id",
    "申请日": "filing_date",
    "公开公告号": "publication_id",
    "公开公告日": "publication_date",
    "授权公告号": "grant_publication_id",
    "授权公告日": "grant_publication_date",
    "IPC分类号": "ipc_symbols",
    "IPC主分类号": "primary_ipc_symbol",
    "专利名称": "title",
    "被引证次数": "forward_citation_count",
}

OUTPUT_SCHEMA = pa.schema(
    [
        ("source_record_id", pa.string()),
        ("source_partition", pa.string()),
        *((OUTPUT_NAMES[name], pa.string()) for name in INPUT_COLUMNS),
    ]
)

@dataclass(frozen=True)
class StreamResult:
    source_row_count: int
    embedded_header_count: int
    output_row_count: int
    output_path: Path


def stream_csv_observations(
    source: BinaryIO,
    *,
    output_path: Path,
    source_partition: str,
    batch_size: int = 100_000,
) -> StreamResult:
    """Stream the required community-CSV columns into a narrow Parquet."""

    output_path = Path(output_path)
    if output_path.exists():
        raise FileExistsError(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    temporary = output_path.with_name(
        f".{output_path.name}.{uuid4().hex}.tmp"
    )
    source_rows = embedded_headers = output_rows = 0
    csv.field_size_limit(100_000_000)
    text = io.TextIOWrapper(
        source,
        encoding="utf-8-sig",
        errors="strict",
        newline="",
    )
    parquet_writer: pq.ParquetWriter | None = None
    try:
        reader = csv.reader(text, strict=True)
        try:
            header = next(reader)
        except StopIteration as error:
            raise ValueError("community CSV is empty") from error
        missing = [name for name in INPUT_COLUMNS if name not in header]
        if missing:
            raise ValueError(
                f"community CSV required columns are missing: {missing}"
            )
        positions = {name: header.index(name) for name in INPUT_COLUMNS}
        minimum_fields = max(positions.values()) + 1
        maximum_fields = max(len(header), 35)
        application_position = positions["申请号"]
        buffers: dict[str, list[str | None]] = {
            field.name: [] for field in OUTPUT_SCHEMA
        }

        def flush() -> None:
            nonlocal output_rows
            if not buffers["source_record_id"]:
                return
            table = pa.Table.from_pydict(buffers, schema=OUTPUT_SCHEMA)
            assert parquet_writer is not None
            parquet_writer.write_table(table)
            output_rows += table.num_rows
            for values in buffers.values():
                values.clear()

        parquet_writer = pq.ParquetWriter(
            temporary,
            OUTPUT_SCHEMA,
            compression="zstd",
        )
        for source_ordinal, row in enumerate(reader, start=1):
            source_rows += 1
            if not minimum_fields <= len(row) <= maximum_fields:
                raise ValueError(
                    f"unexpected CSV field count at logical row "
                    f"{source_ordinal}: {len(row)}"
                )
            if row[application_position].strip() == "申请号":
                embedded_headers += 1
                continue
            buffers["source_record_id"].append(
                f"{source_partition}:{source_ordinal}"
            )
            buffers["source_partition"].append(source_partition)
            for input_name in INPUT_COLUMNS:
                value = row[positions[input_name]].strip()
                buffers[OUTPUT_NAMES[input_name]].append(value or None)
            if len(buffers["source_record_id"]) >= batch_size:
                flush()
        flush()
        parquet_writer.close()
        parquet_writer = None
        os.link(temporary, output_path, follow_symlinks=False)
    except BaseException:
        if parquet_writer is not None:
            parquet_writer.close()
        raise
    finally:
        temporary.unlink(missing_ok=True)
        try:
            text.detach()
        except (ValueError, OSError):
            pass

    return StreamResult(
        source_row_count=source_rows,
        embedded_header_count=embedded_headers,
        output_row_count=output_rows,
        output_path=output_path,
    )
