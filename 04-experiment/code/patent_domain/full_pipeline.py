"""DuckDB-backed full-data preparation and screening pipeline."""

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import uuid4

import duckdb


@dataclass(frozen=True)
class PatentClockBuildResult:
    invalid_application_date_rows: int
    invalid_patent_date_rows: int
    missing_valid_filing_patents: int
    output_patent_count: int


@dataclass(frozen=True)
class PatentIPCBuildResult:
    universe_ipc_rows: int
    invalid_universe_ipc_rows: int
    duplicate_valid_rows_removed: int
    output_rows: int
    distinct_patent_count: int
    distinct_code_count: int


@dataclass(frozen=True)
class PairScreenResult:
    total_pair_count: int
    origin_scale_pair_count: int
    component_mature_pair_count: int
    final_candidate_pair_count: int
    candidate_membership_count: int


@dataclass(frozen=True)
class CitationMetricsBuildResult:
    raw_hit_rows: int
    distinct_hit_edges: int
    duplicate_hit_rows: int
    missing_citing_grant_edges: int
    nonpositive_time_edges: int
    after_window_edges: int
    eligible_member_rows: int
    pair_metric_rows: int


@dataclass(frozen=True)
class RankingResult:
    total_pair_count: int
    numeric_pass_count: int
    rejected_count: int
    not_evaluable_count: int


def _sql_path(path: Path) -> str:
    return str(Path(path).resolve()).replace("'", "''")


def _copy_parquet_set(
    con: duckdb.DuckDBPyConnection,
    outputs: tuple[tuple[str, Path], ...],
) -> None:
    """Stage a set of Parquet files before replacing any published output."""

    staged: list[tuple[Path, Path]] = []
    try:
        for select_sql, output_path in outputs:
            temporary_path = output_path.with_name(
                f".{output_path.name}.{uuid4().hex}.tmp"
            )
            con.execute(
                f"""
                COPY ({select_sql}) TO '{_sql_path(temporary_path)}'
                (FORMAT PARQUET, COMPRESSION ZSTD)
                """
            )
            staged.append((temporary_path, output_path))
        for temporary_path, output_path in staged:
            os.replace(temporary_path, output_path)
    except BaseException:
        for temporary_path, _ in staged:
            temporary_path.unlink(missing_ok=True)
        raise


def build_patent_clock(
    *,
    database_path: Path,
    patent_parquet: Path,
    application_parquet: Path,
    output_parquet: Path,
    earliest_date: date,
    snapshot_date: date,
    overwrite: bool = False,
) -> PatentClockBuildResult:
    """Build the authorized study universe without filing-date fallback."""

    database_path = Path(database_path)
    output_parquet = Path(output_parquet)
    if output_parquet.exists() and not overwrite:
        raise FileExistsError(output_parquet)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    output_parquet.parent.mkdir(parents=True, exist_ok=True)

    earliest = earliest_date.isoformat()
    snapshot = snapshot_date.isoformat()
    con = duckdb.connect(str(database_path))
    try:
        con.execute(
            f"""
            CREATE OR REPLACE VIEW source_patent AS
            SELECT * FROM read_parquet('{_sql_path(patent_parquet)}');

            CREATE OR REPLACE VIEW source_application AS
            SELECT * FROM read_parquet('{_sql_path(application_parquet)}');

            CREATE OR REPLACE TABLE application_events AS
            SELECT
                application_id,
                patent_id,
                CASE
                    WHEN try_cast(filing_date AS DATE)
                         BETWEEN DATE '{earliest}' AND DATE '{snapshot}'
                    THEN try_cast(filing_date AS DATE)
                    ELSE NULL
                END AS valid_filing_date
            FROM source_application;

            CREATE OR REPLACE TABLE application_clock AS
            SELECT patent_id, min(valid_filing_date) AS filing_date
            FROM application_events
            WHERE valid_filing_date IS NOT NULL
            GROUP BY patent_id;

            CREATE OR REPLACE TABLE eligible_grants AS
            SELECT
                patent_id,
                patent_title,
                wipo_kind,
                try_cast(patent_date AS DATE) AS patent_date
            FROM source_patent
            WHERE lower(patent_type) = 'utility'
              AND coalesce(withdrawn, 0) = 0
              AND try_cast(patent_date AS DATE)
                  BETWEEN DATE '{earliest}' AND DATE '{snapshot}';

            CREATE OR REPLACE TABLE patent_clock AS
            SELECT
                grant.patent_id,
                app.filing_date,
                grant.patent_date,
                grant.patent_title,
                grant.wipo_kind
            FROM eligible_grants AS grant
            INNER JOIN application_clock AS app USING (patent_id);
            """
        )

        invalid_application_dates = con.execute(
            "SELECT count(*) FROM application_events WHERE valid_filing_date IS NULL"
        ).fetchone()[0]
        invalid_patent_dates = con.execute(
            f"""
            SELECT count(*)
            FROM source_patent
            WHERE lower(patent_type) = 'utility'
              AND coalesce(withdrawn, 0) = 0
              AND NOT coalesce(
                  try_cast(patent_date AS DATE)
                      BETWEEN DATE '{earliest}' AND DATE '{snapshot}',
                  false
              )
            """
        ).fetchone()[0]
        missing_filing = con.execute(
            """
            SELECT count(*)
            FROM eligible_grants AS grant
            LEFT JOIN application_clock AS app USING (patent_id)
            WHERE app.filing_date IS NULL
            """
        ).fetchone()[0]
        output_count = con.execute("SELECT count(*) FROM patent_clock").fetchone()[0]

        _copy_parquet_set(
            con,
            (("SELECT * FROM patent_clock ORDER BY patent_id", output_parquet),),
        )
    finally:
        con.close()

    return PatentClockBuildResult(
        invalid_application_date_rows=int(invalid_application_dates),
        invalid_patent_date_rows=int(invalid_patent_dates),
        missing_valid_filing_patents=int(missing_filing),
        output_patent_count=int(output_count),
    )


def build_patent_ipc(
    *,
    database_path: Path,
    ipc_parquet: Path,
    patent_clock_parquet: Path,
    output_parquet: Path,
    overwrite: bool = False,
) -> PatentIPCBuildResult:
    """Canonicalize structured IPC main groups within the patent universe."""

    database_path = Path(database_path)
    output_parquet = Path(output_parquet)
    if output_parquet.exists() and not overwrite:
        raise FileExistsError(output_parquet)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    output_parquet.parent.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(database_path))
    try:
        con.execute(
            f"""
            CREATE OR REPLACE VIEW pipeline_patent_clock AS
            SELECT * FROM read_parquet('{_sql_path(patent_clock_parquet)}');

            CREATE OR REPLACE VIEW source_ipc_at_issue AS
            SELECT * FROM read_parquet('{_sql_path(ipc_parquet)}');

            CREATE OR REPLACE TABLE universe_ipc_validated AS
            SELECT
                source.*,
                regexp_full_match(trim(source.section), '[A-Ha-h]')
                AND regexp_full_match(trim(source.ipc_class), '[0-9]{{1,2}}')
                AND try_cast(source.ipc_class AS INTEGER) BETWEEN 1 AND 99
                AND regexp_full_match(trim(source.subclass), '[A-Za-z]')
                AND regexp_full_match(trim(source.main_group), '[0-9]+')
                AND try_cast(source.main_group AS BIGINT) > 0
                AS is_valid_ipc
            FROM source_ipc_at_issue AS source
            INNER JOIN pipeline_patent_clock AS clock USING (patent_id);

            CREATE OR REPLACE TABLE valid_ipc_rows AS
            SELECT
                patent_id,
                upper(trim(section))
                || lpad(cast(try_cast(ipc_class AS INTEGER) AS VARCHAR), 2, '0')
                || upper(trim(subclass))
                || cast(try_cast(main_group AS BIGINT) AS VARCHAR)
                AS ipc_main_group,
                upper(coalesce(trim(classification_value), '')) = 'I'
                AS is_inventive,
                upper(coalesce(trim(classification_value), '')) = 'N'
                AS is_additional
            FROM universe_ipc_validated
            WHERE is_valid_ipc;

            CREATE OR REPLACE TABLE patent_ipc AS
            SELECT
                patent_id,
                ipc_main_group,
                bool_or(is_inventive) AS has_inventive,
                bool_or(is_additional) AS has_additional
            FROM valid_ipc_rows
            GROUP BY patent_id, ipc_main_group;
            """
        )

        universe_rows = con.execute(
            "SELECT count(*) FROM universe_ipc_validated"
        ).fetchone()[0]
        invalid_rows = con.execute(
            """
            SELECT count(*) FROM universe_ipc_validated
            WHERE NOT coalesce(is_valid_ipc, false)
            """
        ).fetchone()[0]
        valid_rows = con.execute("SELECT count(*) FROM valid_ipc_rows").fetchone()[0]
        output_rows, patent_count, code_count = con.execute(
            """
            SELECT
                count(*),
                count(DISTINCT patent_id),
                count(DISTINCT ipc_main_group)
            FROM patent_ipc
            """
        ).fetchone()

        _copy_parquet_set(
            con,
            ((
                "SELECT * FROM patent_ipc ORDER BY patent_id, ipc_main_group",
                output_parquet,
            ),),
        )
    finally:
        con.close()

    return PatentIPCBuildResult(
        universe_ipc_rows=int(universe_rows),
        invalid_universe_ipc_rows=int(invalid_rows),
        duplicate_valid_rows_removed=int(valid_rows - output_rows),
        output_rows=int(output_rows),
        distinct_patent_count=int(patent_count),
        distinct_code_count=int(code_count),
    )


def screen_pair_candidates(
    *,
    database_path: Path,
    patent_clock_parquet: Path,
    patent_ipc_parquet: Path,
    pair_stats_output: Path,
    candidate_pairs_output: Path,
    candidate_membership_output: Path,
    origin_start: date,
    origin_end: date,
    min_domain_patents: int,
    min_follow_on_patents: int,
    min_component_prior_years: int,
    min_component_prior_patents: int,
    overwrite: bool = False,
) -> PairScreenResult:
    """Enumerate all historical pairs, then apply origin/scale/maturity gates."""

    if origin_start > origin_end:
        raise ValueError("origin_start must not be after origin_end")
    numeric_thresholds = (
        min_domain_patents,
        min_follow_on_patents,
        min_component_prior_years,
        min_component_prior_patents,
    )
    if any(value < 0 for value in numeric_thresholds):
        raise ValueError("pair-screen thresholds must be non-negative")

    output_paths = tuple(
        Path(value)
        for value in (
            pair_stats_output,
            candidate_pairs_output,
            candidate_membership_output,
        )
    )
    for output_path in output_paths:
        if output_path.exists() and not overwrite:
            raise FileExistsError(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

    database_path = Path(database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    start = origin_start.isoformat()
    end = origin_end.isoformat()
    years = int(min_component_prior_years)

    con = duckdb.connect(str(database_path))
    try:
        con.execute(
            f"""
            CREATE OR REPLACE VIEW screen_patent_clock AS
            SELECT * FROM read_parquet('{_sql_path(patent_clock_parquet)}');

            CREATE OR REPLACE VIEW screen_patent_ipc AS
            SELECT * FROM read_parquet('{_sql_path(patent_ipc_parquet)}');

            CREATE OR REPLACE TABLE component_stats AS
            SELECT
                ipc.ipc_main_group,
                min(clock.filing_date) AS first_observed_date,
                count(*) AS patent_count
            FROM screen_patent_ipc AS ipc
            INNER JOIN screen_patent_clock AS clock USING (patent_id)
            GROUP BY ipc.ipc_main_group;

            CREATE OR REPLACE TABLE pair_stats_basic AS
            SELECT
                left_ipc.ipc_main_group AS code_a,
                right_ipc.ipc_main_group AS code_b,
                min(clock.filing_date) AS origin_date,
                count(*) AS patent_count
            FROM screen_patent_ipc AS left_ipc
            INNER JOIN screen_patent_ipc AS right_ipc
                ON left_ipc.patent_id = right_ipc.patent_id
               AND left_ipc.ipc_main_group < right_ipc.ipc_main_group
            INNER JOIN screen_patent_clock AS clock
                ON left_ipc.patent_id = clock.patent_id
            GROUP BY left_ipc.ipc_main_group, right_ipc.ipc_main_group;

            CREATE OR REPLACE TABLE origin_scale_pairs AS
            SELECT
                pair.*,
                component_a.first_observed_date AS code_a_first_observed_date,
                component_b.first_observed_date AS code_b_first_observed_date
            FROM pair_stats_basic AS pair
            INNER JOIN component_stats AS component_a
                ON pair.code_a = component_a.ipc_main_group
            INNER JOIN component_stats AS component_b
                ON pair.code_b = component_b.ipc_main_group
            WHERE pair.origin_date BETWEEN DATE '{start}' AND DATE '{end}'
              AND pair.patent_count >= {int(min_domain_patents)}
              AND component_a.first_observed_date + INTERVAL '{years} years'
                  <= pair.origin_date
              AND component_b.first_observed_date + INTERVAL '{years} years'
                  <= pair.origin_date;

            CREATE OR REPLACE TABLE candidate_component_events AS
            SELECT
                pair.code_a,
                pair.code_b,
                'A' AS component_side,
                ipc.patent_id,
                clock.filing_date,
                pair.origin_date
            FROM origin_scale_pairs AS pair
            INNER JOIN screen_patent_ipc AS ipc
                ON pair.code_a = ipc.ipc_main_group
            INNER JOIN screen_patent_clock AS clock USING (patent_id)
            UNION ALL
            SELECT
                pair.code_a,
                pair.code_b,
                'B' AS component_side,
                ipc.patent_id,
                clock.filing_date,
                pair.origin_date
            FROM origin_scale_pairs AS pair
            INNER JOIN screen_patent_ipc AS ipc
                ON pair.code_b = ipc.ipc_main_group
            INNER JOIN screen_patent_clock AS clock USING (patent_id);

            CREATE OR REPLACE TABLE component_prior_counts AS
            SELECT
                code_a,
                code_b,
                count(*) FILTER (
                    WHERE component_side = 'A' AND filing_date < origin_date
                ) AS code_a_prior_patent_count,
                count(*) FILTER (
                    WHERE component_side = 'B' AND filing_date < origin_date
                ) AS code_b_prior_patent_count
            FROM candidate_component_events
            GROUP BY code_a, code_b;

            CREATE OR REPLACE TABLE component_mature_pairs AS
            SELECT pair.*, counts.code_a_prior_patent_count,
                   counts.code_b_prior_patent_count
            FROM origin_scale_pairs AS pair
            INNER JOIN component_prior_counts AS counts USING (code_a, code_b)
            WHERE counts.code_a_prior_patent_count >= {int(min_component_prior_patents)}
              AND counts.code_b_prior_patent_count >= {int(min_component_prior_patents)};

            CREATE OR REPLACE TABLE candidate_membership_before_follow_on AS
            SELECT
                pair.code_a,
                pair.code_b,
                left_ipc.patent_id,
                clock.filing_date,
                clock.patent_date,
                clock.patent_title,
                clock.wipo_kind,
                clock.filing_date = pair.origin_date AS is_origin_patent
            FROM component_mature_pairs AS pair
            INNER JOIN screen_patent_ipc AS left_ipc
                ON pair.code_a = left_ipc.ipc_main_group
            INNER JOIN screen_patent_ipc AS right_ipc
                ON left_ipc.patent_id = right_ipc.patent_id
               AND pair.code_b = right_ipc.ipc_main_group
            INNER JOIN screen_patent_clock AS clock
                ON left_ipc.patent_id = clock.patent_id;

            CREATE OR REPLACE TABLE candidate_pairs_final AS
            SELECT
                pair.code_a,
                pair.code_b,
                pair.origin_date,
                pair.patent_count,
                count(*) FILTER (
                    WHERE membership.filing_date = pair.origin_date
                ) AS origin_patent_count,
                count(*) FILTER (
                    WHERE membership.filing_date > pair.origin_date
                ) AS follow_on_patent_count,
                pair.code_a_first_observed_date,
                pair.code_b_first_observed_date,
                pair.code_a_prior_patent_count,
                pair.code_b_prior_patent_count
            FROM component_mature_pairs AS pair
            INNER JOIN candidate_membership_before_follow_on AS membership
                USING (code_a, code_b)
            GROUP BY ALL
            HAVING count(*) FILTER (
                WHERE membership.filing_date > pair.origin_date
            ) >= {int(min_follow_on_patents)};

            CREATE OR REPLACE TABLE candidate_membership AS
            SELECT membership.*
            FROM candidate_membership_before_follow_on AS membership
            INNER JOIN candidate_pairs_final AS pair USING (code_a, code_b);
            """
        )

        counts = (
            con.execute("SELECT count(*) FROM pair_stats_basic").fetchone()[0],
            con.execute("SELECT count(*) FROM origin_scale_pairs").fetchone()[0],
            con.execute("SELECT count(*) FROM component_mature_pairs").fetchone()[0],
            con.execute("SELECT count(*) FROM candidate_pairs_final").fetchone()[0],
            con.execute("SELECT count(*) FROM candidate_membership").fetchone()[0],
        )

        _copy_parquet_set(
            con,
            (
                ("SELECT * FROM pair_stats_basic", output_paths[0]),
                (
                    "SELECT * FROM candidate_pairs_final "
                    "ORDER BY origin_date, code_a, code_b",
                    output_paths[1],
                ),
                (
                    "SELECT * FROM candidate_membership "
                    "ORDER BY code_a, code_b, filing_date, patent_id",
                    output_paths[2],
                ),
            ),
        )
    finally:
        con.close()

    return PairScreenResult(
        total_pair_count=int(counts[0]),
        origin_scale_pair_count=int(counts[1]),
        component_mature_pair_count=int(counts[2]),
        final_candidate_pair_count=int(counts[3]),
        candidate_membership_count=int(counts[4]),
    )


def build_candidate_citation_metrics(
    *,
    database_path: Path,
    source_patent_parquet: Path,
    candidate_pairs_parquet: Path,
    candidate_membership_parquet: Path,
    citation_hits_parquet: Path,
    member_metrics_output: Path,
    pair_metrics_output: Path,
    snapshot_date: date,
    window_years: int,
    overwrite: bool = False,
) -> CitationMetricsBuildResult:
    """Compute three-year forward citations for complete-window members."""

    if window_years != 3:
        raise ValueError("v0.1 output schema is frozen to a three-year window")
    output_paths = (Path(member_metrics_output), Path(pair_metrics_output))
    for output_path in output_paths:
        if output_path.exists() and not overwrite:
            raise FileExistsError(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

    database_path = Path(database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = snapshot_date.isoformat()
    con = duckdb.connect(str(database_path))
    try:
        con.execute(
            f"""
            CREATE OR REPLACE VIEW citation_source_patent AS
            SELECT patent_id, patent_date
            FROM read_parquet('{_sql_path(source_patent_parquet)}');

            CREATE OR REPLACE VIEW citation_candidate_pairs AS
            SELECT * FROM read_parquet('{_sql_path(candidate_pairs_parquet)}');

            CREATE OR REPLACE VIEW citation_candidate_membership AS
            SELECT * FROM read_parquet('{_sql_path(candidate_membership_parquet)}');

            CREATE OR REPLACE VIEW citation_hits_raw AS
            SELECT patent_id, citation_patent_id
            FROM read_parquet('{_sql_path(citation_hits_parquet)}');

            CREATE OR REPLACE TABLE citation_hits_distinct AS
            SELECT DISTINCT
                patent_id AS citing_patent_id,
                citation_patent_id AS cited_patent_id
            FROM citation_hits_raw
            WHERE patent_id IS NOT NULL AND citation_patent_id IS NOT NULL;

            CREATE OR REPLACE TABLE citing_grant_clock AS
            SELECT
                patent_id,
                CASE
                    WHEN try_cast(patent_date AS DATE)
                         BETWEEN DATE '1790-01-01' AND DATE '{snapshot}'
                    THEN try_cast(patent_date AS DATE)
                    ELSE NULL
                END AS citing_grant_date
            FROM citation_source_patent;

            CREATE OR REPLACE TABLE eligible_candidate_patents AS
            SELECT DISTINCT patent_id, patent_date AS focal_grant_date
            FROM citation_candidate_membership
            WHERE patent_date + INTERVAL '{int(window_years)} years'
                  <= DATE '{snapshot}';

            CREATE OR REPLACE TABLE candidate_edge_audit AS
            SELECT
                edge.citing_patent_id,
                edge.cited_patent_id,
                focal.focal_grant_date,
                citing.citing_grant_date
            FROM citation_hits_distinct AS edge
            INNER JOIN eligible_candidate_patents AS focal
                ON edge.cited_patent_id = focal.patent_id
            LEFT JOIN citing_grant_clock AS citing
                ON edge.citing_patent_id = citing.patent_id;

            CREATE OR REPLACE TABLE candidate_member_citation_metrics AS
            SELECT
                member.code_a,
                member.code_b,
                member.patent_id,
                member.filing_date,
                member.patent_date,
                member.patent_title,
                member.wipo_kind,
                member.is_origin_patent,
                count(audit.citing_patent_id) FILTER (
                    WHERE audit.citing_grant_date > member.patent_date
                      AND audit.citing_grant_date
                          <= member.patent_date + INTERVAL '{int(window_years)} years'
                ) AS forward_citations_3y
            FROM citation_candidate_membership AS member
            LEFT JOIN candidate_edge_audit AS audit
                ON member.patent_id = audit.cited_patent_id
            WHERE member.patent_date + INTERVAL '{int(window_years)} years'
                  <= DATE '{snapshot}'
            GROUP BY ALL;

            CREATE OR REPLACE TABLE candidate_pair_citation_metrics AS
            SELECT
                pair.*,
                count(member.patent_id) AS eligible_patent_count,
                avg(member.forward_citations_3y::DOUBLE)
                    AS mean_forward_citations_3y,
                median(member.forward_citations_3y)::DOUBLE
                    AS median_forward_citations_3y,
                quantile_disc(member.forward_citations_3y, 0.90)
                    AS p90_forward_citations_3y,
                avg((member.forward_citations_3y = 0)::INTEGER)::DOUBLE
                    AS zero_citation_share_3y
            FROM citation_candidate_pairs AS pair
            LEFT JOIN candidate_member_citation_metrics AS member
                USING (code_a, code_b)
            GROUP BY ALL;
            """
        )

        raw_hits = con.execute("SELECT count(*) FROM citation_hits_raw").fetchone()[0]
        distinct_hits = con.execute(
            "SELECT count(*) FROM citation_hits_distinct"
        ).fetchone()[0]
        missing_dates, nonpositive, after_window = con.execute(
            f"""
            SELECT
                count(*) FILTER (WHERE citing_grant_date IS NULL),
                count(*) FILTER (
                    WHERE citing_grant_date IS NOT NULL
                      AND citing_grant_date <= focal_grant_date
                ),
                count(*) FILTER (
                    WHERE citing_grant_date
                          > focal_grant_date + INTERVAL '{int(window_years)} years'
                )
            FROM candidate_edge_audit
            """
        ).fetchone()
        eligible_rows = con.execute(
            "SELECT count(*) FROM candidate_member_citation_metrics"
        ).fetchone()[0]
        pair_rows = con.execute(
            "SELECT count(*) FROM candidate_pair_citation_metrics"
        ).fetchone()[0]

        _copy_parquet_set(
            con,
            (
                (
                    "SELECT * FROM candidate_member_citation_metrics "
                    "ORDER BY code_a, code_b, patent_id",
                    output_paths[0],
                ),
                (
                    "SELECT * FROM candidate_pair_citation_metrics "
                    "ORDER BY origin_date, code_a, code_b",
                    output_paths[1],
                ),
            ),
        )
    finally:
        con.close()

    return CitationMetricsBuildResult(
        raw_hit_rows=int(raw_hits),
        distinct_hit_edges=int(distinct_hits),
        duplicate_hit_rows=int(raw_hits - distinct_hits),
        missing_citing_grant_edges=int(missing_dates),
        nonpositive_time_edges=int(nonpositive),
        after_window_edges=int(after_window),
        eligible_member_rows=int(eligible_rows),
        pair_metric_rows=int(pair_rows),
    )


def rank_pair_candidates(
    *,
    database_path: Path,
    pair_metrics_parquet: Path,
    ranking_output: Path,
    shortlist_output: Path,
    min_window_eligible_patents: int,
    max_median_forward_citations: float,
    min_zero_citation_share: float,
    low_percentile: float,
    min_primary_domain_patents: int,
    overwrite: bool = False,
) -> RankingResult:
    """Apply the frozen citation gates and same-origin-year midrank rule."""

    if min_window_eligible_patents < 0:
        raise ValueError("min_window_eligible_patents must be non-negative")
    if min_primary_domain_patents < 0:
        raise ValueError("min_primary_domain_patents must be non-negative")
    if not 0 <= min_zero_citation_share <= 1:
        raise ValueError("min_zero_citation_share must be within [0, 1]")
    if not 0 <= low_percentile <= 1:
        raise ValueError("low_percentile must be within [0, 1]")

    output_paths = (Path(ranking_output), Path(shortlist_output))
    for output_path in output_paths:
        if output_path.exists() and not overwrite:
            raise FileExistsError(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

    database_path = Path(database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(database_path))
    try:
        con.execute(
            f"""
            CREATE OR REPLACE VIEW ranking_source AS
            SELECT *, year(origin_date) AS origin_year
            FROM read_parquet('{_sql_path(pair_metrics_parquet)}');

            CREATE OR REPLACE TABLE ranking_peer_stats AS
            SELECT
                own.code_a,
                own.code_b,
                count(peer.code_a) AS origin_year_peer_count,
                count(peer.code_a) FILTER (
                    WHERE peer.median_forward_citations_3y
                          < own.median_forward_citations_3y
                ) AS peer_values_below,
                count(peer.code_a) FILTER (
                    WHERE peer.median_forward_citations_3y
                          = own.median_forward_citations_3y
                ) AS peer_values_equal
            FROM ranking_source AS own
            LEFT JOIN ranking_source AS peer
                ON own.origin_year = peer.origin_year
               AND peer.eligible_patent_count >= {int(min_window_eligible_patents)}
               AND peer.patent_count >= {int(min_primary_domain_patents)}
               AND peer.median_forward_citations_3y IS NOT NULL
            GROUP BY own.code_a, own.code_b;

            CREATE OR REPLACE TABLE candidate_ranking AS
            WITH scored AS (
                SELECT
                    source.*,
                    peers.origin_year_peer_count,
                    CASE
                        WHEN source.eligible_patent_count
                             >= {int(min_window_eligible_patents)}
                         AND peers.origin_year_peer_count > 1
                         AND source.median_forward_citations_3y IS NOT NULL
                        THEN (
                            peers.peer_values_below
                            + 0.5 * peers.peer_values_equal
                        ) / peers.origin_year_peer_count::DOUBLE
                        ELSE NULL
                    END AS low_citation_percentile,
                    source.patent_count >= 20 AS meets_scale_20,
                    source.patent_count >= {int(min_primary_domain_patents)}
                        AS meets_primary_scale_30,
                    source.patent_count >= 50 AS meets_scale_50,
                    source.patent_count >= 100 AS meets_scale_100
                FROM ranking_source AS source
                INNER JOIN ranking_peer_stats AS peers USING (code_a, code_b)
            )
            SELECT
                scored.*,
                CASE
                    WHEN patent_count < {int(min_primary_domain_patents)}
                        THEN 'REJECTED'
                    WHEN eligible_patent_count < {int(min_window_eligible_patents)}
                        THEN 'REJECTED'
                    WHEN median_forward_citations_3y IS NULL
                      OR zero_citation_share_3y IS NULL
                      OR low_citation_percentile IS NULL
                        THEN 'NOT_EVALUABLE'
                    WHEN median_forward_citations_3y
                             <= {float(max_median_forward_citations)}
                     AND zero_citation_share_3y
                             >= {float(min_zero_citation_share)}
                     AND low_citation_percentile <= {float(low_percentile)}
                        THEN 'NUMERIC_PASS'
                    ELSE 'REJECTED'
                END AS numeric_status,
                concat_ws('|',
                    CASE WHEN patent_count < {int(min_primary_domain_patents)}
                         THEN 'PRIMARY_DOMAIN_SCALE_TOO_SMALL' END,
                    CASE WHEN eligible_patent_count
                                   < {int(min_window_eligible_patents)}
                         THEN 'CITATION_WINDOW_SAMPLE_TOO_SMALL' END,
                    CASE WHEN median_forward_citations_3y
                                   > {float(max_median_forward_citations)}
                         THEN 'MEDIAN_CITATIONS_TOO_HIGH' END,
                    CASE WHEN zero_citation_share_3y
                                   < {float(min_zero_citation_share)}
                         THEN 'ZERO_CITATION_SHARE_TOO_LOW' END,
                    CASE WHEN low_citation_percentile > {float(low_percentile)}
                         THEN 'CITATION_PERCENTILE_TOO_HIGH' END,
                    CASE WHEN origin_year_peer_count <= 1
                         THEN 'ORIGIN_YEAR_PEER_SET_TOO_SMALL' END,
                    CASE WHEN median_forward_citations_3y IS NULL
                               OR zero_citation_share_3y IS NULL
                         THEN 'MISSING_CITATION_METRICS' END
                ) AS numeric_reason_codes
            FROM scored;

            CREATE OR REPLACE TABLE numeric_shortlist AS
            SELECT * FROM candidate_ranking
            WHERE numeric_status = 'NUMERIC_PASS';
            """
        )

        total_count, pass_count, rejected_count, not_evaluable_count = con.execute(
            """
            SELECT
                count(*),
                count(*) FILTER (WHERE numeric_status = 'NUMERIC_PASS'),
                count(*) FILTER (WHERE numeric_status = 'REJECTED'),
                count(*) FILTER (WHERE numeric_status = 'NOT_EVALUABLE')
            FROM candidate_ranking
            """
        ).fetchone()

        _copy_parquet_set(
            con,
            (
                (
                    """
                    SELECT * FROM candidate_ranking
                    ORDER BY
                        CASE numeric_status
                            WHEN 'NUMERIC_PASS' THEN 0
                            WHEN 'NOT_EVALUABLE' THEN 1
                            ELSE 2
                        END,
                        low_citation_percentile NULLS LAST,
                        zero_citation_share_3y DESC NULLS LAST,
                        median_forward_citations_3y NULLS LAST,
                        patent_count DESC,
                        code_a,
                        code_b
                    """,
                    output_paths[0],
                ),
                (
                    """
                    SELECT * FROM numeric_shortlist
                    ORDER BY low_citation_percentile,
                             zero_citation_share_3y DESC,
                             median_forward_citations_3y,
                             patent_count DESC,
                             code_a,
                             code_b
                    """,
                    output_paths[1],
                ),
            ),
        )
    finally:
        con.close()

    return RankingResult(
        total_pair_count=int(total_count),
        numeric_pass_count=int(pass_count),
        rejected_count=int(rejected_count),
        not_evaluable_count=int(not_evaluable_count),
    )
