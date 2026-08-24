"""DuckDB structural screen for the frozen 2020-2024 recency cohort."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path

import duckdb

from .config import RecencyConfig


@dataclass(frozen=True)
class StructuralBuildResult:
    invalid_clock_count: int
    prefilter_pair_count: int
    structural_pair_count: int
    primary_pair_count: int
    membership_count: int


def _sql_path(path: Path) -> str:
    return str(Path(path).resolve()).replace("'", "''")


def _publish_parquet_set(
    connection: duckdb.DuckDBPyConnection,
    queries_and_paths: tuple[tuple[str, Path], ...],
) -> None:
    temporary_paths: list[tuple[Path, Path]] = []
    published: list[tuple[Path, int, int]] = []
    try:
        for query, final_path in queries_and_paths:
            final_path = Path(final_path)
            if final_path.exists():
                raise FileExistsError(final_path)
            final_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = final_path.with_name(
                f".{final_path.name}.{uuid.uuid4().hex}.tmp"
            )
            connection.execute(
                f"COPY ({query}) TO '{_sql_path(temporary)}' "
                "(FORMAT PARQUET, COMPRESSION ZSTD)"
            )
            temporary_paths.append((temporary, final_path))
        for temporary, final_path in temporary_paths:
            source_stat = temporary.stat()
            os.link(temporary, final_path, follow_symlinks=False)
            published.append((final_path, source_stat.st_dev, source_stat.st_ino))
            temporary.unlink()
    except BaseException:
        for temporary, _ in temporary_paths:
            temporary.unlink(missing_ok=True)
        for path, expected_device, expected_inode in reversed(published):
            try:
                observed = path.stat()
                if (
                    observed.st_dev == expected_device
                    and observed.st_ino == expected_inode
                ):
                    path.unlink()
            except FileNotFoundError:
                pass
        raise


def build_structural_outputs(
    *,
    database_path: Path,
    pair_stats_path: Path,
    patent_clock_path: Path,
    patent_ipc_path: Path,
    pair_output_path: Path,
    membership_output_path: Path,
    config: RecencyConfig,
) -> StructuralBuildResult:
    """Rebuild shortlisted memberships and apply all frozen structural gates."""

    for output in (pair_output_path, membership_output_path):
        if Path(output).exists():
            raise FileExistsError(output)
    database = Path(database_path)
    database.parent.mkdir(parents=True, exist_ok=True)
    snapshot = config.snapshot_date.isoformat()
    origin_start = config.origin_start.isoformat()
    origin_end = config.origin_end.isoformat()
    recent_start = config.recent_grant_start.isoformat()
    recent_end = config.recent_grant_end.isoformat()

    connection = duckdb.connect(str(database))
    try:
        connection.execute(
            f"""
            CREATE OR REPLACE VIEW source_pair_stats AS
            SELECT * FROM read_parquet('{_sql_path(pair_stats_path)}');

            CREATE OR REPLACE VIEW source_clock AS
            SELECT * FROM read_parquet('{_sql_path(patent_clock_path)}');

            CREATE OR REPLACE VIEW source_ipc AS
            SELECT * FROM read_parquet('{_sql_path(patent_ipc_path)}');

            CREATE OR REPLACE TABLE invalid_clock AS
            SELECT patent_id
            FROM source_clock
            WHERE filing_date IS NULL
               OR patent_date IS NULL
               OR filing_date > patent_date
               OR filing_date < DATE '1790-01-01'
               OR filing_date > DATE '{snapshot}'
               OR patent_date > DATE '{snapshot}';

            CREATE OR REPLACE TABLE valid_clock AS
            SELECT *
            FROM source_clock
            WHERE filing_date IS NOT NULL
              AND patent_date IS NOT NULL
              AND filing_date <= patent_date
              AND filing_date BETWEEN DATE '1790-01-01' AND DATE '{snapshot}'
              AND patent_date BETWEEN DATE '1790-01-01' AND DATE '{snapshot}';

            CREATE OR REPLACE TABLE invalid_clock_pairs AS
            SELECT DISTINCT
                left_ipc.ipc_main_group AS code_a,
                right_ipc.ipc_main_group AS code_b
            FROM invalid_clock AS invalid
            INNER JOIN source_ipc AS left_ipc USING (patent_id)
            INNER JOIN source_ipc AS right_ipc
                ON left_ipc.patent_id = right_ipc.patent_id
               AND left_ipc.ipc_main_group < right_ipc.ipc_main_group;

            CREATE OR REPLACE TABLE prefilter_pairs AS
            SELECT stats.*
            FROM source_pair_stats AS stats
            LEFT JOIN invalid_clock_pairs AS affected USING (code_a, code_b)
            WHERE stats.patent_count >= {config.retention_scale}
              AND (
                    stats.origin_date BETWEEN DATE '{origin_start}' AND DATE '{origin_end}'
                    OR affected.code_a IS NOT NULL
                  );

            CREATE OR REPLACE TABLE pair_members_raw AS
            SELECT DISTINCT
                pair.code_a,
                pair.code_b,
                left_ipc.patent_id,
                clock.filing_date,
                clock.patent_date,
                clock.patent_title,
                clock.wipo_kind,
                left_ipc.has_inventive AS code_a_has_inventive,
                left_ipc.has_additional AS code_a_has_non_inventive,
                right_ipc.has_inventive AS code_b_has_inventive,
                right_ipc.has_additional AS code_b_has_non_inventive
            FROM prefilter_pairs AS pair
            INNER JOIN source_ipc AS left_ipc
                ON pair.code_a = left_ipc.ipc_main_group
            INNER JOIN source_ipc AS right_ipc
                ON left_ipc.patent_id = right_ipc.patent_id
               AND pair.code_b = right_ipc.ipc_main_group
            INNER JOIN valid_clock AS clock
                ON left_ipc.patent_id = clock.patent_id;

            CREATE OR REPLACE TABLE rebuilt_pairs AS
            SELECT
                code_a,
                code_b,
                min(filing_date) AS origin_date,
                count(DISTINCT patent_id) AS patent_count
            FROM pair_members_raw
            GROUP BY code_a, code_b
            HAVING min(filing_date) BETWEEN DATE '{origin_start}' AND DATE '{origin_end}'
               AND count(DISTINCT patent_id) >= {config.retention_scale};

            CREATE OR REPLACE TABLE candidate_codes AS
            SELECT code_a AS ipc_main_group FROM rebuilt_pairs
            UNION
            SELECT code_b AS ipc_main_group FROM rebuilt_pairs;

            CREATE OR REPLACE TABLE component_events AS
            SELECT DISTINCT
                ipc.ipc_main_group,
                ipc.patent_id,
                clock.filing_date
            FROM candidate_codes AS candidate
            INNER JOIN source_ipc AS ipc USING (ipc_main_group)
            INNER JOIN valid_clock AS clock USING (patent_id);

            CREATE OR REPLACE TABLE pair_component_history AS
            SELECT
                pair.code_a,
                pair.code_b,
                pair.origin_date,
                pair.patent_count,
                min(event.filing_date) FILTER (
                    WHERE event.ipc_main_group = pair.code_a
                ) AS code_a_first_observed_date,
                min(event.filing_date) FILTER (
                    WHERE event.ipc_main_group = pair.code_b
                ) AS code_b_first_observed_date,
                count(DISTINCT event.patent_id) FILTER (
                    WHERE event.ipc_main_group = pair.code_a
                      AND event.filing_date < pair.origin_date
                ) AS code_a_prior_patent_count,
                count(DISTINCT event.patent_id) FILTER (
                    WHERE event.ipc_main_group = pair.code_b
                      AND event.filing_date < pair.origin_date
                ) AS code_b_prior_patent_count
            FROM rebuilt_pairs AS pair
            INNER JOIN component_events AS event
                ON event.ipc_main_group IN (pair.code_a, pair.code_b)
            GROUP BY pair.code_a, pair.code_b, pair.origin_date, pair.patent_count;

            CREATE OR REPLACE TABLE mature_pairs AS
            SELECT *
            FROM pair_component_history
            WHERE code_a_first_observed_date
                      + INTERVAL '{config.min_component_prior_years} years'
                      <= origin_date
              AND code_b_first_observed_date
                      + INTERVAL '{config.min_component_prior_years} years'
                      <= origin_date
              AND code_a_prior_patent_count >= {config.min_component_prior_patents}
              AND code_b_prior_patent_count >= {config.min_component_prior_patents};

            CREATE OR REPLACE TABLE membership_before_final AS
            SELECT
                member.*,
                pair.origin_date,
                member.filing_date = pair.origin_date AS is_origin_patent,
                member.patent_date BETWEEN DATE '{recent_start}' AND DATE '{recent_end}'
                    AS is_recent_member_grant,
                member.filing_date > pair.origin_date
                    AND member.patent_date BETWEEN DATE '{recent_start}' AND DATE '{recent_end}'
                    AS is_recent_follow_on_grant
            FROM pair_members_raw AS member
            INNER JOIN mature_pairs AS pair USING (code_a, code_b);

            CREATE OR REPLACE TABLE structural_pairs AS
            SELECT
                pair.code_a,
                pair.code_b,
                pair.origin_date,
                count(DISTINCT member.patent_id) AS patent_count,
                count(DISTINCT member.patent_id) FILTER (
                    WHERE member.is_origin_patent
                ) AS origin_patent_count,
                count(DISTINCT member.patent_id) FILTER (
                    WHERE member.filing_date > pair.origin_date
                ) AS follow_on_patent_count,
                pair.code_a_first_observed_date,
                pair.code_b_first_observed_date,
                pair.code_a_prior_patent_count,
                pair.code_b_prior_patent_count,
                count(DISTINCT member.patent_id) FILTER (
                    WHERE member.is_recent_member_grant
                ) AS recent_member_grant_count,
                count(DISTINCT member.patent_id) FILTER (
                    WHERE member.is_recent_follow_on_grant
                ) AS recent_follow_on_grant_count,
                count(DISTINCT member.patent_id) FILTER (
                    WHERE member.is_recent_member_grant
                )::DOUBLE / count(DISTINCT member.patent_id)
                    AS recent_member_grant_share,
                max(member.filing_date) AS last_filing_date,
                date_diff('day', max(member.filing_date), DATE '{snapshot}')
                    AS last_filing_lag_days,
                count(DISTINCT member.patent_id) FILTER (
                    WHERE member.is_origin_patent
                      AND member.code_a_has_inventive
                      AND member.code_b_has_inventive
                ) AS origin_joint_inventive_patent_count,
                count(DISTINCT member.patent_id) FILTER (
                    WHERE member.is_origin_patent
                      AND (member.code_a_has_inventive OR member.code_a_has_non_inventive)
                      AND (member.code_b_has_inventive OR member.code_b_has_non_inventive)
                ) AS origin_role_covered_patent_count,
                count(DISTINCT member.patent_id) >= 20 AS meets_scale_20,
                count(DISTINCT member.patent_id) >= {config.primary_scale}
                    AS meets_primary_scale_30,
                count(DISTINCT member.patent_id) >= 50 AS meets_scale_50,
                count(DISTINCT member.patent_id) >= 100 AS meets_scale_100
            FROM mature_pairs AS pair
            INNER JOIN membership_before_final AS member USING (code_a, code_b)
            GROUP BY ALL
            HAVING count(DISTINCT member.patent_id) FILTER (
                       WHERE member.filing_date > pair.origin_date
                   ) >= {config.min_follow_on}
               AND count(DISTINCT member.patent_id) FILTER (
                       WHERE member.is_recent_follow_on_grant
                   ) >= {config.min_recent_follow_on_grants};

            CREATE OR REPLACE TABLE structural_membership AS
            SELECT member.* EXCLUDE (origin_date)
            FROM membership_before_final AS member
            INNER JOIN structural_pairs AS pair USING (code_a, code_b);
            """
        )

        counts = connection.execute(
            """
            SELECT
                (SELECT count(*) FROM invalid_clock),
                (SELECT count(*) FROM prefilter_pairs),
                (SELECT count(*) FROM structural_pairs),
                (SELECT count(*) FROM structural_pairs WHERE meets_primary_scale_30),
                (SELECT count(*) FROM structural_membership)
            """
        ).fetchone()
        assert counts is not None
        _publish_parquet_set(
            connection,
            (
                (
                    (
                        "SELECT * FROM structural_pairs "
                        "ORDER BY origin_date DESC, code_a, code_b"
                    ),
                    Path(pair_output_path),
                ),
                (
                    (
                        "SELECT * FROM structural_membership "
                        "ORDER BY code_a, code_b, filing_date, patent_id"
                    ),
                    Path(membership_output_path),
                ),
            ),
        )
    finally:
        connection.close()

    return StructuralBuildResult(
        invalid_clock_count=int(counts[0]),
        prefilter_pair_count=int(counts[1]),
        structural_pair_count=int(counts[2]),
        primary_pair_count=int(counts[3]),
        membership_count=int(counts[4]),
    )


def validate_structural_outputs(
    *,
    database_path: Path,
    pair_stats_path: Path,
    patent_clock_path: Path,
    patent_ipc_path: Path,
    pair_output_path: Path,
    membership_output_path: Path,
    config: RecencyConfig,
) -> list[str]:
    """Recompute published structural evidence from upstream clock and IPC rows."""

    required = (
        pair_stats_path,
        patent_clock_path,
        patent_ipc_path,
        pair_output_path,
        membership_output_path,
    )
    if any(not Path(path).is_file() for path in required):
        return ["STRUCTURE_REQUIRED_INPUT_MISSING"]
    database = Path(database_path)
    database.parent.mkdir(parents=True, exist_ok=True)
    snapshot = config.snapshot_date.isoformat()
    recent_start = config.recent_grant_start.isoformat()
    recent_end = config.recent_grant_end.isoformat()
    origin_start = config.origin_start.isoformat()
    origin_end = config.origin_end.isoformat()
    issues: list[str] = []
    connection = duckdb.connect(str(database))
    try:
        connection.execute(
            f"""
            CREATE OR REPLACE VIEW validate_pairs AS
            SELECT * FROM read_parquet('{_sql_path(pair_output_path)}');
            CREATE OR REPLACE VIEW validate_membership AS
            SELECT * FROM read_parquet('{_sql_path(membership_output_path)}');
            CREATE OR REPLACE VIEW validate_clock_raw AS
            SELECT * FROM read_parquet('{_sql_path(patent_clock_path)}');
            CREATE OR REPLACE VIEW validate_ipc AS
            SELECT * FROM read_parquet('{_sql_path(patent_ipc_path)}');
            CREATE OR REPLACE VIEW validate_pair_stats AS
            SELECT * FROM read_parquet('{_sql_path(pair_stats_path)}');

            CREATE OR REPLACE TABLE validate_clock AS
            SELECT * FROM validate_clock_raw
            WHERE filing_date IS NOT NULL
              AND patent_date IS NOT NULL
              AND filing_date <= patent_date
              AND filing_date BETWEEN DATE '1790-01-01' AND DATE '{snapshot}'
              AND patent_date BETWEEN DATE '1790-01-01' AND DATE '{snapshot}';

            CREATE OR REPLACE TABLE expected_membership AS
            SELECT DISTINCT
                pair.code_a,
                pair.code_b,
                left_ipc.patent_id,
                clock.filing_date,
                clock.patent_date,
                clock.patent_title,
                clock.wipo_kind,
                left_ipc.has_inventive AS code_a_has_inventive,
                left_ipc.has_additional AS code_a_has_non_inventive,
                right_ipc.has_inventive AS code_b_has_inventive,
                right_ipc.has_additional AS code_b_has_non_inventive,
                clock.filing_date = pair.origin_date AS is_origin_patent,
                clock.patent_date BETWEEN DATE '{recent_start}' AND DATE '{recent_end}'
                    AS is_recent_member_grant,
                clock.filing_date > pair.origin_date
                    AND clock.patent_date BETWEEN DATE '{recent_start}' AND DATE '{recent_end}'
                    AS is_recent_follow_on_grant
            FROM validate_pairs AS pair
            INNER JOIN validate_ipc AS left_ipc
                ON pair.code_a = left_ipc.ipc_main_group
            INNER JOIN validate_ipc AS right_ipc
                ON left_ipc.patent_id = right_ipc.patent_id
               AND pair.code_b = right_ipc.ipc_main_group
            INNER JOIN validate_clock AS clock
                ON left_ipc.patent_id = clock.patent_id;

            CREATE OR REPLACE TABLE component_events_validation AS
            SELECT DISTINCT
                ipc.ipc_main_group,
                ipc.patent_id,
                clock.filing_date
            FROM validate_ipc AS ipc
            INNER JOIN validate_clock AS clock USING (patent_id)
            WHERE ipc.ipc_main_group IN (
                SELECT code_a FROM validate_pairs
                UNION
                SELECT code_b FROM validate_pairs
            );

            CREATE OR REPLACE TABLE expected_pair_metrics AS
            WITH aggregate AS (
                SELECT
                    pair.code_a,
                    pair.code_b,
                    min(member.filing_date) AS origin_date,
                    count(DISTINCT member.patent_id) AS patent_count,
                    count(DISTINCT member.patent_id) FILTER (
                        WHERE member.filing_date = pair.origin_date
                    ) AS origin_patent_count,
                    count(DISTINCT member.patent_id) FILTER (
                        WHERE member.filing_date > pair.origin_date
                    ) AS follow_on_patent_count,
                    count(DISTINCT member.patent_id) FILTER (
                        WHERE member.is_recent_member_grant
                    ) AS recent_member_grant_count,
                    count(DISTINCT member.patent_id) FILTER (
                        WHERE member.is_recent_follow_on_grant
                    ) AS recent_follow_on_grant_count,
                    count(DISTINCT member.patent_id) FILTER (
                        WHERE member.is_recent_member_grant
                    )::DOUBLE / count(DISTINCT member.patent_id)
                        AS recent_member_grant_share,
                    max(member.filing_date) AS last_filing_date,
                    date_diff('day', max(member.filing_date), DATE '{snapshot}')
                        AS last_filing_lag_days,
                    count(DISTINCT member.patent_id) FILTER (
                        WHERE member.filing_date = pair.origin_date
                          AND member.code_a_has_inventive
                          AND member.code_b_has_inventive
                    ) AS origin_joint_inventive_patent_count,
                    count(DISTINCT member.patent_id) FILTER (
                        WHERE member.filing_date = pair.origin_date
                          AND (member.code_a_has_inventive OR member.code_a_has_non_inventive)
                          AND (member.code_b_has_inventive OR member.code_b_has_non_inventive)
                    ) AS origin_role_covered_patent_count
                FROM validate_pairs AS pair
                INNER JOIN expected_membership AS member USING (code_a, code_b)
                GROUP BY pair.code_a, pair.code_b, pair.origin_date
            ), component AS (
                SELECT
                    pair.code_a,
                    pair.code_b,
                    min(event.filing_date) FILTER (
                        WHERE event.ipc_main_group = pair.code_a
                    ) AS code_a_first_observed_date,
                    min(event.filing_date) FILTER (
                        WHERE event.ipc_main_group = pair.code_b
                    ) AS code_b_first_observed_date,
                    count(DISTINCT event.patent_id) FILTER (
                        WHERE event.ipc_main_group = pair.code_a
                          AND event.filing_date < pair.origin_date
                    ) AS code_a_prior_patent_count,
                    count(DISTINCT event.patent_id) FILTER (
                        WHERE event.ipc_main_group = pair.code_b
                          AND event.filing_date < pair.origin_date
                    ) AS code_b_prior_patent_count
                FROM validate_pairs AS pair
                INNER JOIN component_events_validation AS event
                    ON event.ipc_main_group IN (pair.code_a, pair.code_b)
                GROUP BY pair.code_a, pair.code_b
            )
            SELECT
                aggregate.*,
                component.code_a_first_observed_date,
                component.code_b_first_observed_date,
                component.code_a_prior_patent_count,
                component.code_b_prior_patent_count
            FROM aggregate
            INNER JOIN component USING (code_a, code_b);
            """
        )
        pair_duplicates = connection.execute(
            """
            SELECT count(*) FROM (
                SELECT code_a, code_b FROM validate_pairs
                GROUP BY code_a, code_b HAVING count(*) <> 1
            )
            """
        ).fetchone()[0]
        if pair_duplicates:
            issues.append("STRUCTURE_PAIR_KEY_DUPLICATE")
        membership_duplicates = connection.execute(
            """
            SELECT count(*) FROM (
                SELECT code_a, code_b, patent_id FROM validate_membership
                GROUP BY code_a, code_b, patent_id HAVING count(*) <> 1
            )
            """
        ).fetchone()[0]
        if membership_duplicates:
            issues.append("STRUCTURE_MEMBERSHIP_KEY_DUPLICATE")
        bad_order = connection.execute(
            "SELECT count(*) FROM validate_pairs WHERE code_a >= code_b"
        ).fetchone()[0]
        if bad_order:
            issues.append("STRUCTURE_PAIR_CODE_ORDER_INVALID")

        membership_difference = connection.execute(
            """
            SELECT count(*) FROM (
                (SELECT * FROM validate_membership EXCEPT SELECT * FROM expected_membership)
                UNION ALL
                (SELECT * FROM expected_membership EXCEPT SELECT * FROM validate_membership)
            )
            """
        ).fetchone()[0]
        if membership_difference:
            issues.append("STRUCTURE_MEMBERSHIP_MISMATCH")

        metric_mismatches = connection.execute(
            f"""
            SELECT count(*)
            FROM validate_pairs AS reported
            FULL OUTER JOIN expected_pair_metrics AS expected USING (code_a, code_b)
            WHERE reported.code_a IS NULL OR expected.code_a IS NULL
               OR reported.origin_date IS DISTINCT FROM expected.origin_date
               OR reported.patent_count IS DISTINCT FROM expected.patent_count
               OR reported.origin_patent_count IS DISTINCT FROM expected.origin_patent_count
               OR reported.follow_on_patent_count IS DISTINCT FROM expected.follow_on_patent_count
               OR reported.code_a_first_observed_date IS DISTINCT FROM expected.code_a_first_observed_date
               OR reported.code_b_first_observed_date IS DISTINCT FROM expected.code_b_first_observed_date
               OR reported.code_a_prior_patent_count IS DISTINCT FROM expected.code_a_prior_patent_count
               OR reported.code_b_prior_patent_count IS DISTINCT FROM expected.code_b_prior_patent_count
               OR reported.recent_member_grant_count IS DISTINCT FROM expected.recent_member_grant_count
               OR reported.recent_follow_on_grant_count IS DISTINCT FROM expected.recent_follow_on_grant_count
               OR abs(reported.recent_member_grant_share - expected.recent_member_grant_share) > 1e-12
               OR reported.last_filing_date IS DISTINCT FROM expected.last_filing_date
               OR reported.last_filing_lag_days IS DISTINCT FROM expected.last_filing_lag_days
               OR reported.origin_joint_inventive_patent_count IS DISTINCT FROM expected.origin_joint_inventive_patent_count
               OR reported.origin_role_covered_patent_count IS DISTINCT FROM expected.origin_role_covered_patent_count
               OR reported.meets_scale_20 IS DISTINCT FROM (expected.patent_count >= 20)
               OR reported.meets_primary_scale_30 IS DISTINCT FROM (expected.patent_count >= {config.primary_scale})
               OR reported.meets_scale_50 IS DISTINCT FROM (expected.patent_count >= 50)
               OR reported.meets_scale_100 IS DISTINCT FROM (expected.patent_count >= 100)
            """
        ).fetchone()[0]
        if metric_mismatches:
            issues.append("STRUCTURE_PAIR_METRICS_MISMATCH")

        hard_gate_violations = connection.execute(
            f"""
            SELECT count(*) FROM validate_pairs
            WHERE origin_date NOT BETWEEN DATE '{origin_start}' AND DATE '{origin_end}'
               OR patent_count < {config.retention_scale}
               OR follow_on_patent_count < {config.min_follow_on}
               OR recent_follow_on_grant_count < {config.min_recent_follow_on_grants}
               OR code_a_first_observed_date
                      + INTERVAL '{config.min_component_prior_years} years' > origin_date
               OR code_b_first_observed_date
                      + INTERVAL '{config.min_component_prior_years} years' > origin_date
               OR code_a_prior_patent_count < {config.min_component_prior_patents}
               OR code_b_prior_patent_count < {config.min_component_prior_patents}
            """
        ).fetchone()[0]
        if hard_gate_violations:
            issues.append("STRUCTURE_HARD_GATE_VIOLATION")
    finally:
        connection.close()
    return issues
