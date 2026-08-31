from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from pathlib import Path
from uuid import uuid4

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .gates import (
    MainGroupEvidence,
    MainGroupThresholds,
    evaluate_main_group,
)
from .vintage import CodeVintageEvidence


OUTPUT_FILES = (
    "application-primary-ipc-holds.parquet",
    "code-vintage-evidence.parquet",
    "main-group-stats.parquet",
    "main-group-gate-ledger.parquet",
    "target-pool-candidates-a.parquet",
    "target-pool-candidates-b.parquet",
    "target-pool-watchlist.parquet",
    "target-pool-members.parquet",
)


@dataclass(frozen=True)
class MainGroupRunSummary:
    run_status: str
    code_count: int
    candidate_a_count: int
    candidate_b_count: int
    watchlist_count: int
    code_vintage_hold_count: int
    lineage_hold_count: int
    member_recency_fail_count: int
    scale_insufficient_count: int
    held_application_count: int


VINTAGE_SCHEMA = pa.schema(
    [
        ("ipc_main_group", pa.string()),
        ("wipo_symbol", pa.string()),
        ("scheme_entry_type", pa.string()),
        ("scheme_title", pa.string()),
        ("symbol_first_appearance_date", pa.date32()),
        ("first_classifying_date", pa.date32()),
        ("current_contiguous_classifying_start", pa.date32()),
        ("entry_type_at_snapshot", pa.string()),
        ("warning_applies", pa.bool_()),
        ("concordance_status", pa.string()),
    ]
)

STATS_SCHEMA = pa.schema(
    [
        *VINTAGE_SCHEMA,
        ("application_count", pa.int64()),
        ("recent_application_count", pa.int64()),
        ("legacy_pre_code_application_count", pa.int64()),
        ("earliest_filing_date", pa.date32()),
        ("median_filing_date", pa.date32()),
        ("latest_filing_date", pa.date32()),
    ]
)

LEDGER_SCHEMA = pa.schema(
    [
        *STATS_SCHEMA,
        ("recent_application_share", pa.float64()),
        ("legacy_pre_code_share", pa.float64()),
        ("code_vintage_bucket", pa.string()),
        ("code_vintage_status", pa.string()),
        ("lineage_status", pa.string()),
        ("member_recency_status", pa.string()),
        ("scale_tier", pa.string()),
        ("pool_status", pa.string()),
        ("reason_codes", pa.list_(pa.string())),
        ("lineage_reason_codes", pa.list_(pa.string())),
    ]
)


def _sql_path(path: Path) -> str:
    return str(Path(path).resolve()).replace("'", "''")


def _copy_no_replace(
    connection: duckdb.DuckDBPyConnection, query: str, output: Path
) -> None:
    if output.exists():
        raise FileExistsError(output)
    temporary = output.with_name(f".{output.name}.{uuid4().hex}.tmp")
    try:
        connection.execute(
            f"COPY ({query}) TO '{_sql_path(temporary)}' "
            "(FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        os.link(temporary, output, follow_symlinks=False)
    finally:
        temporary.unlink(missing_ok=True)


def _write_table_no_replace(table: pa.Table, output: Path) -> None:
    if output.exists():
        raise FileExistsError(output)
    temporary = output.with_name(f".{output.name}.{uuid4().hex}.tmp")
    try:
        pq.write_table(table, temporary, compression="zstd")
        os.link(temporary, output, follow_symlinks=False)
    finally:
        temporary.unlink(missing_ok=True)


def _rows_table(rows: list[dict[str, object]], schema: pa.Schema) -> pa.Table:
    return pa.Table.from_pylist(rows, schema=schema)


def run_main_group_screen(
    *,
    canonical_grants_path: Path,
    patent_primary_ipc_path: Path,
    output_root: Path,
    code_vintage_evidence: tuple[CodeVintageEvidence, ...],
    thresholds: MainGroupThresholds,
) -> MainGroupRunSummary:
    """Build application-level target pools from one primary IPC main group."""

    canonical_grants_path = Path(canonical_grants_path).resolve(strict=True)
    patent_primary_ipc_path = Path(patent_primary_ipc_path).resolve(strict=True)
    output_root = Path(output_root)
    existing = [output_root / name for name in OUTPUT_FILES if (output_root / name).exists()]
    if existing:
        raise FileExistsError(f"refusing to overwrite outputs: {existing}")
    output_root.mkdir(parents=True, exist_ok=True)
    scratch = output_root / ".duckdb-tmp"
    scratch.mkdir(exist_ok=True)

    vintage_rows = [asdict(row) for row in code_vintage_evidence]
    vintage_table = _rows_table(vintage_rows, VINTAGE_SCHEMA)
    _write_table_no_replace(
        vintage_table, output_root / "code-vintage-evidence.parquet"
    )

    connection = duckdb.connect()
    try:
        connection.execute("SET threads = 6")
        connection.execute("SET memory_limit = '8GB'")
        connection.execute(f"SET temp_directory = '{_sql_path(scratch)}'")
        connection.execute("SET max_temp_directory_size = '80GB'")
        connection.execute("SET preserve_insertion_order = false")
        connection.register("code_vintage_input", vintage_table)
        connection.execute(
            f"""
            CREATE VIEW grants AS
            SELECT * FROM read_parquet('{_sql_path(canonical_grants_path)}');
            CREATE VIEW primary_ipc AS
            SELECT * FROM read_parquet('{_sql_path(patent_primary_ipc_path)}');

            CREATE TABLE application_groups AS
            SELECT
                g.application_id,
                count(DISTINCT g.filing_date)::BIGINT
                    AS filing_date_cardinality,
                min(g.filing_date) AS filing_date,
                count(DISTINCT p.primary_ipc_main_group)::BIGINT
                    AS primary_main_group_cardinality,
                count(DISTINCT p.patent_id)::BIGINT
                    AS primary_document_count,
                min(p.primary_ipc_main_group) AS ipc_main_group,
                count(DISTINCT g.patent_id)::BIGINT AS grant_document_count,
                first(g.patent_id ORDER BY g.patent_date, g.patent_id)
                    AS representative_patent_id,
                first(g.patent_date ORDER BY g.patent_date, g.patent_id)
                    AS representative_patent_date,
                first(g.patent_title ORDER BY g.patent_date, g.patent_id)
                    AS representative_patent_title
            FROM grants g
            LEFT JOIN primary_ipc p USING (patent_id)
            GROUP BY g.application_id;

            CREATE TABLE eligible_applications AS
            SELECT * FROM application_groups
            WHERE application_id IS NOT NULL
              AND trim(application_id) <> ''
              AND filing_date_cardinality = 1
              AND primary_main_group_cardinality = 1
              AND primary_document_count = grant_document_count
              AND filing_date IS NOT NULL;

            CREATE TABLE application_holds AS
            SELECT *,
                list_filter([
                    CASE
                        WHEN application_id IS NULL OR trim(application_id) = ''
                        THEN 'APPLICATION_ID_MISSING'
                    END,
                    CASE
                        WHEN filing_date_cardinality = 0
                        THEN 'FILING_DATE_MISSING'
                        WHEN filing_date_cardinality > 1
                        THEN 'FILING_DATE_CONFLICT'
                    END,
                    CASE
                        WHEN primary_main_group_cardinality = 0
                        THEN 'PRIMARY_MAIN_GROUP_MISSING'
                        WHEN primary_main_group_cardinality > 1
                        THEN 'PRIMARY_MAIN_GROUP_CONFLICT'
                        WHEN primary_document_count < grant_document_count
                        THEN 'PRIMARY_MAIN_GROUP_MISSING_ON_GRANT'
                    END
                ], item -> item IS NOT NULL) AS hold_reasons
            FROM application_groups
            WHERE NOT (
                application_id IS NOT NULL
                AND trim(application_id) <> ''
                AND filing_date_cardinality = 1
                AND primary_main_group_cardinality = 1
                AND primary_document_count = grant_document_count
                AND filing_date IS NOT NULL
            );

            CREATE TABLE main_group_stats AS
            SELECT
                a.ipc_main_group,
                v.wipo_symbol,
                v.scheme_entry_type,
                v.scheme_title,
                v.symbol_first_appearance_date,
                v.first_classifying_date,
                v.current_contiguous_classifying_start,
                v.entry_type_at_snapshot,
                v.warning_applies,
                coalesce(v.concordance_status, 'WIPO_EVIDENCE_MISSING')
                    AS concordance_status,
                count(*)::BIGINT AS application_count,
                count(*) FILTER (
                    WHERE a.filing_date >= DATE '{thresholds.recent_member_start.isoformat()}'
                      AND a.filing_date <= DATE '{thresholds.recent_member_end.isoformat()}'
                )::BIGINT AS recent_application_count,
                count(*) FILTER (
                    WHERE v.first_classifying_date IS NOT NULL
                      AND a.filing_date < v.first_classifying_date
                )::BIGINT AS legacy_pre_code_application_count,
                min(a.filing_date) AS earliest_filing_date,
                quantile_disc(a.filing_date, 0.5) AS median_filing_date,
                max(a.filing_date) AS latest_filing_date
            FROM eligible_applications a
            LEFT JOIN code_vintage_input v USING (ipc_main_group)
            GROUP BY ALL;
            """
        )
        _copy_no_replace(
            connection,
            "SELECT * FROM application_holds",
            output_root / "application-primary-ipc-holds.parquet",
        )
        _copy_no_replace(
            connection,
            "SELECT * FROM main_group_stats ORDER BY ipc_main_group",
            output_root / "main-group-stats.parquet",
        )
        columns = [
            description[0]
            for description in connection.execute(
                "SELECT * FROM main_group_stats LIMIT 0"
            ).description
        ]
        raw_rows = [
            dict(zip(columns, row, strict=True))
            for row in connection.execute(
                "SELECT * FROM main_group_stats ORDER BY ipc_main_group"
            ).fetchall()
        ]
        held_application_count = connection.execute(
            "SELECT count(*) FROM application_holds"
        ).fetchone()[0]

        ledger_rows: list[dict[str, object]] = []
        for row in raw_rows:
            decision = evaluate_main_group(
                MainGroupEvidence(
                    ipc_main_group=row["ipc_main_group"],
                    scheme_entry_type=row["scheme_entry_type"],
                    entry_type_at_snapshot=row["entry_type_at_snapshot"],
                    first_classifying_date=row["first_classifying_date"],
                    current_contiguous_classifying_start=row[
                        "current_contiguous_classifying_start"
                    ],
                    warning_applies=row["warning_applies"],
                    concordance_status=row["concordance_status"],
                    application_count=row["application_count"],
                    recent_application_count=row["recent_application_count"],
                    legacy_pre_code_application_count=row[
                        "legacy_pre_code_application_count"
                    ],
                ),
                thresholds,
            )
            ledger_rows.append(
                {
                    **row,
                    **asdict(decision),
                    "reason_codes": list(decision.reason_codes),
                    "lineage_reason_codes": list(
                        decision.lineage_reason_codes
                    ),
                }
            )

        ledger_table = _rows_table(ledger_rows, LEDGER_SCHEMA)
        _write_table_no_replace(
            ledger_table, output_root / "main-group-gate-ledger.parquet"
        )
        for status, filename in (
            (
                "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_A",
                "target-pool-candidates-a.parquet",
            ),
            (
                "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_B",
                "target-pool-candidates-b.parquet",
            ),
            (
                "IPC_MAIN_GROUP_TARGET_POOL_WATCHLIST",
                "target-pool-watchlist.parquet",
            ),
        ):
            _write_table_no_replace(
                _rows_table(
                    [row for row in ledger_rows if row["pool_status"] == status],
                    LEDGER_SCHEMA,
                ),
                output_root / filename,
            )

        selected = [
            {
                "ipc_main_group": row["ipc_main_group"],
                "pool_status": row["pool_status"],
            }
            for row in ledger_rows
            if row["pool_status"]
            in {
                "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_A",
                "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_B",
                "IPC_MAIN_GROUP_TARGET_POOL_WATCHLIST",
            }
        ]
        selected_schema = pa.schema(
            [("ipc_main_group", pa.string()), ("pool_status", pa.string())]
        )
        connection.register(
            "selected_codes", _rows_table(selected, selected_schema)
        )
        _copy_no_replace(
            connection,
            f"""
            SELECT
                a.ipc_main_group,
                s.pool_status,
                a.application_id,
                a.filing_date,
                a.representative_patent_id,
                a.representative_patent_date,
                a.representative_patent_title,
                a.grant_document_count,
                CASE
                    WHEN a.filing_date >= DATE '{thresholds.recent_member_start.isoformat()}'
                     AND a.filing_date <= DATE '{thresholds.recent_member_end.isoformat()}'
                    THEN 'RECENT_{thresholds.recent_member_start.year}_{thresholds.recent_member_end.year}'
                    ELSE 'OUTSIDE_RECENT_COHORT'
                END AS member_recency_bucket
            FROM eligible_applications a
            INNER JOIN selected_codes s USING (ipc_main_group)
            ORDER BY a.ipc_main_group, a.filing_date, a.application_id
            """,
            output_root / "target-pool-members.parquet",
        )
    finally:
        connection.close()

    counts = {
        status: sum(row["pool_status"] == status for row in ledger_rows)
        for status in {
            "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_A",
            "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_B",
            "IPC_MAIN_GROUP_TARGET_POOL_WATCHLIST",
            "IPC_MAIN_GROUP_CODE_VINTAGE_HOLD",
            "IPC_MAIN_GROUP_MEMBER_RECENCY_FAIL",
            "IPC_MAIN_GROUP_SCALE_INSUFFICIENT",
        }
    }
    candidate_a = counts["IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_A"]
    candidate_b = counts["IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_B"]
    watchlist = counts["IPC_MAIN_GROUP_TARGET_POOL_WATCHLIST"]
    return MainGroupRunSummary(
        run_status=(
            "TARGET_POOLS_FOUND"
            if candidate_a or candidate_b
            else (
                "WATCHLIST_ONLY_TARGET_POOLS_FOUND"
                if watchlist
                else "NO_TARGET_POOL_PASSES_D1"
            )
        ),
        code_count=len(ledger_rows),
        candidate_a_count=candidate_a,
        candidate_b_count=candidate_b,
        watchlist_count=watchlist,
        code_vintage_hold_count=sum(
            row["code_vintage_status"] != "PASS" for row in ledger_rows
        ),
        lineage_hold_count=sum(
            row["lineage_status"] != "PASS" for row in ledger_rows
        ),
        member_recency_fail_count=sum(
            row["member_recency_status"] != "PASS" for row in ledger_rows
        ),
        scale_insufficient_count=sum(
            row["scale_tier"] is None for row in ledger_rows
        ),
        held_application_count=int(held_application_count),
    )
