from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import shutil
import sys
from uuid import uuid4

import duckdb
import pyarrow as pa

from .gates import IPC4PairEvidence, IPC4Thresholds, evaluate_pair
from .ipc import canonical_ipc_subclass


OUTPUT_FILES = (
    "capacity-preflight.parquet",
    "pair-stats.parquet",
    "pair-gate-ledger.parquet",
    "annual-trajectory.parquet",
    "selected-pairs-a.parquet",
    "selected-pairs-b.parquet",
    "selected-pairs-watchlist.parquet",
    "early-large-trajectory-reference.parquet",
    "application-members.parquet",
    "pair-support-audit.parquet",
    "semantic-review-sample.parquet",
    "application-holds.parquet",
    "ipc-parse-holds.parquet",
)


SELECTED_STATUSES = (
    "IPC4_TRAJECTORY_CANDIDATE_A",
    "IPC4_TRAJECTORY_CANDIDATE_B",
    "IPC4_TRAJECTORY_WATCHLIST",
)
EARLY_REFERENCE_STATUS = "EARLY_LARGE_TRAJECTORY_REFERENCE"
SEMANTIC_SAMPLE_SEED = (
    "cn-ipc4-cooccurrence-trajectory-sensitivity-v0.1|semantic-review|1"
)


@dataclass(frozen=True)
class IPC4RunSummary:
    run_status: str
    pair_count: int
    pair_membership_count: int
    eligible_application_count: int
    application_subclass_membership_count: int
    max_subclasses_per_application: int
    estimated_pair_membership_count: int
    estimated_grant_pair_membership_count: int
    capacity_status: str
    candidate_a_count: int
    candidate_b_count: int
    watchlist_count: int
    held_application_count: int
    no_pair_application_count: int
    coverage_limit_application_count: int
    invalid_main_group_count: int
    cross_grant_union_only_membership_count: int
    selected_member_count: int
    selected_unique_application_count: int
    early_reference_count: int
    component_history_hold_count: int
    member_recency_fail_count: int
    right_censored_hold_count: int
    scale_insufficient_count: int
    semantic_review_sample_count: int


PAIR_STATS_SCHEMA = pa.schema(
    [
        ("code_a", pa.string()),
        ("code_b", pa.string()),
        ("origin_date", pa.date32()),
        ("application_count", pa.int64()),
        ("origin_application_count", pa.int64()),
        ("follow_on_application_count", pa.int64()),
        ("recent_application_count", pa.int64()),
        ("code_a_first_observed_date", pa.date32()),
        ("code_b_first_observed_date", pa.date32()),
        ("code_a_prior_application_count", pa.int64()),
        ("code_b_prior_application_count", pa.int64()),
        ("same_grant_support_application_count", pa.int64()),
        ("cross_grant_union_only_application_count", pa.int64()),
    ]
)

PAIR_LEDGER_SCHEMA = pa.schema(
    [
        *PAIR_STATS_SCHEMA,
        ("pair_status", pa.string()),
        ("scale_tier", pa.string()),
        ("component_history_status", pa.string()),
        ("member_recency_status", pa.string()),
        ("support_audit_status", pa.string()),
        ("recent_application_share", pa.float64()),
        ("same_grant_support_share", pa.float64()),
        ("reason_codes", pa.list_(pa.string())),
        ("support_reason_codes", pa.list_(pa.string())),
    ]
)

IPC_MAPPING_SCHEMA = pa.schema(
    [("ipc_main_group", pa.string()), ("ipc_subclass", pa.string())]
)

CAPACITY_PREFLIGHT_SCHEMA = pa.schema(
    [
        ("eligible_application_count", pa.int64()),
        ("applications_with_valid_ipc", pa.int64()),
        ("application_subclass_membership_count", pa.int64()),
        ("max_subclasses_per_application", pa.int64()),
        ("p50_subclasses_per_application", pa.float64()),
        ("p90_subclasses_per_application", pa.float64()),
        ("p99_subclasses_per_application", pa.float64()),
        ("p999_subclasses_per_application", pa.float64()),
        ("estimated_pair_membership_count", pa.int64()),
        ("grants_with_valid_ipc", pa.int64()),
        ("grant_subclass_membership_count", pa.int64()),
        ("max_subclasses_per_grant", pa.int64()),
        ("p99_subclasses_per_grant", pa.float64()),
        ("estimated_grant_pair_membership_count", pa.int64()),
        ("no_pair_application_count", pa.int64()),
        ("max_subclasses_per_application_limit", pa.int64()),
        ("max_estimated_pair_memberships_limit", pa.int64()),
        ("max_estimated_grant_pair_memberships_limit", pa.int64()),
        ("duckdb_threads", pa.int64()),
        ("duckdb_memory_limit", pa.string()),
        ("max_temp_directory_size", pa.string()),
        ("available_disk_bytes_at_start", pa.int64()),
        ("capacity_status", pa.string()),
    ]
)


def _sql_path(path: Path) -> str:
    return str(Path(path).resolve()).replace("'", "''")


def _sql_string(value: str) -> str:
    return value.replace("'", "''")


def _normalize_duckdb_size_limit(value: object, *, name: str) -> tuple[str, int]:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a positive integer MB or GB value")
    match = re.fullmatch(r"([1-9][0-9]*)\s*(MB|GB)", value.strip().upper())
    if match is None:
        raise ValueError(f"{name} must be a positive integer MB or GB value")
    magnitude = int(match.group(1))
    unit = match.group(2)
    byte_multiplier = 1024**2 if unit == "MB" else 1024**3
    return f"{magnitude}{unit}", magnitude * byte_multiplier


def _copy_no_replace(
    connection: duckdb.DuckDBPyConnection, query: str, output: Path
) -> None:
    """Write one Parquet through a same-directory temporary and no-replace link."""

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


def _rows_table(rows: list[dict[str, object]], schema: pa.Schema) -> pa.Table:
    return pa.Table.from_pylist(rows, schema=schema)


def _relation_columns(
    connection: duckdb.DuckDBPyConnection, relation: str
) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
    }


def _require_columns(
    connection: duckdb.DuckDBPyConnection,
    relation: str,
    required: set[str],
) -> None:
    missing = sorted(required - _relation_columns(connection, relation))
    if missing:
        raise ValueError(f"{relation} is missing required columns: {missing}")


def _cleanup_staging(staging: Path) -> None:
    if not staging.exists():
        return
    for child in staging.iterdir():
        if child.is_file() or child.is_symlink():
            child.unlink(missing_ok=True)
    staging.rmdir()


def _publish_staging(staging: Path, output_root: Path) -> None:
    existing = [output_root / name for name in OUTPUT_FILES if (output_root / name).exists()]
    if existing:
        raise FileExistsError(f"refusing to overwrite outputs: {existing}")

    published: list[Path] = []
    try:
        for name in OUTPUT_FILES:
            source = staging / name
            if not source.is_file():
                raise RuntimeError(f"staged output is missing: {source}")
            destination = output_root / name
            os.link(source, destination, follow_symlinks=False)
            published.append(destination)
    except BaseException:
        for destination in reversed(published):
            destination.unlink(missing_ok=True)
        raise


def _count_status(rows: list[dict[str, object]], status: str) -> int:
    return sum(row["pair_status"] == status for row in rows)


def run_ipc4_screen(
    *,
    canonical_grants_path: Path,
    patent_ipc_path: Path,
    output_root: Path,
    thresholds: IPC4Thresholds,
    semantic_sample_per_stratum: int = 5,
    max_subclasses_per_application: int = 64,
    max_estimated_pair_memberships: int = 50_000_000,
    max_estimated_grant_pair_memberships: int = 50_000_000,
    duckdb_threads: int = 6,
    duckdb_memory_limit: str = "8GB",
    max_temp_directory_size: str = "80GB",
) -> IPC4RunSummary:
    """Screen application-level structured IPC-subclass pair trajectories.

    The two scientific inputs are read in place through DuckDB.  Only the
    distinct main-group vocabulary and pair-level evidence are materialized in
    Python; application and membership relations remain out of core.
    """

    if not isinstance(semantic_sample_per_stratum, int) or not (
        1 <= semantic_sample_per_stratum <= 5
    ):
        raise ValueError("semantic_sample_per_stratum must be an integer from 1 to 5")
    capacity_limits = {
        "max_subclasses_per_application": max_subclasses_per_application,
        "max_estimated_pair_memberships": max_estimated_pair_memberships,
        "max_estimated_grant_pair_memberships": (
            max_estimated_grant_pair_memberships
        ),
    }
    invalid_capacity_limits = [
        name
        for name, value in capacity_limits.items()
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0
    ]
    if invalid_capacity_limits:
        raise ValueError(
            "capacity limits must be positive integers: "
            f"{invalid_capacity_limits}"
        )
    if (
        isinstance(duckdb_threads, bool)
        or not isinstance(duckdb_threads, int)
        or duckdb_threads <= 0
    ):
        raise ValueError("duckdb_threads must be a positive integer")
    duckdb_memory_limit, _ = _normalize_duckdb_size_limit(
        duckdb_memory_limit, name="duckdb_memory_limit"
    )
    max_temp_directory_size, max_temp_directory_size_bytes = (
        _normalize_duckdb_size_limit(
            max_temp_directory_size,
            name="max_temp_directory_size",
        )
    )

    output_root = Path(output_root)
    existing = [output_root / name for name in OUTPUT_FILES if (output_root / name).exists()]
    if existing:
        raise FileExistsError(f"refusing to overwrite outputs: {existing}")

    canonical_grants_path = Path(canonical_grants_path).resolve(strict=True)
    patent_ipc_path = Path(patent_ipc_path).resolve(strict=True)
    output_root.mkdir(parents=True, exist_ok=True)
    available_disk_bytes_at_start = shutil.disk_usage(output_root).free
    if available_disk_bytes_at_start < max_temp_directory_size_bytes:
        raise ValueError(
            "capacity preflight failed: available disk bytes "
            f"{available_disk_bytes_at_start} are below configured DuckDB "
            f"temp ceiling {max_temp_directory_size_bytes}"
        )
    scratch = output_root / ".duckdb-tmp"
    scratch.mkdir(exist_ok=True)
    staging = output_root / f".screen-staging-{uuid4().hex}"
    staging.mkdir()

    connection = duckdb.connect()
    ledger_rows: list[dict[str, object]] = []
    summary_counts: dict[str, int] = {}
    capacity_metrics: dict[str, object] = {}
    try:
        connection.execute(f"SET threads = {duckdb_threads}")
        connection.execute(
            f"SET memory_limit = '{_sql_string(duckdb_memory_limit)}'"
        )
        connection.execute(f"SET temp_directory = '{_sql_path(scratch)}'")
        connection.execute(
            "SET max_temp_directory_size = "
            f"'{_sql_string(max_temp_directory_size)}'"
        )
        connection.execute("SET preserve_insertion_order = false")
        connection.execute(
            f"""
            CREATE VIEW grants_source AS
            SELECT * FROM read_parquet('{_sql_path(canonical_grants_path)}');
            CREATE VIEW patent_ipc_source AS
            SELECT * FROM read_parquet('{_sql_path(patent_ipc_path)}');
            """
        )
        _require_columns(
            connection,
            "grants_source",
            {
                "patent_id",
                "application_id",
                "filing_date",
                "patent_date",
                "patent_title",
                "wipo_kind",
            },
        )
        _require_columns(
            connection,
            "patent_ipc_source",
            {
                "patent_id",
                "ipc_main_group",
                "has_inventive",
                "has_additional",
            },
        )

        role_drift = connection.execute(
            """
            SELECT
                count(*) FILTER (WHERE has_inventive IS NOT NULL)
                + count(*) FILTER (WHERE has_additional IS NOT NULL)
            FROM patent_ipc_source
            """
        ).fetchone()[0]
        if role_drift:
            raise ValueError(
                "upstream IPC role fields contain non-null values; "
                "role inference is forbidden"
            )

        raw_main_groups = [
            row[0]
            for row in connection.execute(
                """
                SELECT DISTINCT CAST(ipc_main_group AS VARCHAR)
                FROM patent_ipc_source
                ORDER BY 1 NULLS FIRST
                """
            ).fetchall()
        ]
        mapping_table = _rows_table(
            [
                {
                    "ipc_main_group": value,
                    "ipc_subclass": canonical_ipc_subclass(value),
                }
                for value in raw_main_groups
            ],
            IPC_MAPPING_SCHEMA,
        )
        connection.register("ipc_mapping_input", mapping_table)

        connection.execute(
            f"""
            CREATE TABLE keyed_grants AS
            SELECT
                CAST(patent_id AS VARCHAR) AS patent_id,
                CAST(application_id AS VARCHAR) AS application_id,
                filing_date,
                patent_date,
                CAST(patent_title AS VARCHAR) AS patent_title,
                CASE
                    WHEN application_id IS NOT NULL
                     AND trim(CAST(application_id AS VARCHAR)) <> ''
                    THEN CAST(application_id AS VARCHAR)
                    ELSE '__MISSING_APPLICATION__:'
                         || coalesce(CAST(patent_id AS VARCHAR), '')
                END AS application_key
            FROM grants_source
            WHERE regexp_full_match(
                upper(trim(CAST(wipo_kind AS VARCHAR))),
                '^[BC][0-9]?$'
            );

            CREATE TABLE application_groups AS
            SELECT
                application_key,
                first(CAST(application_id AS VARCHAR)
                      ORDER BY patent_date NULLS LAST, patent_id NULLS LAST)
                    AS application_id,
                count(DISTINCT filing_date)::BIGINT AS filing_date_cardinality,
                count(*) FILTER (WHERE filing_date IS NULL)::BIGINT
                    AS filing_date_missing_count,
                min(filing_date) AS filing_date,
                count(DISTINCT patent_id)::BIGINT AS retained_grant_count,
                first(CAST(patent_id AS VARCHAR)
                      ORDER BY patent_date NULLS LAST, patent_id NULLS LAST)
                    AS representative_patent_id,
                first(patent_date
                      ORDER BY patent_date NULLS LAST, patent_id NULLS LAST)
                    AS representative_patent_date,
                first(CAST(patent_title AS VARCHAR)
                      ORDER BY patent_date NULLS LAST, patent_id NULLS LAST)
                    AS representative_patent_title
            FROM keyed_grants
            GROUP BY application_key;

            CREATE TABLE eligible_applications AS
            SELECT
                application_key,
                application_id,
                filing_date_cardinality,
                filing_date_missing_count,
                filing_date,
                retained_grant_count,
                representative_patent_id,
                representative_patent_date,
                representative_patent_title
            FROM application_groups
            WHERE application_id IS NOT NULL
              AND trim(application_id) <> ''
              AND filing_date_cardinality = 1
              AND filing_date_missing_count = 0
              AND filing_date IS NOT NULL
              AND retained_grant_count > 0;

            CREATE TABLE application_metadata_holds AS
            SELECT
                application_id,
                filing_date_cardinality,
                filing_date_missing_count,
                filing_date,
                retained_grant_count,
                representative_patent_id,
                representative_patent_date,
                representative_patent_title,
                'APPLICATION_HOLD' AS disposition,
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
                        WHEN filing_date_cardinality = 1
                         AND filing_date_missing_count > 0
                        THEN 'FILING_DATE_MISSING_ON_RETAINED_GRANT'
                    END
                ], item -> item IS NOT NULL) AS hold_reasons
            FROM application_groups
            WHERE NOT (
                application_id IS NOT NULL
                AND trim(application_id) <> ''
                AND filing_date_cardinality = 1
                AND filing_date_missing_count = 0
                AND filing_date IS NOT NULL
                AND retained_grant_count > 0
            );

            CREATE TABLE eligible_application_grants AS
            SELECT
                a.application_id,
                g.patent_id,
                g.patent_date
            FROM eligible_applications a
            INNER JOIN keyed_grants g USING (application_key);

            CREATE TABLE ipc_parse_holds AS
            SELECT DISTINCT
                CAST(p.patent_id AS VARCHAR) AS patent_id,
                g.application_id,
                CAST(p.ipc_main_group AS VARCHAR) AS ipc_main_group,
                'INVALID_CANONICAL_MAIN_GROUP' AS hold_reason
            FROM patent_ipc_source p
            INNER JOIN keyed_grants g
              ON CAST(p.patent_id AS VARCHAR) = g.patent_id
            LEFT JOIN ipc_mapping_input m
              ON CAST(p.ipc_main_group AS VARCHAR)
                 IS NOT DISTINCT FROM m.ipc_main_group
            WHERE m.ipc_subclass IS NULL;

            CREATE TABLE grant_subclasses AS
            SELECT DISTINCT
                g.patent_id,
                m.ipc_subclass
            FROM eligible_application_grants g
            INNER JOIN patent_ipc_source p
              ON g.patent_id = CAST(p.patent_id AS VARCHAR)
            INNER JOIN ipc_mapping_input m
              ON CAST(p.ipc_main_group AS VARCHAR)
                 IS NOT DISTINCT FROM m.ipc_main_group
            WHERE m.ipc_subclass IS NOT NULL;

            CREATE TABLE grant_subclass_counts AS
            SELECT
                patent_id,
                count(*)::BIGINT AS valid_subclass_count
            FROM grant_subclasses
            GROUP BY patent_id;

            CREATE TABLE application_subclasses AS
            SELECT DISTINCT
                g.application_id,
                a.filing_date,
                s.ipc_subclass
            FROM eligible_application_grants g
            INNER JOIN eligible_applications a USING (application_id)
            INNER JOIN grant_subclasses s USING (patent_id);

            CREATE TABLE eligible_application_subclass_counts AS
            SELECT
                a.application_id,
                count(DISTINCT s.ipc_subclass)::BIGINT AS valid_subclass_count,
                count(DISTINCT g.patent_id) FILTER (
                    WHERE s.ipc_subclass IS NOT NULL
                )::BIGINT AS valid_ipc_grant_count
            FROM eligible_applications a
            INNER JOIN eligible_application_grants g USING (application_id)
            LEFT JOIN grant_subclasses s USING (patent_id)
            GROUP BY a.application_id;

            CREATE TABLE no_pair_applications AS
            SELECT
                a.application_id,
                a.filing_date_cardinality,
                a.filing_date_missing_count,
                a.filing_date,
                a.retained_grant_count,
                a.representative_patent_id,
                a.representative_patent_date,
                a.representative_patent_title,
                'NO_PAIR_AFTER_IPC4_DEDUP' AS disposition,
                list_filter([
                    CASE
                        WHEN coalesce(c.valid_subclass_count, 0) = 0
                        THEN 'NO_VALID_IPC_SUBCLASS'
                        WHEN c.valid_subclass_count = 1
                        THEN 'FEWER_THAN_TWO_VALID_IPC_SUBCLASSES'
                    END,
                    CASE
                        WHEN coalesce(c.valid_ipc_grant_count, 0)
                           < a.retained_grant_count
                        THEN 'RETAINED_GRANT_WITHOUT_VALID_IPC_SUBCLASS'
                    END
                ], item -> item IS NOT NULL) AS hold_reasons
            FROM eligible_applications a
            LEFT JOIN eligible_application_subclass_counts c USING (application_id)
            WHERE coalesce(c.valid_subclass_count, 0) < 2;

            CREATE TABLE coverage_limit_applications AS
            SELECT
                a.application_id,
                a.filing_date_cardinality,
                a.filing_date_missing_count,
                a.filing_date,
                a.retained_grant_count,
                a.representative_patent_id,
                a.representative_patent_date,
                a.representative_patent_title,
                'IPC_COVERAGE_LIMIT' AS disposition,
                ['RETAINED_GRANT_WITHOUT_VALID_IPC_SUBCLASS'] AS hold_reasons
            FROM eligible_applications a
            INNER JOIN eligible_application_subclass_counts c USING (application_id)
            WHERE c.valid_subclass_count >= 2
              AND c.valid_ipc_grant_count < a.retained_grant_count;

            CREATE TABLE application_holds AS
            SELECT * FROM application_metadata_holds
            UNION ALL
            SELECT * FROM no_pair_applications
            UNION ALL
            SELECT * FROM coverage_limit_applications;

            CREATE TABLE capacity_preflight AS
            SELECT
                count(*)::BIGINT AS eligible_application_count,
                count(*) FILTER (
                    WHERE valid_subclass_count > 0
                )::BIGINT AS applications_with_valid_ipc,
                coalesce(sum(valid_subclass_count), 0)::BIGINT
                    AS application_subclass_membership_count,
                coalesce(max(valid_subclass_count), 0)::BIGINT
                    AS max_subclasses_per_application,
                coalesce(
                    quantile_cont(valid_subclass_count, 0.50),
                    0
                )::DOUBLE AS p50_subclasses_per_application,
                coalesce(
                    quantile_cont(valid_subclass_count, 0.90),
                    0
                )::DOUBLE AS p90_subclasses_per_application,
                coalesce(
                    quantile_cont(valid_subclass_count, 0.99),
                    0
                )::DOUBLE AS p99_subclasses_per_application,
                coalesce(
                    quantile_cont(valid_subclass_count, 0.999),
                    0
                )::DOUBLE AS p999_subclasses_per_application,
                coalesce(
                    sum(
                        valid_subclass_count
                        * (valid_subclass_count - 1)
                        / 2
                    ),
                    0
                )::BIGINT AS estimated_pair_membership_count,
                (
                    SELECT count(*)::BIGINT FROM grant_subclass_counts
                ) AS grants_with_valid_ipc,
                (
                    SELECT coalesce(sum(valid_subclass_count), 0)::BIGINT
                    FROM grant_subclass_counts
                ) AS grant_subclass_membership_count,
                (
                    SELECT coalesce(max(valid_subclass_count), 0)::BIGINT
                    FROM grant_subclass_counts
                ) AS max_subclasses_per_grant,
                (
                    SELECT coalesce(
                        quantile_cont(valid_subclass_count, 0.99), 0
                    )::DOUBLE
                    FROM grant_subclass_counts
                ) AS p99_subclasses_per_grant,
                (
                    SELECT coalesce(
                        sum(
                            valid_subclass_count
                            * (valid_subclass_count - 1)
                            / 2
                        ),
                        0
                    )::BIGINT
                    FROM grant_subclass_counts
                ) AS estimated_grant_pair_membership_count,
                count(*) FILTER (
                    WHERE valid_subclass_count < 2
                )::BIGINT AS no_pair_application_count,
                {max_subclasses_per_application}::BIGINT
                    AS max_subclasses_per_application_limit,
                {max_estimated_pair_memberships}::BIGINT
                    AS max_estimated_pair_memberships_limit,
                {max_estimated_grant_pair_memberships}::BIGINT
                    AS max_estimated_grant_pair_memberships_limit,
                {duckdb_threads}::BIGINT AS duckdb_threads,
                '{_sql_string(duckdb_memory_limit)}'::VARCHAR
                    AS duckdb_memory_limit,
                '{_sql_string(max_temp_directory_size)}'::VARCHAR
                    AS max_temp_directory_size,
                {available_disk_bytes_at_start}::BIGINT
                    AS available_disk_bytes_at_start,
                CASE
                    WHEN coalesce(max(valid_subclass_count), 0)
                           <= {max_subclasses_per_application}
                     AND coalesce(
                            sum(
                                valid_subclass_count
                                * (valid_subclass_count - 1)
                                / 2
                            ),
                            0
                         ) <= {max_estimated_pair_memberships}
                     AND (
                            SELECT coalesce(
                                sum(
                                    valid_subclass_count
                                    * (valid_subclass_count - 1)
                                    / 2
                                ),
                                0
                            )
                            FROM grant_subclass_counts
                         ) <= {max_estimated_grant_pair_memberships}
                     AND {available_disk_bytes_at_start}
                           >= {max_temp_directory_size_bytes}
                    THEN 'PASS'
                    ELSE 'FAIL'
                END AS capacity_status
            FROM eligible_application_subclass_counts;
            """
        )

        capacity_columns = [
            description[0]
            for description in connection.execute(
                "SELECT * FROM capacity_preflight LIMIT 0"
            ).description
        ]
        capacity_row = connection.execute(
            "SELECT * FROM capacity_preflight"
        ).fetchone()
        if capacity_row is None:
            raise RuntimeError("capacity preflight did not produce one row")
        capacity_metrics = dict(zip(capacity_columns, capacity_row, strict=True))
        if capacity_metrics["capacity_status"] != "PASS":
            raise ValueError(
                "capacity preflight failed: observed max subclasses "
                f"{capacity_metrics['max_subclasses_per_application']} "
                "against limit "
                f"{capacity_metrics['max_subclasses_per_application_limit']}; "
                "estimated pair memberships "
                f"{capacity_metrics['estimated_pair_membership_count']} "
                "against limit "
                f"{capacity_metrics['max_estimated_pair_memberships_limit']}; "
                "estimated grant-pair memberships "
                f"{capacity_metrics['estimated_grant_pair_membership_count']} "
                "against limit "
                f"{capacity_metrics['max_estimated_grant_pair_memberships_limit']}"
            )
        capacity_output = _rows_table(
            [capacity_metrics], CAPACITY_PREFLIGHT_SCHEMA
        )
        connection.register("capacity_preflight_output", capacity_output)
        _copy_no_replace(
            connection,
            "SELECT * FROM capacity_preflight_output",
            staging / "capacity-preflight.parquet",
        )

        connection.execute(
            """
            CREATE TABLE application_pairs AS
            SELECT
                left_code.application_id,
                left_code.filing_date,
                left_code.ipc_subclass AS code_a,
                right_code.ipc_subclass AS code_b
            FROM application_subclasses left_code
            INNER JOIN application_subclasses right_code
              ON left_code.application_id = right_code.application_id
             AND left_code.ipc_subclass < right_code.ipc_subclass;

            CREATE TABLE grant_pairs AS
            SELECT DISTINCT
                left_code.patent_id,
                left_code.ipc_subclass AS code_a,
                right_code.ipc_subclass AS code_b
            FROM grant_subclasses left_code
            INNER JOIN grant_subclasses right_code
              ON left_code.patent_id = right_code.patent_id
             AND left_code.ipc_subclass < right_code.ipc_subclass;

            CREATE TABLE same_grant_support AS
            SELECT
                g.application_id,
                p.code_a,
                p.code_b,
                count(DISTINCT p.patent_id)::BIGINT
                    AS same_grant_support_document_count,
                first(CAST(p.patent_id AS VARCHAR)
                      ORDER BY g.patent_date NULLS LAST, p.patent_id)
                    AS support_patent_id
            FROM grant_pairs p
            INNER JOIN eligible_application_grants g USING (patent_id)
            GROUP BY g.application_id, p.code_a, p.code_b;

            CREATE TABLE pair_memberships AS
            SELECT
                p.code_a,
                p.code_b,
                p.application_id,
                p.filing_date,
                coalesce(s.same_grant_support_document_count, 0)::BIGINT
                    AS same_grant_support_document_count,
                s.support_patent_id,
                CASE
                    WHEN s.application_id IS NOT NULL THEN 'SAME_GRANT'
                    ELSE 'CROSS_GRANT_UNION_ONLY'
                END AS support_mode
            FROM application_pairs p
            LEFT JOIN same_grant_support s
              ON p.application_id = s.application_id
             AND p.code_a = s.code_a
             AND p.code_b = s.code_b;

            CREATE TABLE pair_rollup AS
            WITH origins AS (
                SELECT code_a, code_b, min(filing_date) AS origin_date
                FROM pair_memberships
                GROUP BY code_a, code_b
            )
            SELECT
                m.code_a,
                m.code_b,
                o.origin_date,
                count(*)::BIGINT AS application_count,
                count(*) FILTER (WHERE m.filing_date = o.origin_date)::BIGINT
                    AS origin_application_count,
                count(*) FILTER (WHERE m.filing_date > o.origin_date)::BIGINT
                    AS follow_on_application_count,
                count(*) FILTER (
                    WHERE m.filing_date >= DATE '{recent_start}'
                      AND m.filing_date <= DATE '{recent_end}'
                )::BIGINT AS recent_application_count,
                count(*) FILTER (WHERE m.support_mode = 'SAME_GRANT')::BIGINT
                    AS same_grant_support_application_count,
                count(*) FILTER (
                    WHERE m.support_mode = 'CROSS_GRANT_UNION_ONLY'
                )::BIGINT AS cross_grant_union_only_application_count
            FROM pair_memberships m
            INNER JOIN origins o USING (code_a, code_b)
            GROUP BY m.code_a, m.code_b, o.origin_date;

            CREATE TABLE component_daily AS
            SELECT
                ipc_subclass AS component_code,
                filing_date,
                count(*)::BIGINT AS daily_application_count
            FROM application_subclasses
            GROUP BY ipc_subclass, filing_date;

            CREATE TABLE component_stats AS
            SELECT
                component_code,
                min(filing_date) AS first_observed_date
            FROM component_daily
            GROUP BY component_code;

            CREATE TABLE component_history_curve AS
            SELECT
                component_code,
                filing_date,
                sum(daily_application_count) OVER (
                    PARTITION BY component_code
                    ORDER BY filing_date
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                )::BIGINT AS cumulative_application_count
            FROM component_daily;

            CREATE TABLE pair_components AS
            SELECT code_a, code_b, origin_date, 'A' AS side, code_a AS component_code
            FROM pair_rollup
            UNION ALL
            SELECT code_a, code_b, origin_date, 'B' AS side, code_b AS component_code
            FROM pair_rollup;

            CREATE TABLE pair_component_history AS
            SELECT
                p.code_a,
                p.code_b,
                p.side,
                s.first_observed_date,
                coalesce(h.cumulative_application_count, 0)::BIGINT
                    AS prior_application_count
            FROM pair_components p
            INNER JOIN component_stats s USING (component_code)
            ASOF LEFT JOIN component_history_curve h
              ON p.component_code = h.component_code
             AND p.origin_date > h.filing_date;

            CREATE TABLE pair_history AS
            SELECT
                code_a,
                code_b,
                max(first_observed_date) FILTER (WHERE side = 'A')
                    AS code_a_first_observed_date,
                max(first_observed_date) FILTER (WHERE side = 'B')
                    AS code_b_first_observed_date,
                max(prior_application_count) FILTER (WHERE side = 'A')::BIGINT
                    AS code_a_prior_application_count,
                max(prior_application_count) FILTER (WHERE side = 'B')::BIGINT
                    AS code_b_prior_application_count
            FROM pair_component_history
            GROUP BY code_a, code_b;

            CREATE TABLE pair_stats AS
            SELECT
                r.code_a,
                r.code_b,
                r.origin_date,
                r.application_count,
                r.origin_application_count,
                r.follow_on_application_count,
                r.recent_application_count,
                h.code_a_first_observed_date,
                h.code_b_first_observed_date,
                h.code_a_prior_application_count,
                h.code_b_prior_application_count,
                r.same_grant_support_application_count,
                r.cross_grant_union_only_application_count
            FROM pair_rollup r
            LEFT JOIN pair_history h USING (code_a, code_b);
            """.format(
                recent_start=thresholds.recent_member_start.isoformat(),
                recent_end=thresholds.recent_member_end.isoformat(),
            )
        )

        conservation_failures = connection.execute(
            """
            SELECT count(*)
            FROM pair_stats
            WHERE code_a >= code_b
               OR application_count <= 0
               OR origin_application_count + follow_on_application_count
                    <> application_count
               OR recent_application_count > application_count
               OR same_grant_support_application_count
                    + cross_grant_union_only_application_count
                    <> application_count
            """
        ).fetchone()[0]
        duplicate_memberships = connection.execute(
            """
            SELECT count(*) - count(DISTINCT (code_a, code_b, application_id))
            FROM pair_memberships
            """
        ).fetchone()[0]
        (
            pair_rollup_count,
            pair_stats_count,
            pair_membership_count,
            grant_pair_membership_count,
            history_null_count,
            no_pair_count,
        ) = connection.execute(
            """
            SELECT
                (SELECT count(*) FROM pair_rollup)::BIGINT,
                (SELECT count(*) FROM pair_stats)::BIGINT,
                (SELECT count(*) FROM pair_memberships)::BIGINT,
                (SELECT count(*) FROM grant_pairs)::BIGINT,
                (
                    SELECT count(*)
                    FROM pair_stats
                    WHERE code_a_first_observed_date IS NULL
                       OR code_b_first_observed_date IS NULL
                       OR code_a_prior_application_count IS NULL
                       OR code_b_prior_application_count IS NULL
                )::BIGINT,
                (SELECT count(*) FROM no_pair_applications)::BIGINT
            """
        ).fetchone()
        capacity_conservation_failed = (
            pair_rollup_count != pair_stats_count
            or pair_membership_count
            != int(capacity_metrics["estimated_pair_membership_count"])
            or grant_pair_membership_count
            != int(
                capacity_metrics["estimated_grant_pair_membership_count"]
            )
            or history_null_count != 0
            or no_pair_count
            != int(capacity_metrics["no_pair_application_count"])
        )
        if (
            conservation_failures
            or duplicate_memberships
            or capacity_conservation_failed
        ):
            raise RuntimeError("IPC4 application-pair membership conservation failed")

        pair_columns = [
            description[0]
            for description in connection.execute(
                "SELECT * FROM pair_stats LIMIT 0"
            ).description
        ]
        pair_rows = [
            dict(zip(pair_columns, row, strict=True))
            for row in connection.execute(
                "SELECT * FROM pair_stats ORDER BY code_a, code_b"
            ).fetchall()
        ]
        for row in pair_rows:
            evidence = IPC4PairEvidence(**row)
            decision = evaluate_pair(evidence, thresholds)
            decision_values = asdict(decision)
            decision_values["reason_codes"] = list(decision.reason_codes)
            decision_values["support_reason_codes"] = list(
                decision.support_reason_codes
            )
            ledger_rows.append({**row, **decision_values})

        pair_stats_table = _rows_table(pair_rows, PAIR_STATS_SCHEMA)
        pair_ledger_table = _rows_table(ledger_rows, PAIR_LEDGER_SCHEMA)
        connection.register("pair_stats_output", pair_stats_table)
        connection.register("pair_ledger_output", pair_ledger_table)
        connection.execute(
            """
            CREATE TABLE pair_ledger AS SELECT * FROM pair_ledger_output;

            CREATE TABLE selected_pairs AS
            SELECT *
            FROM pair_ledger
            WHERE pair_status IN (
                'IPC4_TRAJECTORY_CANDIDATE_A',
                'IPC4_TRAJECTORY_CANDIDATE_B',
                'IPC4_TRAJECTORY_WATCHLIST'
            );

            CREATE TABLE trajectory_pairs AS
            SELECT *
            FROM pair_ledger
            WHERE pair_status IN (
                'IPC4_TRAJECTORY_CANDIDATE_A',
                'IPC4_TRAJECTORY_CANDIDATE_B',
                'IPC4_TRAJECTORY_WATCHLIST',
                'EARLY_LARGE_TRAJECTORY_REFERENCE'
            );

            CREATE TABLE trajectory_members AS
            SELECT
                m.*,
                p.pair_status,
                p.scale_tier,
                p.origin_date
            FROM pair_memberships m
            INNER JOIN trajectory_pairs p USING (code_a, code_b);

            CREATE TABLE annual_trajectory AS
            WITH annual AS (
                SELECT
                    code_a,
                    code_b,
                    pair_status,
                    scale_tier,
                    extract(year FROM filing_date)::INTEGER AS filing_year,
                    count(*)::BIGINT AS application_count,
                    count(*) FILTER (WHERE support_mode = 'SAME_GRANT')::BIGINT
                        AS same_grant_support_application_count,
                    count(*) FILTER (
                        WHERE support_mode = 'CROSS_GRANT_UNION_ONLY'
                    )::BIGINT AS cross_grant_union_only_application_count
                FROM trajectory_members
                GROUP BY code_a, code_b, pair_status, scale_tier, filing_year
            )
            SELECT
                *,
                sum(application_count) OVER (
                    PARTITION BY code_a, code_b
                    ORDER BY filing_year
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                )::BIGINT AS cumulative_application_count,
                filing_year BETWEEN {recent_start_year} AND {recent_end_year}
                    AS primary_recent_cohort_year,
                filing_year > {recent_end_year} AS right_censored_year
            FROM annual;

            CREATE TABLE peak_follow_on_year AS
            SELECT code_a, code_b, filing_year AS peak_follow_on_year
            FROM (
                SELECT
                    f.code_a,
                    f.code_b,
                    f.filing_year,
                    row_number() OVER (
                        PARTITION BY f.code_a, f.code_b
                        ORDER BY f.application_count DESC, f.filing_year ASC
                    ) AS peak_rank
                FROM (
                    SELECT
                        code_a,
                        code_b,
                        extract(year FROM filing_date)::INTEGER AS filing_year,
                        count(*)::BIGINT AS application_count
                    FROM trajectory_members
                    WHERE filing_date > origin_date
                    GROUP BY code_a, code_b, filing_year
                ) f
            ) ranked
            WHERE peak_rank = 1;
            """.format(
                recent_start_year=thresholds.recent_member_start.year,
                recent_end_year=thresholds.recent_member_end.year,
            )
        )

        sample_seed = _sql_string(SEMANTIC_SAMPLE_SEED)
        connection.execute(
            f"""
            CREATE TABLE semantic_initial_candidates AS
            SELECT t.*, 'ORIGIN' AS stratum
            FROM trajectory_members t
            WHERE t.filing_date = t.origin_date
            UNION ALL
            SELECT t.*, 'PEAK_FOLLOW_ON_YEAR' AS stratum
            FROM trajectory_members t
            INNER JOIN peak_follow_on_year p USING (code_a, code_b)
            WHERE t.filing_date > t.origin_date
              AND extract(year FROM t.filing_date) = p.peak_follow_on_year;

            CREATE TABLE semantic_initial_ranked AS
            SELECT
                *,
                sha256(
                    '{sample_seed}' || '|' || code_a || '×' || code_b || '|'
                    || stratum || '|' || application_id
                ) AS sample_digest,
                row_number() OVER (
                    PARTITION BY code_a, code_b, stratum
                    ORDER BY
                        sha256(
                            '{sample_seed}' || '|' || code_a || '×' || code_b
                            || '|' || stratum || '|' || application_id
                        ),
                        application_id
                )::BIGINT AS sample_rank,
                count(*) OVER (
                    PARTITION BY code_a, code_b, stratum
                )::BIGINT AS stratum_population_count
            FROM semantic_initial_candidates;

            CREATE TABLE semantic_initial_sample AS
            SELECT *
            FROM semantic_initial_ranked
            WHERE sample_rank <= {semantic_sample_per_stratum};

            CREATE TABLE semantic_recent_candidates AS
            SELECT t.*, 'RECENT' AS stratum
            FROM trajectory_members t
            LEFT JOIN semantic_initial_sample selected
              ON t.code_a = selected.code_a
             AND t.code_b = selected.code_b
             AND t.application_id = selected.application_id
            WHERE t.filing_date >= DATE '{thresholds.recent_member_start.isoformat()}'
              AND t.filing_date <= DATE '{thresholds.recent_member_end.isoformat()}'
              AND selected.application_id IS NULL;

            CREATE TABLE semantic_recent_ranked AS
            SELECT
                *,
                sha256(
                    '{sample_seed}' || '|' || code_a || '×' || code_b || '|'
                    || stratum || '|' || application_id
                ) AS sample_digest,
                row_number() OVER (
                    PARTITION BY code_a, code_b, stratum
                    ORDER BY
                        sha256(
                            '{sample_seed}' || '|' || code_a || '×' || code_b
                            || '|' || stratum || '|' || application_id
                        ),
                        application_id
                )::BIGINT AS sample_rank,
                count(*) OVER (
                    PARTITION BY code_a, code_b, stratum
                )::BIGINT AS stratum_population_count
            FROM semantic_recent_candidates;

            CREATE TABLE semantic_sample_rows AS
            SELECT * FROM semantic_initial_sample
            UNION ALL
            SELECT * FROM semantic_recent_ranked
            WHERE sample_rank <= {semantic_sample_per_stratum};
            """
        )

        _copy_no_replace(
            connection,
            "SELECT * FROM pair_stats_output ORDER BY code_a, code_b",
            staging / "pair-stats.parquet",
        )
        _copy_no_replace(
            connection,
            "SELECT * FROM pair_ledger ORDER BY code_a, code_b",
            staging / "pair-gate-ledger.parquet",
        )
        _copy_no_replace(
            connection,
            """
            SELECT * FROM annual_trajectory
            ORDER BY code_a, code_b, filing_year
            """,
            staging / "annual-trajectory.parquet",
        )
        for status, filename in (
            ("IPC4_TRAJECTORY_CANDIDATE_A", "selected-pairs-a.parquet"),
            ("IPC4_TRAJECTORY_CANDIDATE_B", "selected-pairs-b.parquet"),
            ("IPC4_TRAJECTORY_WATCHLIST", "selected-pairs-watchlist.parquet"),
            (EARLY_REFERENCE_STATUS, "early-large-trajectory-reference.parquet"),
        ):
            _copy_no_replace(
                connection,
                "SELECT * FROM pair_ledger "
                f"WHERE pair_status = '{_sql_string(status)}' "
                "ORDER BY code_a, code_b",
                staging / filename,
            )
        _copy_no_replace(
            connection,
            f"""
            SELECT
                m.code_a,
                m.code_b,
                p.pair_status,
                p.scale_tier,
                m.application_id,
                m.filing_date,
                extract(year FROM m.filing_date)::INTEGER AS filing_year,
                m.support_mode,
                a.retained_grant_count,
                a.representative_patent_id,
                a.representative_patent_date,
                a.representative_patent_title,
                m.same_grant_support_document_count,
                m.support_patent_id,
                CASE
                    WHEN m.filing_date = p.origin_date THEN 'ORIGIN'
                    ELSE 'FOLLOW_ON'
                END AS member_role,
                CASE
                    WHEN m.filing_date >= DATE '{thresholds.recent_member_start.isoformat()}'
                     AND m.filing_date <= DATE '{thresholds.recent_member_end.isoformat()}'
                    THEN 'PRIMARY_RECENT_COHORT'
                    WHEN m.filing_date > DATE '{thresholds.recent_member_end.isoformat()}'
                    THEN 'RIGHT_CENSORED_AFTER_RECENT_COHORT'
                    ELSE 'PRE_RECENT_COHORT'
                END AS member_recency_bucket
            FROM pair_memberships m
            INNER JOIN selected_pairs p USING (code_a, code_b)
            INNER JOIN eligible_applications a USING (application_id)
            """,
            staging / "application-members.parquet",
        )
        _copy_no_replace(
            connection,
            """
            SELECT
                code_a,
                code_b,
                pair_status,
                application_count,
                same_grant_support_application_count,
                cross_grant_union_only_application_count,
                same_grant_support_share,
                cross_grant_union_only_application_count::DOUBLE
                    / application_count AS cross_grant_union_only_share,
                support_audit_status,
                support_reason_codes
            FROM trajectory_pairs
            ORDER BY code_a, code_b
            """,
            staging / "pair-support-audit.parquet",
        )
        _copy_no_replace(
            connection,
            f"""
            SELECT
                s.code_a,
                s.code_b,
                s.pair_status,
                s.scale_tier,
                s.stratum,
                s.stratum AS sample_stratum,
                s.sample_rank,
                s.sample_digest,
                s.application_id,
                s.filing_date,
                s.support_mode,
                a.retained_grant_count,
                a.representative_patent_id,
                a.representative_patent_date,
                a.representative_patent_title,
                s.stratum_population_count,
                {semantic_sample_per_stratum}::BIGINT AS requested_sample_count,
                greatest(
                    {semantic_sample_per_stratum} - s.stratum_population_count,
                    0
                )::BIGINT AS stratum_shortage_count,
                NULL::VARCHAR AS human_review_label,
                NULL::VARCHAR AS human_review_rationale
            FROM semantic_sample_rows s
            INNER JOIN eligible_applications a USING (application_id)
            ORDER BY s.code_a, s.code_b,
                CASE s.stratum
                    WHEN 'ORIGIN' THEN 1
                    WHEN 'PEAK_FOLLOW_ON_YEAR' THEN 2
                    ELSE 3
                END,
                s.sample_rank
            """,
            staging / "semantic-review-sample.parquet",
        )
        _copy_no_replace(
            connection,
            "SELECT * FROM application_holds",
            staging / "application-holds.parquet",
        )
        _copy_no_replace(
            connection,
            "SELECT * FROM ipc_parse_holds",
            staging / "ipc-parse-holds.parquet",
        )

        summary_counts = {
            "pair_count": int(
                connection.execute("SELECT count(*) FROM pair_stats").fetchone()[0]
            ),
            "pair_membership_count": int(
                connection.execute("SELECT count(*) FROM pair_memberships").fetchone()[0]
            ),
            "held_application_count": int(
                connection.execute(
                    """
                    SELECT count(*) FROM application_holds
                    WHERE disposition = 'APPLICATION_HOLD'
                    """
                ).fetchone()[0]
            ),
            "no_pair_application_count": int(
                connection.execute(
                    """
                    SELECT count(*) FROM application_holds
                    WHERE disposition = 'NO_PAIR_AFTER_IPC4_DEDUP'
                    """
                ).fetchone()[0]
            ),
            "coverage_limit_application_count": int(
                connection.execute(
                    """
                    SELECT count(*) FROM application_holds
                    WHERE disposition = 'IPC_COVERAGE_LIMIT'
                    """
                ).fetchone()[0]
            ),
            "invalid_main_group_count": int(
                connection.execute("SELECT count(*) FROM ipc_parse_holds").fetchone()[0]
            ),
            "cross_grant_union_only_membership_count": int(
                connection.execute(
                    """
                    SELECT count(*) FROM pair_memberships
                    WHERE support_mode = 'CROSS_GRANT_UNION_ONLY'
                    """
                ).fetchone()[0]
            ),
            "selected_member_count": int(
                connection.execute(
                    """
                    SELECT count(*)
                    FROM pair_memberships m
                    INNER JOIN selected_pairs p USING (code_a, code_b)
                    """
                ).fetchone()[0]
            ),
            "selected_unique_application_count": int(
                connection.execute(
                    """
                    SELECT count(DISTINCT m.application_id)
                    FROM pair_memberships m
                    INNER JOIN selected_pairs p USING (code_a, code_b)
                    """
                ).fetchone()[0]
            ),
            "semantic_review_sample_count": int(
                connection.execute(
                    "SELECT count(*) FROM semantic_sample_rows"
                ).fetchone()[0]
            ),
        }
    finally:
        active_error = sys.exc_info()[0] is not None
        try:
            connection.close()
        except BaseException:
            _cleanup_staging(staging)
            raise
        if active_error:
            _cleanup_staging(staging)
        else:
            try:
                scratch.rmdir()
            except BaseException:
                _cleanup_staging(staging)
                raise

    try:
        _publish_staging(staging, output_root)
    finally:
        _cleanup_staging(staging)

    candidate_a_count = _count_status(
        ledger_rows, "IPC4_TRAJECTORY_CANDIDATE_A"
    )
    candidate_b_count = _count_status(
        ledger_rows, "IPC4_TRAJECTORY_CANDIDATE_B"
    )
    watchlist_count = _count_status(ledger_rows, "IPC4_TRAJECTORY_WATCHLIST")
    return IPC4RunSummary(
        run_status=(
            "IPC4_TARGET_POOLS_FOUND"
            if candidate_a_count or candidate_b_count
            else (
                "IPC4_WATCHLIST_ONLY_FOUND"
                if watchlist_count
                else "NO_IPC4_TARGET_POOL_PASSES"
            )
        ),
        pair_count=summary_counts["pair_count"],
        pair_membership_count=summary_counts["pair_membership_count"],
        eligible_application_count=int(
            capacity_metrics["eligible_application_count"]
        ),
        application_subclass_membership_count=int(
            capacity_metrics["application_subclass_membership_count"]
        ),
        max_subclasses_per_application=int(
            capacity_metrics["max_subclasses_per_application"]
        ),
        estimated_pair_membership_count=int(
            capacity_metrics["estimated_pair_membership_count"]
        ),
        estimated_grant_pair_membership_count=int(
            capacity_metrics["estimated_grant_pair_membership_count"]
        ),
        capacity_status=str(capacity_metrics["capacity_status"]),
        candidate_a_count=candidate_a_count,
        candidate_b_count=candidate_b_count,
        watchlist_count=watchlist_count,
        held_application_count=summary_counts["held_application_count"],
        no_pair_application_count=summary_counts[
            "no_pair_application_count"
        ],
        coverage_limit_application_count=summary_counts[
            "coverage_limit_application_count"
        ],
        invalid_main_group_count=summary_counts["invalid_main_group_count"],
        cross_grant_union_only_membership_count=summary_counts[
            "cross_grant_union_only_membership_count"
        ],
        selected_member_count=summary_counts["selected_member_count"],
        selected_unique_application_count=summary_counts[
            "selected_unique_application_count"
        ],
        early_reference_count=_count_status(ledger_rows, EARLY_REFERENCE_STATUS),
        component_history_hold_count=_count_status(
            ledger_rows, "IPC4_TRAJECTORY_COMPONENT_HISTORY_HOLD"
        ),
        member_recency_fail_count=_count_status(
            ledger_rows, "IPC4_TRAJECTORY_MEMBER_RECENCY_FAIL"
        ),
        right_censored_hold_count=_count_status(
            ledger_rows, "IPC4_TRAJECTORY_RIGHT_CENSORED_HOLD"
        ),
        scale_insufficient_count=_count_status(
            ledger_rows, "IPC4_TRAJECTORY_SCALE_INSUFFICIENT"
        ),
        semantic_review_sample_count=summary_counts[
            "semantic_review_sample_count"
        ],
    )
