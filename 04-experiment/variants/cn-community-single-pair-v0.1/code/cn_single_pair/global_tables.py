from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from uuid import uuid4

import duckdb


@dataclass(frozen=True)
class GlobalBuildResult:
    source_observation_count: int
    potential_grant_observation_count: int
    canonical_grant_count: int
    held_identity_group_count: int
    patent_ipc_count: int
    held_ipc_token_count: int
    invalid_citation_observation_count: int


def _sql_path(path: Path) -> str:
    return str(Path(path).resolve()).replace("'", "''")


def _parquet_literal(paths: tuple[Path, ...]) -> str:
    return "[" + ",".join(f"'{_sql_path(path)}'" for path in paths) + "]"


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


def build_global_tables(
    *, observation_paths: tuple[Path, ...], output_root: Path
) -> GlobalBuildResult:
    """Build unique invention-grant and grant-main-group Parquet tables."""

    if not observation_paths:
        raise ValueError("at least one observation Parquet is required")
    observations = tuple(Path(path).resolve(strict=True) for path in observation_paths)
    output_root = Path(output_root)
    outputs = {
        "grants": output_root / "canonical-grants.parquet",
        "clock": output_root / "patent-clock.parquet",
        "ipc": output_root / "patent-ipc.parquet",
        "conflicts": output_root / "identity-conflicts.parquet",
    }
    existing = [path for path in outputs.values() if path.exists()]
    if existing:
        raise FileExistsError(f"refusing to overwrite global outputs: {existing}")
    output_root.mkdir(parents=True, exist_ok=True)
    scratch = output_root / ".duckdb-tmp"
    scratch.mkdir(exist_ok=True)

    connection = duckdb.connect()
    try:
        connection.execute("SET threads = 6")
        connection.execute("SET memory_limit = '8GB'")
        connection.execute(f"SET temp_directory = '{_sql_path(scratch)}'")
        connection.execute("SET max_temp_directory_size = '80GB'")
        connection.execute("SET preserve_insertion_order = false")
        connection.execute(
            f"""
            CREATE VIEW source_observations AS
            SELECT * FROM read_parquet({_parquet_literal(observations)},
                                       union_by_name = true);

            CREATE VIEW normalized_observations AS
            SELECT
                source_record_id,
                upper(regexp_replace(trim(coalesce(patent_type, '')), '\\s+', '', 'g'))
                    AS patent_type_normalized,
                upper(regexp_replace(trim(coalesce(application_id, '')), '\\s+', '', 'g'))
                    AS application_id_normalized,
                try_cast(filing_date AS DATE) AS filing_date_value,
                upper(regexp_replace(trim(coalesce(publication_id, '')), '\\s+', '', 'g'))
                    AS publication_id_normalized,
                try_cast(publication_date AS DATE) AS publication_date_value,
                upper(regexp_replace(trim(coalesce(grant_publication_id, '')), '\\s+', '', 'g'))
                    AS patent_id,
                try_cast(grant_publication_date AS DATE) AS patent_date,
                ipc_symbols,
                primary_ipc_symbol,
                title,
                CASE
                    WHEN regexp_full_match(
                        trim(coalesce(forward_citation_count, '')),
                        '^[0-9]+([.]0+)?$'
                    )
                    THEN try_cast(trim(forward_citation_count) AS BIGINT)
                    ELSE NULL
                END AS forward_citation_count,
                forward_citation_count IS NOT NULL
                    AND trim(forward_citation_count) <> ''
                    AND NOT regexp_full_match(
                        trim(forward_citation_count), '^[0-9]+([.]0+)?$'
                    ) AS citation_value_invalid,
                CASE
                    WHEN upper(regexp_replace(trim(coalesce(publication_id, '')), '\\s+', '', 'g'))
                       = upper(regexp_replace(trim(coalesce(grant_publication_id, '')), '\\s+', '', 'g'))
                    THEN 0 ELSE 1
                END AS stage_priority
            FROM source_observations;

            CREATE VIEW potential_grant_observations AS
            SELECT * FROM normalized_observations
            WHERE regexp_full_match(patent_id, '^CN[0-9]+[BC][0-9]?$');

            CREATE TABLE grant_groups AS
            SELECT
                patent_id,
                count(*)::BIGINT AS source_row_count,
                count(DISTINCT application_id_normalized)
                    FILTER (WHERE application_id_normalized <> '')::BIGINT
                    AS application_id_cardinality,
                min(application_id_normalized)
                    FILTER (WHERE application_id_normalized <> '')
                    AS application_id,
                count(DISTINCT filing_date_value)
                    FILTER (WHERE filing_date_value IS NOT NULL)::BIGINT
                    AS filing_date_cardinality,
                min(filing_date_value) AS filing_date,
                count(DISTINCT patent_date)
                    FILTER (WHERE patent_date IS NOT NULL)::BIGINT
                    AS patent_date_cardinality,
                min(patent_date) AS patent_date,
                first(title ORDER BY stage_priority, length(coalesce(title, '')) DESC,
                      source_record_id) AS patent_title,
                max(forward_citation_count) AS forward_citation_count,
                min(stage_priority)::INTEGER AS best_stage_priority
            FROM potential_grant_observations
            GROUP BY patent_id;

            CREATE VIEW eligible_grants AS
            SELECT
                patent_id,
                application_id,
                filing_date,
                patent_date,
                patent_title,
                regexp_extract(patent_id, '([BC][0-9]?)$', 1) AS wipo_kind,
                forward_citation_count,
                source_row_count,
                best_stage_priority
            FROM grant_groups
            WHERE application_id_cardinality = 1
              AND filing_date_cardinality = 1
              AND patent_date_cardinality = 1
              AND filing_date IS NOT NULL
              AND patent_date IS NOT NULL
              AND filing_date <= patent_date;
            """
        )
        _copy_no_replace(connection, "SELECT * FROM eligible_grants", outputs["grants"])
        _copy_no_replace(
            connection,
            """
            SELECT patent_id, filing_date, patent_date, patent_title, wipo_kind,
                   forward_citation_count
            FROM eligible_grants
            """,
            outputs["clock"],
        )
        _copy_no_replace(
            connection,
            """
            SELECT * FROM grant_groups
            WHERE NOT (
                application_id_cardinality = 1
                AND filing_date_cardinality = 1
                AND patent_date_cardinality = 1
                AND filing_date IS NOT NULL
                AND patent_date IS NOT NULL
                AND filing_date <= patent_date
            )
            """,
            outputs["conflicts"],
        )
        connection.execute(
            f"""
            CREATE VIEW canonical_grants AS
            SELECT * FROM read_parquet('{_sql_path(outputs['grants'])}');

            CREATE TABLE ipc_tokens AS
            WITH selected AS (
                SELECT o.*
                FROM potential_grant_observations o
                INNER JOIN canonical_grants g USING (patent_id)
                WHERE o.stage_priority = g.best_stage_priority
                  AND o.ipc_symbols IS NOT NULL
                  AND trim(o.ipc_symbols) <> ''
            ), exploded AS (
                SELECT patent_id,
                       upper(regexp_replace(trim(token), '\\s+', '', 'g'))
                           AS token
                FROM selected,
                unnest(str_split(replace(ipc_symbols, '；', ';'), ';')) AS item(token)
            )
            SELECT *, regexp_full_match(
                token, '^[A-H][0-9]{{2}}[A-Z][0-9]+/[0-9]+$'
            ) AS is_valid
            FROM exploded
            WHERE token <> '';

            CREATE TABLE patent_ipc AS
            SELECT DISTINCT
                patent_id,
                regexp_extract(token, '^([A-H])', 1)
                || lpad(cast(try_cast(regexp_extract(
                    token, '^[A-H]([0-9]{{2}})', 1
                ) AS INTEGER) AS VARCHAR), 2, '0')
                || regexp_extract(token, '^[A-H][0-9]{{2}}([A-Z])', 1)
                || cast(try_cast(regexp_extract(
                    token, '^[A-H][0-9]{{2}}[A-Z]([0-9]+)/', 1
                ) AS BIGINT) AS VARCHAR) AS ipc_main_group,
                NULL::BOOLEAN AS has_inventive,
                NULL::BOOLEAN AS has_additional
            FROM ipc_tokens
            WHERE is_valid;
            """
        )
        _copy_no_replace(connection, "SELECT * FROM patent_ipc", outputs["ipc"])

        source_count = connection.execute(
            "SELECT count(*) FROM source_observations"
        ).fetchone()[0]
        potential_count = connection.execute(
            "SELECT count(*) FROM potential_grant_observations"
        ).fetchone()[0]
        canonical_count = connection.execute(
            "SELECT count(*) FROM eligible_grants"
        ).fetchone()[0]
        conflict_count = connection.execute(
            "SELECT count(*) FROM grant_groups"
        ).fetchone()[0] - canonical_count
        grouped_source_rows = connection.execute(
            "SELECT coalesce(sum(source_row_count), 0) FROM grant_groups"
        ).fetchone()[0]
        ipc_count = connection.execute("SELECT count(*) FROM patent_ipc").fetchone()[0]
        held_ipc = connection.execute(
            "SELECT count(*) FROM ipc_tokens WHERE NOT is_valid"
        ).fetchone()[0]
        invalid_citations = connection.execute(
            """
            SELECT count(*) FROM normalized_observations
            WHERE citation_value_invalid
            """
        ).fetchone()[0]
        duplicate_grants = connection.execute(
            """
            SELECT count(*) - count(DISTINCT patent_id) FROM eligible_grants
            """
        ).fetchone()[0]
        duplicate_ipc = connection.execute(
            """
            SELECT count(*) - count(DISTINCT (patent_id, ipc_main_group))
            FROM patent_ipc
            """
        ).fetchone()[0]
        if duplicate_grants or duplicate_ipc:
            raise RuntimeError("global unique-key validation failed")
        if grouped_source_rows != potential_count:
            raise RuntimeError("potential grant observation conservation failed")
    finally:
        connection.close()

    return GlobalBuildResult(
        source_observation_count=int(source_count),
        potential_grant_observation_count=int(potential_count),
        canonical_grant_count=int(canonical_count),
        held_identity_group_count=int(conflict_count),
        patent_ipc_count=int(ipc_count),
        held_ipc_token_count=int(held_ipc),
        invalid_citation_observation_count=int(invalid_citations),
    )
