"""Stream the complete ST.8 IPC evidence for candidate member patents."""

from __future__ import annotations

import csv
import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

IPC_DETAIL_COLUMNS = (
    "patent_id",
    "ipc_sequence",
    "classification_level",
    "section",
    "ipc_class",
    "subclass",
    "main_group",
    "subgroup",
    "classification_value",
    "classification_status",
    "classification_data_source",
    "action_date",
    "ipc_version_indicator",
)


@dataclass(frozen=True)
class IpcDetailExtractionResult:
    source_row_count: int
    candidate_row_count: int
    source_batch_count: int
    candidate_patent_count: int


def _read_header(archive: zipfile.ZipFile, member: str) -> tuple[str, ...]:
    with archive.open(member) as source:
        line = source.readline().decode("utf-8-sig").rstrip("\r\n")
        return tuple(next(csv.reader([line], delimiter="\t")))


def stream_candidate_ipc_detail(
    *,
    zip_path: Path,
    zip_member: str,
    membership_path: Path,
    output_path: Path,
    block_size: int = 16 * 1024 * 1024,
) -> IpcDetailExtractionResult:
    """Filter a 24M-row raw IPC ZIP without dropping subgroup or ST.8 fields."""

    output = Path(output_path)
    if output.exists():
        raise FileExistsError(output)
    membership = pq.read_table(membership_path, columns=["patent_id"])
    candidate_ids = sorted(
        {value for value in membership.column("patent_id").to_pylist() if value}
    )
    if not candidate_ids:
        raise ValueError("candidate membership contains no patent ids")
    value_set = pa.array(candidate_ids, type=pa.string())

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
    candidate_rows = 0
    batches = 0
    try:
        with zipfile.ZipFile(zip_path) as archive:
            header = _read_header(archive, zip_member)
            if header != IPC_DETAIL_COLUMNS:
                raise ValueError(
                    "IPC source header does not match the frozen recency-v0.2 contract"
                )
            with archive.open(zip_member) as source:
                reader = pacsv.open_csv(
                    source,
                    read_options=pacsv.ReadOptions(
                        block_size=max(block_size, 64 * 1024)
                    ),
                    parse_options=pacsv.ParseOptions(delimiter="\t"),
                    convert_options=pacsv.ConvertOptions(
                        include_columns=list(IPC_DETAIL_COLUMNS),
                        column_types={
                            column: pa.string() for column in IPC_DETAIL_COLUMNS
                        },
                        strings_can_be_null=True,
                        null_values=[""],
                    ),
                )
                for batch in reader:
                    if writer is None:
                        writer = pq.ParquetWriter(
                            temporary, batch.schema, compression="zstd"
                        )
                    source_rows += batch.num_rows
                    batches += 1
                    mask = pc.is_in(batch.column("patent_id"), value_set=value_set)
                    selected = batch.filter(mask)
                    if selected.num_rows:
                        writer.write_batch(selected)
                        candidate_rows += selected.num_rows
        if writer is None:
            raise ValueError("IPC source contains no data batches")
        writer.close()
        writer = None
        os.link(temporary, output, follow_symlinks=False)
        temporary.unlink()
    except BaseException:
        if writer is not None:
            writer.close()
        temporary.unlink(missing_ok=True)
        raise

    return IpcDetailExtractionResult(
        source_row_count=source_rows,
        candidate_row_count=candidate_rows,
        source_batch_count=batches,
        candidate_patent_count=len(candidate_ids),
    )


def validate_candidate_ipc_detail(
    *,
    zip_path: Path,
    zip_member: str,
    membership_path: Path,
    output_path: Path,
    block_size: int = 16 * 1024 * 1024,
) -> list[str]:
    """Re-extract candidate ST.8 rows and compare every published field."""

    required = (Path(zip_path), Path(membership_path), Path(output_path))
    if any(not path.is_file() for path in required):
        return ["IPC_DETAIL_REQUIRED_INPUT_MISSING"]
    try:
        with tempfile.TemporaryDirectory() as temporary:
            expected_path = Path(temporary) / "candidate_ipc_detail.parquet"
            stream_candidate_ipc_detail(
                zip_path=zip_path,
                zip_member=zip_member,
                membership_path=membership_path,
                output_path=expected_path,
                block_size=block_size,
            )
            actual = pq.read_table(output_path).combine_chunks()
            expected = pq.read_table(expected_path).combine_chunks()
            if not actual.equals(expected):
                return ["IPC_DETAIL_OUTPUT_MISMATCH"]
    except (OSError, RuntimeError, TypeError, ValueError, pa.ArrowException):
        return ["IPC_DETAIL_RECOMPUTE_FAILED"]
    return []
