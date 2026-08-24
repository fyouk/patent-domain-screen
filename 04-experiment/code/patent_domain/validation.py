"""Machine-readable invariants for generated candidate outputs."""

from datetime import date
from pathlib import Path

import duckdb

from .provenance import RUN_OUTPUT_FILES, validate_run_manifest


PRE_CITATION_OUTPUTS = (
    "candidate_pairs_pre_citation.parquet",
    "candidate_membership_pre_citation.parquet",
)
FINAL_OUTPUTS = RUN_OUTPUT_FILES


def _sql_path(path: Path) -> str:
    return str(Path(path).resolve()).replace("'", "''")


def validate_pre_citation_outputs(
    candidate_pairs_parquet: Path, candidate_membership_parquet: Path
) -> list[str]:
    """Return stable issue codes; an empty list means all invariants hold."""

    con = duckdb.connect()
    issues: list[str] = []
    try:
        con.execute(
            f"""
            CREATE VIEW pairs AS
            SELECT * FROM read_parquet('{_sql_path(candidate_pairs_parquet)}');
            CREATE VIEW membership AS
            SELECT * FROM read_parquet('{_sql_path(candidate_membership_parquet)}');
            """
        )
        if con.execute(
            """
            SELECT count(*) FROM (
                SELECT code_a, code_b, count(*) AS n
                FROM pairs
                GROUP BY code_a, code_b
                HAVING n > 1
            )
            """
        ).fetchone()[0]:
            issues.append("DUPLICATE_PAIR_KEY")
        if con.execute("SELECT count(*) FROM pairs WHERE code_a >= code_b").fetchone()[0]:
            issues.append("PAIR_CODE_ORDER_INVALID")
        if con.execute(
            """
            SELECT count(*) FROM (
                SELECT code_a, code_b, patent_id, count(*) AS n
                FROM membership
                GROUP BY code_a, code_b, patent_id
                HAVING n > 1
            )
            """
        ).fetchone()[0]:
            issues.append("DUPLICATE_PAIR_PATENT_MEMBERSHIP")
        if con.execute(
            """
            SELECT count(*)
            FROM pairs
            LEFT JOIN (
                SELECT code_a, code_b, count(*) AS member_count
                FROM membership
                GROUP BY code_a, code_b
            ) AS actual USING (code_a, code_b)
            WHERE pairs.patent_count <> coalesce(actual.member_count, 0)
            """
        ).fetchone()[0]:
            issues.append("PAIR_MEMBERSHIP_COUNT_MISMATCH")
        if con.execute(
            """
            SELECT count(*) FROM pairs
            WHERE patent_count <> origin_patent_count + follow_on_patent_count
               OR patent_count <= 0
               OR origin_patent_count <= 0
               OR follow_on_patent_count < 0
            """
        ).fetchone()[0]:
            issues.append("PAIR_COUNT_DECOMPOSITION_INVALID")
        if con.execute(
            """
            SELECT count(*)
            FROM membership AS member
            LEFT JOIN pairs USING (code_a, code_b)
            WHERE pairs.code_a IS NULL
            """
        ).fetchone()[0]:
            issues.append("ORPHAN_PAIR_MEMBERSHIP")
    finally:
        con.close()
    return issues


def validate_output_directory(
    output_dir: Path,
    *,
    stage: str = "final",
    min_primary_domain_patents: int = 30,
    min_window_eligible_patents: int = 15,
    max_median_forward_citations: float = 1.0,
    min_zero_citation_share: float = 0.50,
    max_low_citation_percentile: float = 0.25,
    origin_start: date = date(2015, 1, 1),
    origin_end: date = date(2019, 12, 31),
    min_follow_on_patents: int = 20,
    min_component_prior_years: int = 5,
    min_component_prior_patents: int = 50,
    snapshot_date: date = date(2024, 12, 31),
    citation_window_years: int = 3,
    project_root: Path | None = None,
) -> list[str]:
    """Validate a named output stage; final is intentionally the default."""

    if stage not in {"pre-citation", "final"}:
        raise ValueError(f"unsupported validation stage: {stage}")
    output_dir = Path(output_dir)
    required = (
        PRE_CITATION_OUTPUTS
        if stage == "pre-citation"
        else FINAL_OUTPUTS + ("run-manifest.json",)
    )
    issues = [
        f"MISSING_OUTPUT:{filename}"
        for filename in required
        if not (output_dir / filename).is_file()
    ]

    pre_paths = tuple(output_dir / filename for filename in PRE_CITATION_OUTPUTS)
    if all(path.is_file() for path in pre_paths):
        issues.extend(validate_pre_citation_outputs(*pre_paths))
    if stage == "pre-citation" or issues:
        return issues

    issues.extend(
        validate_run_manifest(output_dir=output_dir, project_root=project_root)
    )
    if issues:
        return issues
    if project_root is None:
        return ["FINAL_PROJECT_ROOT_REQUIRED"]

    con = duckdb.connect()
    try:
        con.execute(
            f"""
            CREATE VIEW pairs AS
            SELECT * FROM read_parquet('{_sql_path(output_dir / FINAL_OUTPUTS[0])}');
            CREATE VIEW membership AS
            SELECT * FROM read_parquet('{_sql_path(output_dir / FINAL_OUTPUTS[1])}');
            CREATE VIEW member_metrics AS
            SELECT * FROM read_parquet('{_sql_path(output_dir / FINAL_OUTPUTS[2])}');
            CREATE VIEW pair_metrics AS
            SELECT * FROM read_parquet('{_sql_path(output_dir / FINAL_OUTPUTS[3])}');
            CREATE VIEW ranking AS
            SELECT * FROM read_parquet('{_sql_path(output_dir / FINAL_OUTPUTS[4])}');
            CREATE VIEW shortlist AS
            SELECT * FROM read_parquet('{_sql_path(output_dir / FINAL_OUTPUTS[5])}');

            CREATE VIEW evidence_source_patent AS
            SELECT patent_id, patent_date
            FROM read_parquet('{_sql_path(
                Path(project_root)
                / "03-data/processed/pv-2024-12-31/v1/source_patent.parquet"
            )}');

            CREATE VIEW evidence_citation_hits AS
            SELECT patent_id, citation_patent_id
            FROM read_parquet('{_sql_path(
                Path(project_root)
                / "06-runtime/pilot-v0.1/candidate_citation_hits.parquet"
            )}');

            CREATE VIEW evidence_patent_clock AS
            SELECT patent_id, filing_date, patent_date, patent_title, wipo_kind
            FROM read_parquet('{_sql_path(
                Path(project_root)
                / "03-data/processed/pv-2024-12-31/v1/patent_clock.parquet"
            )}');

            CREATE VIEW evidence_patent_ipc AS
            SELECT patent_id, ipc_main_group
            FROM read_parquet('{_sql_path(
                Path(project_root)
                / "03-data/processed/pv-2024-12-31/v1/patent_ipc_main_group.parquet"
            )}');

            CREATE VIEW evidence_pair_stats AS
            SELECT code_a, code_b, origin_date, patent_count
            FROM read_parquet('{_sql_path(
                Path(project_root)
                / "03-data/processed/pv-2024-12-31/v1/pair_stats_basic.parquet"
            )}');
            """
        )

        if con.execute(
            """
            SELECT count(*) FROM (
                SELECT patent_id, count(*) AS n
                FROM evidence_patent_clock
                GROUP BY patent_id
                HAVING n <> 1
            )
            """
        ).fetchone()[0]:
            issues.append("EVIDENCE_PATENT_CLOCK_KEY_INVALID")

        if con.execute(
            """
            SELECT count(*)
            FROM membership AS member
            LEFT JOIN evidence_patent_clock AS clock USING (patent_id)
            WHERE clock.patent_id IS NULL
               OR member.filing_date IS DISTINCT FROM clock.filing_date
               OR member.patent_date IS DISTINCT FROM clock.patent_date
               OR member.patent_title IS DISTINCT FROM clock.patent_title
               OR member.wipo_kind IS DISTINCT FROM clock.wipo_kind
            """
        ).fetchone()[0]:
            issues.append("MEMBERSHIP_CLOCK_MISMATCH")

        if con.execute(
            """
            SELECT count(*)
            FROM pairs
            LEFT JOIN evidence_pair_stats USING (code_a, code_b)
            WHERE evidence_pair_stats.code_a IS NULL
               OR pairs.origin_date
                    IS DISTINCT FROM evidence_pair_stats.origin_date
               OR pairs.patent_count
                    IS DISTINCT FROM evidence_pair_stats.patent_count
            """
        ).fetchone()[0]:
            issues.append("PAIR_STATS_INPUT_MISMATCH")

        con.execute(
            """
            CREATE TEMP TABLE evidence_candidate_codes AS
            SELECT code_a AS ipc_main_group FROM pairs
            UNION
            SELECT code_b AS ipc_main_group FROM pairs;

            CREATE TEMP TABLE evidence_relevant_ipc AS
            SELECT DISTINCT ipc.patent_id, ipc.ipc_main_group
            FROM evidence_patent_ipc AS ipc
            INNER JOIN evidence_candidate_codes USING (ipc_main_group);

            CREATE TEMP TABLE recomputed_pair_membership AS
            SELECT DISTINCT pair.code_a, pair.code_b, left_code.patent_id
            FROM pairs AS pair
            INNER JOIN evidence_relevant_ipc AS left_code
              ON left_code.ipc_main_group = pair.code_a
            INNER JOIN evidence_relevant_ipc AS right_code
              ON right_code.patent_id = left_code.patent_id
             AND right_code.ipc_main_group = pair.code_b;
            """
        )

        if con.execute(
            """
            SELECT count(*) FROM (
                (
                    SELECT code_a, code_b, patent_id FROM membership
                    EXCEPT
                    SELECT code_a, code_b, patent_id
                    FROM recomputed_pair_membership
                )
                UNION ALL
                (
                    SELECT code_a, code_b, patent_id
                    FROM recomputed_pair_membership
                    EXCEPT
                    SELECT code_a, code_b, patent_id FROM membership
                )
            )
            """
        ).fetchone()[0]:
            issues.append("PAIR_MEMBERSHIP_RECOMPUTE_MISMATCH")

        con.execute(
            """
            CREATE TEMP TABLE component_daily_events AS
            SELECT
                ipc.ipc_main_group,
                clock.filing_date,
                count(DISTINCT ipc.patent_id) AS patent_count_on_date
            FROM evidence_relevant_ipc AS ipc
            INNER JOIN evidence_patent_clock AS clock USING (patent_id)
            GROUP BY ipc.ipc_main_group, clock.filing_date;

            CREATE TEMP TABLE component_history_at_event AS
            SELECT
                ipc_main_group,
                filing_date,
                min(filing_date) OVER (
                    PARTITION BY ipc_main_group
                ) AS first_observed_date,
                coalesce(
                    sum(patent_count_on_date) OVER (
                        PARTITION BY ipc_main_group
                        ORDER BY filing_date
                        ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                    ),
                    0
                ) AS prior_patent_count
            FROM component_daily_events;

            CREATE TEMP TABLE recomputed_component_history AS
            SELECT
                pair.code_a,
                pair.code_b,
                left_history.first_observed_date
                    AS code_a_first_observed_date,
                right_history.first_observed_date
                    AS code_b_first_observed_date,
                left_history.prior_patent_count
                    AS code_a_prior_patent_count,
                right_history.prior_patent_count
                    AS code_b_prior_patent_count
            FROM pairs AS pair
            LEFT JOIN component_history_at_event AS left_history
              ON left_history.ipc_main_group = pair.code_a
             AND left_history.filing_date = pair.origin_date
            LEFT JOIN component_history_at_event AS right_history
              ON right_history.ipc_main_group = pair.code_b
             AND right_history.filing_date = pair.origin_date;
            """
        )

        if con.execute(
            """
            SELECT count(*)
            FROM pairs AS reported
            LEFT JOIN recomputed_component_history AS actual
              USING (code_a, code_b)
            WHERE actual.code_a IS NULL
               OR reported.code_a_first_observed_date
                    IS DISTINCT FROM actual.code_a_first_observed_date
               OR reported.code_b_first_observed_date
                    IS DISTINCT FROM actual.code_b_first_observed_date
               OR reported.code_a_prior_patent_count
                    IS DISTINCT FROM actual.code_a_prior_patent_count
               OR reported.code_b_prior_patent_count
                    IS DISTINCT FROM actual.code_b_prior_patent_count
            """
        ).fetchone()[0]:
            issues.append("COMPONENT_HISTORY_RECOMPUTE_MISMATCH")

        if con.execute(
            f"""
            SELECT count(*)
            FROM pairs
            WHERE origin_date NOT BETWEEN
                    DATE '{origin_start.isoformat()}'
                    AND DATE '{origin_end.isoformat()}'
            """
        ).fetchone()[0]:
            issues.append("ORIGIN_WINDOW_GATE_INVALID")

        if con.execute(
            f"""
            SELECT count(*)
            FROM pairs
            WHERE follow_on_patent_count < {int(min_follow_on_patents)}
            """
        ).fetchone()[0]:
            issues.append("FOLLOW_ON_GATE_INVALID")

        if con.execute(
            f"""
            SELECT count(*)
            FROM pairs
            WHERE code_a_first_observed_date
                      + INTERVAL '{int(min_component_prior_years)} years'
                      > origin_date
               OR code_b_first_observed_date
                      + INTERVAL '{int(min_component_prior_years)} years'
                      > origin_date
               OR code_a_prior_patent_count
                      < {int(min_component_prior_patents)}
               OR code_b_prior_patent_count
                      < {int(min_component_prior_patents)}
            """
        ).fetchone()[0]:
            issues.append("COMPONENT_MATURITY_GATE_INVALID")

        if con.execute(
            """
            WITH actual AS (
                SELECT
                    code_a,
                    code_b,
                    min(filing_date) AS actual_origin_date,
                    count(*) FILTER (WHERE is_origin_patent)
                        AS flagged_origin_count,
                    count(*) FILTER (
                        WHERE filing_date = (
                            SELECT origin_date
                            FROM pairs
                            WHERE pairs.code_a = membership.code_a
                              AND pairs.code_b = membership.code_b
                        )
                    ) AS dated_origin_count,
                    count(*) FILTER (
                        WHERE filing_date > (
                            SELECT origin_date
                            FROM pairs
                            WHERE pairs.code_a = membership.code_a
                              AND pairs.code_b = membership.code_b
                        )
                    ) AS actual_follow_on_count,
                    count(*) FILTER (
                        WHERE is_origin_patent IS DISTINCT FROM (
                            filing_date = (
                                SELECT origin_date
                                FROM pairs
                                WHERE pairs.code_a = membership.code_a
                                  AND pairs.code_b = membership.code_b
                            )
                        )
                    ) AS origin_flag_mismatches
                FROM membership
                GROUP BY code_a, code_b
            )
            SELECT count(*)
            FROM pairs
            LEFT JOIN actual USING (code_a, code_b)
            WHERE actual.actual_origin_date IS DISTINCT FROM pairs.origin_date
               OR actual.flagged_origin_count
                    IS DISTINCT FROM pairs.origin_patent_count
               OR actual.dated_origin_count
                    IS DISTINCT FROM pairs.origin_patent_count
               OR actual.actual_follow_on_count
                    IS DISTINCT FROM pairs.follow_on_patent_count
               OR actual.origin_flag_mismatches <> 0
            """
        ).fetchone()[0]:
            issues.append("PAIR_ORIGIN_MEMBERSHIP_MISMATCH")

        eligible_set_mismatch = con.execute(
            f"""
            SELECT count(*) FROM (
                (
                    SELECT code_a, code_b, patent_id
                    FROM membership
                    WHERE patent_date
                              + INTERVAL '{int(citation_window_years)} years'
                              <= DATE '{snapshot_date.isoformat()}'
                    EXCEPT
                    SELECT code_a, code_b, patent_id FROM member_metrics
                )
                UNION ALL
                (
                    SELECT code_a, code_b, patent_id FROM member_metrics
                    EXCEPT
                    SELECT code_a, code_b, patent_id
                    FROM membership
                    WHERE patent_date
                              + INTERVAL '{int(citation_window_years)} years'
                              <= DATE '{snapshot_date.isoformat()}'
                )
            )
            """
        ).fetchone()[0]
        if eligible_set_mismatch:
            issues.append("ELIGIBLE_MEMBER_SET_MISMATCH")

        con.execute(
            f"""
            CREATE TEMP TABLE evidence_citation_edges AS
            SELECT DISTINCT
                patent_id AS citing_patent_id,
                citation_patent_id AS cited_patent_id
            FROM evidence_citation_hits
            WHERE patent_id IS NOT NULL AND citation_patent_id IS NOT NULL;

            CREATE TEMP TABLE evidence_citing_clock AS
            SELECT
                patent_id,
                CASE
                    WHEN try_cast(patent_date AS DATE)
                         BETWEEN DATE '1790-01-01'
                             AND DATE '{snapshot_date.isoformat()}'
                    THEN try_cast(patent_date AS DATE)
                    ELSE NULL
                END AS citing_grant_date
            FROM evidence_source_patent;

            CREATE TEMP TABLE recomputed_member_citations AS
            SELECT
                member.code_a,
                member.code_b,
                member.patent_id,
                count(edge.citing_patent_id) FILTER (
                    WHERE citing.citing_grant_date > member.patent_date
                      AND citing.citing_grant_date
                            <= member.patent_date
                               + INTERVAL '{int(citation_window_years)} years'
                ) AS forward_citations_3y
            FROM membership AS member
            LEFT JOIN evidence_citation_edges AS edge
              ON edge.cited_patent_id = member.patent_id
            LEFT JOIN evidence_citing_clock AS citing
              ON citing.patent_id = edge.citing_patent_id
            WHERE member.patent_date
                      + INTERVAL '{int(citation_window_years)} years'
                      <= DATE '{snapshot_date.isoformat()}'
            GROUP BY member.code_a, member.code_b, member.patent_id;
            """
        )

        if con.execute(
            """
            SELECT count(*)
            FROM member_metrics AS reported
            FULL OUTER JOIN recomputed_member_citations AS actual
              USING (code_a, code_b, patent_id)
            WHERE reported.patent_id IS NULL
               OR actual.patent_id IS NULL
               OR reported.forward_citations_3y
                    IS DISTINCT FROM actual.forward_citations_3y
            """
        ).fetchone()[0]:
            issues.append("MEMBER_CITATION_RECOMPUTE_MISMATCH")

        if con.execute(
            """
            SELECT count(*) FROM (
                SELECT code_a, code_b, patent_id, count(*) AS n
                FROM member_metrics
                GROUP BY code_a, code_b, patent_id
                HAVING n > 1
            )
            """
        ).fetchone()[0]:
            issues.append("DUPLICATE_MEMBER_CITATION_METRIC")

        if con.execute(
            "SELECT count(*) FROM member_metrics WHERE forward_citations_3y < 0"
        ).fetchone()[0]:
            issues.append("NEGATIVE_MEMBER_FORWARD_CITATIONS")

        if con.execute(
            """
            SELECT count(*)
            FROM member_metrics AS metric
            LEFT JOIN membership AS member
              USING (code_a, code_b, patent_id)
            WHERE member.patent_id IS NULL
            """
        ).fetchone()[0]:
            issues.append("ORPHAN_MEMBER_CITATION_METRIC")

        if con.execute(
            """
            SELECT count(*)
            FROM member_metrics AS metric
            INNER JOIN membership AS member
              USING (code_a, code_b, patent_id)
            WHERE metric.filing_date IS DISTINCT FROM member.filing_date
               OR metric.patent_date IS DISTINCT FROM member.patent_date
               OR metric.patent_title IS DISTINCT FROM member.patent_title
               OR metric.wipo_kind IS DISTINCT FROM member.wipo_kind
               OR metric.is_origin_patent
                    IS DISTINCT FROM member.is_origin_patent
            """
        ).fetchone()[0]:
            issues.append("MEMBER_METRIC_BASE_FIELDS_MISMATCH")

        pair_set_mismatch = con.execute(
            """
            SELECT count(*) FROM (
                (SELECT code_a, code_b FROM pairs
                 EXCEPT SELECT code_a, code_b FROM pair_metrics)
                UNION ALL
                (SELECT code_a, code_b FROM pair_metrics
                 EXCEPT SELECT code_a, code_b FROM pairs)
            )
            """
        ).fetchone()[0]
        if pair_set_mismatch:
            issues.append("PAIR_METRIC_PAIR_SET_MISMATCH")

        if con.execute(
            """
            SELECT count(*)
            FROM pairs
            INNER JOIN pair_metrics USING (code_a, code_b)
            WHERE pairs.origin_date IS DISTINCT FROM pair_metrics.origin_date
               OR pairs.patent_count IS DISTINCT FROM pair_metrics.patent_count
               OR pairs.origin_patent_count
                    IS DISTINCT FROM pair_metrics.origin_patent_count
               OR pairs.follow_on_patent_count
                    IS DISTINCT FROM pair_metrics.follow_on_patent_count
               OR pairs.code_a_first_observed_date
                    IS DISTINCT FROM pair_metrics.code_a_first_observed_date
               OR pairs.code_b_first_observed_date
                    IS DISTINCT FROM pair_metrics.code_b_first_observed_date
               OR pairs.code_a_prior_patent_count
                    IS DISTINCT FROM pair_metrics.code_a_prior_patent_count
               OR pairs.code_b_prior_patent_count
                    IS DISTINCT FROM pair_metrics.code_b_prior_patent_count
            """
        ).fetchone()[0]:
            issues.append("PAIR_METRIC_BASE_FIELDS_MISMATCH")

        if con.execute(
            """
            WITH actual AS (
                SELECT
                    code_a,
                    code_b,
                    count(*) AS eligible_patent_count,
                    avg(forward_citations_3y::DOUBLE) AS mean_3y,
                    median(forward_citations_3y)::DOUBLE AS median_3y,
                    quantile_disc(forward_citations_3y, 0.90) AS p90_3y,
                    avg((forward_citations_3y = 0)::INTEGER)::DOUBLE AS zero_share_3y
                FROM member_metrics
                GROUP BY code_a, code_b
            )
            SELECT count(*)
            FROM pair_metrics AS reported
            LEFT JOIN actual USING (code_a, code_b)
            WHERE reported.eligible_patent_count
                    IS DISTINCT FROM coalesce(actual.eligible_patent_count, 0)
               OR (
                    coalesce(actual.eligible_patent_count, 0) = 0
                    AND (
                        reported.mean_forward_citations_3y IS NOT NULL
                        OR reported.median_forward_citations_3y IS NOT NULL
                        OR reported.p90_forward_citations_3y IS NOT NULL
                        OR reported.zero_citation_share_3y IS NOT NULL
                    )
               )
               OR (
                    coalesce(actual.eligible_patent_count, 0) > 0
                    AND (
                        reported.mean_forward_citations_3y IS NULL
                        OR actual.mean_3y IS NULL
                        OR abs(
                            reported.mean_forward_citations_3y - actual.mean_3y
                        ) > 1e-12
                        OR reported.median_forward_citations_3y
                             IS DISTINCT FROM actual.median_3y
                        OR reported.p90_forward_citations_3y
                             IS DISTINCT FROM actual.p90_3y
                        OR reported.zero_citation_share_3y IS NULL
                        OR actual.zero_share_3y IS NULL
                        OR abs(
                            reported.zero_citation_share_3y
                            - actual.zero_share_3y
                        ) > 1e-12
                    )
               )
            """
        ).fetchone()[0]:
            issues.append("PAIR_CITATION_METRICS_MISMATCH")

        ranking_set_mismatch = con.execute(
            """
            SELECT count(*) FROM (
                (SELECT code_a, code_b FROM pair_metrics
                 EXCEPT SELECT code_a, code_b FROM ranking)
                UNION ALL
                (SELECT code_a, code_b FROM ranking
                 EXCEPT SELECT code_a, code_b FROM pair_metrics)
            )
            """
        ).fetchone()[0]
        if ranking_set_mismatch:
            issues.append("RANKING_PAIR_SET_MISMATCH")

        if con.execute(
            """
            SELECT count(*)
            FROM ranking AS reported
            INNER JOIN pair_metrics AS source USING (code_a, code_b)
            WHERE reported.origin_date IS DISTINCT FROM source.origin_date
               OR reported.patent_count IS DISTINCT FROM source.patent_count
               OR reported.origin_patent_count
                    IS DISTINCT FROM source.origin_patent_count
               OR reported.follow_on_patent_count
                    IS DISTINCT FROM source.follow_on_patent_count
               OR reported.code_a_first_observed_date
                    IS DISTINCT FROM source.code_a_first_observed_date
               OR reported.code_b_first_observed_date
                    IS DISTINCT FROM source.code_b_first_observed_date
               OR reported.code_a_prior_patent_count
                    IS DISTINCT FROM source.code_a_prior_patent_count
               OR reported.code_b_prior_patent_count
                    IS DISTINCT FROM source.code_b_prior_patent_count
               OR reported.eligible_patent_count
                    IS DISTINCT FROM source.eligible_patent_count
               OR reported.mean_forward_citations_3y
                    IS DISTINCT FROM source.mean_forward_citations_3y
               OR reported.median_forward_citations_3y
                    IS DISTINCT FROM source.median_forward_citations_3y
               OR reported.p90_forward_citations_3y
                    IS DISTINCT FROM source.p90_forward_citations_3y
               OR reported.zero_citation_share_3y
                    IS DISTINCT FROM source.zero_citation_share_3y
            """
        ).fetchone()[0]:
            issues.append("RANKING_BASE_FIELDS_MISMATCH")

        shortlist_mismatch = con.execute(
            """
            SELECT count(*) FROM (
                (SELECT * FROM ranking
                 WHERE numeric_status = 'NUMERIC_PASS'
                 EXCEPT SELECT * FROM shortlist)
                UNION ALL
                (SELECT * FROM shortlist
                 EXCEPT SELECT * FROM ranking
                 WHERE numeric_status = 'NUMERIC_PASS')
            )
            """
        ).fetchone()[0]
        if shortlist_mismatch or con.execute(
            "SELECT count(*) FROM shortlist WHERE numeric_status <> 'NUMERIC_PASS'"
        ).fetchone()[0]:
            issues.append("NUMERIC_SHORTLIST_MISMATCH")

        if con.execute(
            f"""
            SELECT count(*) FROM ranking
            WHERE meets_scale_20 IS DISTINCT FROM (patent_count >= 20)
               OR meets_primary_scale_30 IS DISTINCT FROM
                    (patent_count >= {int(min_primary_domain_patents)})
               OR meets_scale_50 IS DISTINCT FROM (patent_count >= 50)
               OR meets_scale_100 IS DISTINCT FROM (patent_count >= 100)
            """
        ).fetchone()[0]:
            issues.append("RANKING_SCALE_FLAGS_MISMATCH")

        if con.execute(
            f"""
            SELECT count(*) FROM ranking
            WHERE numeric_status = 'NUMERIC_PASS'
              AND (
                    patent_count < {int(min_primary_domain_patents)}
                    OR eligible_patent_count < {int(min_window_eligible_patents)}
                    OR median_forward_citations_3y IS NULL
                    OR median_forward_citations_3y
                         > {float(max_median_forward_citations)}
                    OR zero_citation_share_3y IS NULL
                    OR zero_citation_share_3y < {float(min_zero_citation_share)}
                    OR low_citation_percentile IS NULL
                    OR low_citation_percentile > {float(max_low_citation_percentile)}
              )
            """
        ).fetchone()[0]:
            issues.append("NUMERIC_PASS_GATE_VIOLATION")

        con.execute(
            f"""
            CREATE TEMP TABLE expected_ranking AS
            WITH source AS (
                SELECT *, year(origin_date) AS expected_origin_year
                FROM pair_metrics
            ),
            peers AS (
                SELECT
                    own.code_a,
                    own.code_b,
                    count(peer.code_a) AS expected_peer_count,
                    count(peer.code_a) FILTER (
                        WHERE peer.median_forward_citations_3y
                              < own.median_forward_citations_3y
                    ) AS values_below,
                    count(peer.code_a) FILTER (
                        WHERE peer.median_forward_citations_3y
                              = own.median_forward_citations_3y
                    ) AS values_equal
                FROM source AS own
                LEFT JOIN source AS peer
                  ON own.expected_origin_year = peer.expected_origin_year
                 AND peer.eligible_patent_count
                        >= {int(min_window_eligible_patents)}
                 AND peer.patent_count >= {int(min_primary_domain_patents)}
                 AND peer.median_forward_citations_3y IS NOT NULL
                GROUP BY own.code_a, own.code_b
            ),
            scored AS (
                SELECT
                    source.*,
                    peers.expected_peer_count,
                    CASE
                        WHEN source.eligible_patent_count
                                  >= {int(min_window_eligible_patents)}
                         AND peers.expected_peer_count > 1
                         AND source.median_forward_citations_3y IS NOT NULL
                        THEN (
                            peers.values_below + 0.5 * peers.values_equal
                        ) / peers.expected_peer_count::DOUBLE
                        ELSE NULL
                    END AS expected_percentile
                FROM source
                INNER JOIN peers USING (code_a, code_b)
            )
            SELECT
                scored.*,
                CASE
                    WHEN patent_count < {int(min_primary_domain_patents)}
                        THEN 'REJECTED'
                    WHEN eligible_patent_count
                              < {int(min_window_eligible_patents)}
                        THEN 'REJECTED'
                    WHEN median_forward_citations_3y IS NULL
                      OR zero_citation_share_3y IS NULL
                      OR expected_percentile IS NULL
                        THEN 'NOT_EVALUABLE'
                    WHEN median_forward_citations_3y
                              <= {float(max_median_forward_citations)}
                     AND zero_citation_share_3y
                              >= {float(min_zero_citation_share)}
                     AND expected_percentile
                              <= {float(max_low_citation_percentile)}
                        THEN 'NUMERIC_PASS'
                    ELSE 'REJECTED'
                END AS expected_status,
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
                    CASE WHEN expected_percentile
                                   > {float(max_low_citation_percentile)}
                         THEN 'CITATION_PERCENTILE_TOO_HIGH' END,
                    CASE WHEN expected_peer_count <= 1
                         THEN 'ORIGIN_YEAR_PEER_SET_TOO_SMALL' END,
                    CASE WHEN median_forward_citations_3y IS NULL
                               OR zero_citation_share_3y IS NULL
                         THEN 'MISSING_CITATION_METRICS' END
                ) AS expected_reason_codes
            FROM scored;
            """
        )

        if con.execute(
            """
            SELECT count(*)
            FROM ranking AS reported
            FULL OUTER JOIN expected_ranking AS expected
              USING (code_a, code_b)
            WHERE reported.code_a IS NULL
               OR expected.code_a IS NULL
               OR reported.origin_year
                    IS DISTINCT FROM expected.expected_origin_year
               OR reported.origin_year_peer_count
                    IS DISTINCT FROM expected.expected_peer_count
               OR reported.low_citation_percentile
                    IS DISTINCT FROM expected.expected_percentile
               OR reported.numeric_status
                    IS DISTINCT FROM expected.expected_status
               OR reported.numeric_reason_codes
                    IS DISTINCT FROM expected.expected_reason_codes
            """
        ).fetchone()[0]:
            issues.append("RANKING_RECOMPUTE_MISMATCH")

        if con.execute(
            """
            SELECT count(*) FROM ranking
            WHERE numeric_status NOT IN ('NUMERIC_PASS', 'REJECTED', 'NOT_EVALUABLE')
               OR numeric_status IS NULL
            """
        ).fetchone()[0]:
            issues.append("UNKNOWN_NUMERIC_STATUS")
    finally:
        con.close()
    return issues
