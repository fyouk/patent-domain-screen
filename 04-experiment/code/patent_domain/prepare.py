"""Stable source-to-Parquet preparation steps for the frozen data snapshot."""

from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa

from .zip_stream import StreamResult, stream_tsv_zip_to_parquet


@dataclass(frozen=True)
class PrepareSpec:
    filename: str
    zip_member: str
    output_name: str
    columns: tuple[str, ...]
    column_types: dict[str, pa.DataType]


PREPARE_SPECS = {
    "application": PrepareSpec(
        filename="g_application.tsv.zip",
        zip_member="g_application.tsv",
        output_name="source_application.parquet",
        columns=("application_id", "patent_id", "filing_date"),
        column_types={
            "application_id": pa.string(),
            "patent_id": pa.string(),
            "filing_date": pa.string(),
        },
    ),
    "patent": PrepareSpec(
        filename="g_patent.tsv.zip",
        zip_member="g_patent.tsv",
        output_name="source_patent.parquet",
        columns=(
            "patent_id",
            "patent_type",
            "patent_date",
            "patent_title",
            "wipo_kind",
            "withdrawn",
        ),
        column_types={
            "patent_id": pa.string(),
            "patent_type": pa.string(),
            "patent_date": pa.string(),
            "patent_title": pa.string(),
            "wipo_kind": pa.string(),
            "withdrawn": pa.int64(),
        },
    ),
    "ipc": PrepareSpec(
        filename="g_ipc_at_issue.tsv.zip",
        zip_member="g_ipc_at_issue.tsv",
        output_name="source_ipc_at_issue.parquet",
        columns=(
            "patent_id",
            "section",
            "ipc_class",
            "subclass",
            "main_group",
            "classification_value",
            "classification_level",
            "action_date",
            "ipc_version_indicator",
        ),
        column_types={
            "patent_id": pa.string(),
            "section": pa.string(),
            "ipc_class": pa.string(),
            "subclass": pa.string(),
            "main_group": pa.string(),
            "classification_value": pa.string(),
            "classification_level": pa.string(),
            "action_date": pa.string(),
            "ipc_version_indicator": pa.string(),
        },
    ),
}


def prepare_source_table(
    project_root: Path, table_name: str, *, overwrite: bool = False
) -> StreamResult:
    """Prepare one registered source table into a narrow immutable Parquet."""

    try:
        spec = PREPARE_SPECS[table_name]
    except KeyError as exc:
        raise ValueError(f"unsupported prepare table: {table_name}") from exc

    project_root = Path(project_root)
    raw_dir = project_root / "03-data/raw/patentsview-2024"
    processed_dir = project_root / "03-data/processed/pv-2024-12-31/v1"
    return stream_tsv_zip_to_parquet(
        zip_path=raw_dir / spec.filename,
        zip_member=spec.zip_member,
        output_path=processed_dir / spec.output_name,
        columns=spec.columns,
        column_types=spec.column_types,
        overwrite=overwrite,
    )
