from __future__ import annotations

from datetime import date
import os
from pathlib import Path
from uuid import uuid4

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .gates import (
    PairDecision,
    PairEvidence,
    RunSummary,
    ScreeningThresholds,
    evaluate_pair,
    summarize_run,
)


OUTPUT_FILES = (
    "pair-stats.parquet",
    "pair-gate-ledger.parquet",
    "young-large-single-pairs.parquet",
    "recent-large-history-hold.parquet",
    "early-domains-now-mature.parquet",
    "single-pair-scale-watchlist.parquet",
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


def _write_rows_no_replace(rows: list[dict[str, object]], output: Path) -> None:
    if output.exists():
        raise FileExistsError(output)
    schema = pa.schema(
        [
            ("code_a", pa.string()),
            ("code_b", pa.string()),
            ("origin_date", pa.date32()),
            ("pair_grant_count", pa.int64()),
            ("code_a_first_observed_date", pa.date32()),
            ("code_b_first_observed_date", pa.date32()),
            ("code_a_prior_grant_count", pa.int64()),
            ("code_b_prior_grant_count", pa.int64()),
            ("citation_member_count", pa.int64()),
            ("citation_nonnull_count", pa.int64()),
            ("citation_unknown_count", pa.int64()),
            ("citation_gt5_count", pa.int64()),
            ("citation_gt5_share_all", pa.float64()),
            ("citation_gt5_share_known", pa.float64()),
            ("citation_p90_known", pa.float64()),
            ("citation_max_known", pa.int64()),
            ("pair_status", pa.string()),
            ("citation_status", pa.string()),
            ("citation_blocking", pa.bool_()),
            ("structural_reasons", pa.list_(pa.string())),
        ]
    )
    table = pa.Table.from_pylist(rows, schema=schema)
    temporary = output.with_name(f".{output.name}.{uuid4().hex}.tmp")
    try:
        pq.write_table(table, temporary, compression="zstd")
        os.link(temporary, output, follow_symlinks=False)
    finally:
        temporary.unlink(missing_ok=True)


def run_single_pair_screen(
    *,
    patent_clock_path: Path,
    patent_ipc_path: Path,
    output_root: Path,
    thresholds: ScreeningThresholds,
) -> RunSummary:
    """Build single-pair statistics and classify recent or early large pairs."""

    patent_clock_path = Path(patent_clock_path).resolve(strict=True)
    patent_ipc_path = Path(patent_ipc_path).resolve(strict=True)
    output_root = Path(output_root)
    existing = [output_root / name for name in OUTPUT_FILES if (output_root / name).exists()]
    if existing:
        raise FileExistsError(f"refusing to overwrite outputs: {existing}")
    output_root.mkdir(parents=True, exist_ok=True)
    scratch = output_root / ".duckdb-tmp"
    scratch.mkdir(exist_ok=True)

    connection = duckdb.connect()
    origin_end = thresholds.origin_end or date.max
    try:
        connection.execute("SET threads = 6")
        connection.execute("SET memory_limit = '8GB'")
        connection.execute(f"SET temp_directory = '{_sql_path(scratch)}'")
        connection.execute("SET max_temp_directory_size = '80GB'")
        connection.execute("SET preserve_insertion_order = false")
        connection.execute(
            f"""
            CREATE VIEW grants AS
            SELECT * FROM read_parquet('{_sql_path(patent_clock_path)}');
            CREATE VIEW patent_ipc AS
            SELECT * FROM read_parquet('{_sql_path(patent_ipc_path)}');

            CREATE TABLE pair_stats AS
            SELECT
                left_ipc.ipc_main_group AS code_a,
                right_ipc.ipc_main_group AS code_b,
                min(grants.filing_date) AS origin_date,
                count(*)::BIGINT AS pair_grant_count
            FROM patent_ipc AS left_ipc
            INNER JOIN patent_ipc AS right_ipc
                ON left_ipc.patent_id = right_ipc.patent_id
               AND left_ipc.ipc_main_group < right_ipc.ipc_main_group
            INNER JOIN grants
                ON grants.patent_id = left_ipc.patent_id
            GROUP BY 1, 2;

            CREATE TABLE target_pairs AS
            SELECT * FROM pair_stats
            WHERE (
                    origin_date >= DATE '{thresholds.origin_start.isoformat()}'
                AND origin_date <= DATE '{origin_end.isoformat()}'
                AND pair_grant_count >= {thresholds.watchlist_pair_grants}
            ) OR (
                    origin_date < DATE '{thresholds.origin_start.isoformat()}'
                AND pair_grant_count >= {thresholds.min_pair_grants}
            );

            CREATE TABLE target_component_events AS
            SELECT p.code_a, p.code_b, 'A' AS side, p.origin_date,
                   i.patent_id, g.filing_date
            FROM target_pairs p
            INNER JOIN patent_ipc i ON i.ipc_main_group = p.code_a
            INNER JOIN grants g USING (patent_id)
            UNION ALL
            SELECT p.code_a, p.code_b, 'B' AS side, p.origin_date,
                   i.patent_id, g.filing_date
            FROM target_pairs p
            INNER JOIN patent_ipc i ON i.ipc_main_group = p.code_b
            INNER JOIN grants g USING (patent_id);

            CREATE TABLE target_history AS
            SELECT code_a, code_b,
                   min(filing_date) FILTER (WHERE side = 'A')
                       AS code_a_first_observed_date,
                   min(filing_date) FILTER (WHERE side = 'B')
                       AS code_b_first_observed_date,
                   count(*) FILTER (
                       WHERE side = 'A' AND filing_date < origin_date
                   )::BIGINT AS code_a_prior_grant_count,
                   count(*) FILTER (
                       WHERE side = 'B' AND filing_date < origin_date
                   )::BIGINT AS code_b_prior_grant_count
            FROM target_component_events
            GROUP BY code_a, code_b;

            CREATE TABLE target_members AS
            SELECT p.code_a, p.code_b, g.patent_id,
                   g.forward_citation_count
            FROM target_pairs p
            INNER JOIN patent_ipc a ON a.ipc_main_group = p.code_a
            INNER JOIN patent_ipc b
                ON b.patent_id = a.patent_id
               AND b.ipc_main_group = p.code_b
            INNER JOIN grants g ON g.patent_id = a.patent_id;

            CREATE TABLE target_citations AS
            SELECT code_a, code_b,
                   count(*)::BIGINT AS citation_member_count,
                   count(forward_citation_count)::BIGINT
                       AS citation_nonnull_count,
                   count(*) FILTER (WHERE forward_citation_count IS NULL)::BIGINT
                       AS citation_unknown_count,
                   count(*) FILTER (WHERE forward_citation_count > 5)::BIGINT
                       AS citation_gt5_count,
                   quantile_disc(forward_citation_count, 0.9)
                       AS citation_p90_known,
                   max(forward_citation_count)::BIGINT AS citation_max_known
            FROM target_members
            GROUP BY code_a, code_b;

            CREATE TABLE target_evidence AS
            SELECT p.*, h.* EXCLUDE (code_a, code_b),
                   c.* EXCLUDE (code_a, code_b)
            FROM target_pairs p
            INNER JOIN target_history h USING (code_a, code_b)
            INNER JOIN target_citations c USING (code_a, code_b);
            """
        )
        target_count_mismatch = connection.execute(
            """
            SELECT count(*) FROM target_evidence
            WHERE pair_grant_count <> citation_member_count
            """
        ).fetchone()[0]
        duplicate_target_members = connection.execute(
            """
            SELECT count(*) - count(DISTINCT (code_a, code_b, patent_id))
            FROM target_members
            """
        ).fetchone()[0]
        if target_count_mismatch or duplicate_target_members:
            raise RuntimeError("target pair membership conservation failed")

        _copy_no_replace(
            connection,
            "SELECT * FROM pair_stats",
            output_root / "pair-stats.parquet",
        )
        columns = [description[0] for description in connection.execute(
            "SELECT * FROM target_evidence LIMIT 0"
        ).description]
        evidence_rows = [
            dict(zip(columns, row, strict=True))
            for row in connection.execute("SELECT * FROM target_evidence").fetchall()
        ]
    finally:
        connection.close()

    published: list[dict[str, object]] = []
    decisions: list[PairDecision] = []
    for row in evidence_rows:
        evidence = PairEvidence(
            code_a=row["code_a"],
            code_b=row["code_b"],
            origin_date=row["origin_date"],
            pair_grant_count=row["pair_grant_count"],
            code_a_first_observed_date=row["code_a_first_observed_date"],
            code_b_first_observed_date=row["code_b_first_observed_date"],
            code_a_prior_grant_count=row["code_a_prior_grant_count"],
            code_b_prior_grant_count=row["code_b_prior_grant_count"],
            citation_member_count=row["citation_member_count"],
            citation_nonnull_count=row["citation_nonnull_count"],
            citation_gt5_count=row["citation_gt5_count"],
            citation_p90=(
                float(row["citation_p90_known"])
                if row["citation_p90_known"] is not None
                else None
            ),
        )
        decision = evaluate_pair(evidence, thresholds)
        decisions.append(decision)
        known = row["citation_nonnull_count"]
        published.append(
            {
                **row,
                "citation_gt5_share_all": (
                    row["citation_gt5_count"] / row["citation_member_count"]
                    if row["citation_member_count"]
                    else None
                ),
                "citation_gt5_share_known": (
                    row["citation_gt5_count"] / known if known else None
                ),
                "pair_status": decision.pair_status,
                "citation_status": decision.citation_status,
                "citation_blocking": decision.citation_blocking,
                "structural_reasons": list(decision.structural_reasons),
            }
        )

    published.sort(key=lambda row: (row["origin_date"], row["code_a"], row["code_b"]))
    _write_rows_no_replace(published, output_root / "pair-gate-ledger.parquet")
    for status, filename in (
        ("YOUNG_LARGE_SINGLE_PAIR_CANDIDATE", "young-large-single-pairs.parquet"),
        (
            "RECENT_LARGE_SINGLE_PAIR_HISTORY_HOLD",
            "recent-large-history-hold.parquet",
        ),
        ("EARLY_DOMAIN_NOW_MATURE", "early-domains-now-mature.parquet"),
        ("SINGLE_PAIR_SCALE_WATCHLIST", "single-pair-scale-watchlist.parquet"),
    ):
        _write_rows_no_replace(
            [row for row in published if row["pair_status"] == status],
            output_root / filename,
        )
    return summarize_run(tuple(decisions))
