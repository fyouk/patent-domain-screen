from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Iterable

import duckdb

from .config import PipelineConfig


STAGE_OUTPUTS = {
    "universe": (
        "universe_docs.parquet",
        "doc_ipc.parquet",
        "code_version.parquet",
        "universe_stats.json",
    ),
    "pairs": (
        "pair_members.parquet",
        "pair_stats.parquet",
        "pair_stats_extra.json",
    ),
    "citations": ("member_observed_fc.parquet", "citation_stats.json"),
    "gates": (
        "candidate_pairs.parquet",
        "candidate_membership.parquet",
        "ranking.parquet",
        "gate_counts.json",
        "shortlist.json",
    ),
}


def _sql_path(path: Path) -> str:
    return str(path.resolve()).replace("'", "''")


def _date_literal(value: date) -> str:
    return value.isoformat()


def _parquet_paths(roots: Iterable[Path], filename: str) -> list[Path]:
    paths: set[Path] = set()
    for root in roots:
        paths.update(
            path.resolve()
            for path in root.glob(f"release_date=*/batches/*/*/{filename}")
            if path.is_file()
        )
    result = sorted(paths)
    if not result:
        raise FileNotFoundError(
            f"no {filename} files found below: "
            + ", ".join(str(root) for root in roots)
        )
    return result


def _read_parquet_view(
    connection: duckdb.DuckDBPyConnection,
    view_name: str,
    paths: Iterable[Path],
) -> None:
    literals = ", ".join(f"'{_sql_path(path)}'" for path in paths)
    connection.execute(
        f"CREATE VIEW {view_name} AS SELECT * FROM read_parquet([{literals}])"
    )


def _prepare_stage(config: PipelineConfig, stage: str) -> Path:
    output_root = config.output_root
    output_root.mkdir(parents=True, exist_ok=True)
    existing = [
        output_root / filename
        for filename in STAGE_OUTPUTS[stage]
        if (output_root / filename).exists()
    ]
    if existing:
        raise FileExistsError(
            f"refusing to overwrite {stage} outputs: "
            + ", ".join(str(path) for path in existing)
        )
    return output_root


def _copy_query(
    connection: duckdb.DuckDBPyConnection, query: str, target: Path
) -> None:
    connection.execute(
        f"COPY ({query}) TO '{_sql_path(target)}' (FORMAT PARQUET)"
    )


def _write_json(target: Path, payload: object) -> None:
    with target.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, default=str)
        handle.write("\n")


def build_universe(config: PipelineConfig) -> dict[str, int]:
    config = config.validated()
    output_root = _prepare_stage(config, "universe")
    docs = _parquet_paths((config.input_root,), "documents.parquet")
    ipc = _parquet_paths((config.input_root,), "ipc_observations.parquet")
    statuses = _parquet_paths((config.input_root,), "record_status.parquet")
    connection = duckdb.connect()
    try:
        _read_parquet_view(connection, "docs", docs)
        _read_parquet_view(connection, "ipc", ipc)
        _read_parquet_view(connection, "record_status", statuses)
        connection.execute(
            f"""
            CREATE TABLE universe_raw AS
            SELECT d.source_record_id, d.grant_publication_id,
                   d.application_id_standard, d.grant_publication_date,
                   d.filing_date, d.title, d.package_date, d.release_date
            FROM docs d
            JOIN record_status s USING (source_record_id)
            WHERE d.legal_type = 'invention'
              AND s.record_status = 'PARSE_PASS'
              AND d.grant_publication_id IS NOT NULL
              AND regexp_full_match(d.grant_publication_id, '^CN[0-9]{{9}}[A-Z]$')
              AND d.grant_publication_date BETWEEN DATE '{_date_literal(config.start_date)}'
                  AND DATE '{_date_literal(config.end_date)}'
            """
        )
        connection.execute(
            """
            CREATE TABLE universe AS
            SELECT source_record_id, grant_publication_id,
                   application_id_standard, grant_publication_date,
                   filing_date, title, package_date, release_date
            FROM (
                SELECT *, row_number() OVER (
                    PARTITION BY grant_publication_id
                    ORDER BY grant_publication_date, package_date, source_record_id
                ) AS row_number
                FROM universe_raw
            )
            WHERE row_number = 1
            """
        )
        connection.execute(
            """
            CREATE TABLE doc_ipc AS
            SELECT DISTINCT u.grant_publication_id,
                            u.grant_publication_date,
                            i.ipc_main_group,
                            i.ipc_version_date
            FROM universe u
            JOIN ipc i USING (source_record_id)
            WHERE regexp_full_match(i.ipc_main_group, '^[A-H][0-9]{2}[A-Z][0-9]{1,4}$')
            """
        )
        connection.execute(
            """
            CREATE TABLE code_version AS
            SELECT i.ipc_main_group,
                   min(i.ipc_version_date) AS min_version_date,
                   max(i.ipc_version_date) AS max_version_date,
                   count(*) AS observation_rows,
                   count(DISTINCT u.grant_publication_id) AS grant_count
            FROM universe u
            JOIN ipc i USING (source_record_id)
            WHERE regexp_full_match(i.ipc_main_group, '^[A-H][0-9]{2}[A-Z][0-9]{1,4}$')
            GROUP BY i.ipc_main_group
            """
        )
        stats = {
            "universe_rows": connection.execute(
                "SELECT count(*) FROM universe"
            ).fetchone()[0],
            "doc_ipc_rows": connection.execute(
                "SELECT count(*) FROM doc_ipc"
            ).fetchone()[0],
            "distinct_ipc_codes": connection.execute(
                "SELECT count(DISTINCT ipc_main_group) FROM doc_ipc"
            ).fetchone()[0],
        }
        _copy_query(
            connection,
            "SELECT * FROM universe",
            output_root / "universe_docs.parquet",
        )
        _copy_query(
            connection,
            "SELECT * FROM doc_ipc",
            output_root / "doc_ipc.parquet",
        )
        _copy_query(
            connection,
            "SELECT * FROM code_version",
            output_root / "code_version.parquet",
        )
        _write_json(output_root / "universe_stats.json", stats)
        return stats
    finally:
        connection.close()


def build_pairs(config: PipelineConfig) -> dict[str, int]:
    config = config.validated()
    output_root = _prepare_stage(config, "pairs")
    connection = duckdb.connect()
    try:
        _read_parquet_view(
            connection, "universe", (output_root / "universe_docs.parquet",)
        )
        _read_parquet_view(connection, "doc_ipc", (output_root / "doc_ipc.parquet",))
        connection.execute(
            """
            CREATE TABLE pair_members AS
            SELECT a.ipc_main_group AS code_a,
                   b.ipc_main_group AS code_b,
                   a.grant_publication_id,
                   a.grant_publication_date
            FROM doc_ipc a
            JOIN doc_ipc b
              ON b.grant_publication_id = a.grant_publication_id
            WHERE a.ipc_main_group < b.ipc_main_group
            """
        )
        connection.execute(
            """
            CREATE TABLE pair_stats AS
            WITH pair_base AS (
                SELECT code_a, code_b,
                       min(grant_publication_date::DATE) AS origin_date,
                       count(DISTINCT grant_publication_id) AS n_members
                FROM pair_members
                GROUP BY code_a, code_b
            )
            SELECT p.code_a, p.code_b, p.origin_date, p.n_members,
                   count(DISTINCT m.grant_publication_id)
                       FILTER (WHERE m.grant_publication_date::DATE = p.origin_date)
                       AS origin_count,
                   count(DISTINCT m.grant_publication_id)
                       FILTER (WHERE m.grant_publication_date::DATE > p.origin_date)
                       AS follow_on_count,
                   (SELECT min(u.grant_publication_date::DATE)
                    FROM doc_ipc u WHERE u.ipc_main_group = p.code_a)
                       AS code_a_first_observed,
                   (SELECT min(u.grant_publication_date::DATE)
                    FROM doc_ipc u WHERE u.ipc_main_group = p.code_b)
                       AS code_b_first_observed,
                   (SELECT count(DISTINCT u.grant_publication_id)
                    FROM doc_ipc u
                    WHERE u.ipc_main_group = p.code_a
                      AND u.grant_publication_date::DATE < p.origin_date)
                       AS code_a_prior_patents,
                   (SELECT count(DISTINCT u.grant_publication_id)
                    FROM doc_ipc u
                    WHERE u.ipc_main_group = p.code_b
                      AND u.grant_publication_date::DATE < p.origin_date)
                       AS code_b_prior_patents
            FROM pair_base p
            JOIN pair_members m USING (code_a, code_b)
            GROUP BY ALL
            """
        )
        stats = {
            "pair_members_rows": connection.execute(
                "SELECT count(*) FROM pair_members"
            ).fetchone()[0],
            "distinct_pairs": connection.execute(
                "SELECT count(*) FROM pair_stats"
            ).fetchone()[0],
        }
        _copy_query(
            connection,
            "SELECT * FROM pair_members",
            output_root / "pair_members.parquet",
        )
        _copy_query(
            connection,
            "SELECT * FROM pair_stats",
            output_root / "pair_stats.parquet",
        )
        _write_json(output_root / "pair_stats_extra.json", stats)
        return stats
    finally:
        connection.close()


def build_citations(config: PipelineConfig) -> dict[str, int]:
    config = config.validated()
    output_root = _prepare_stage(config, "citations")
    citation_paths = _parquet_paths(config.citation_roots, "citation_observations.parquet")
    connection = duckdb.connect()
    try:
        _read_parquet_view(
            connection, "universe", (output_root / "universe_docs.parquet",)
        )
        _read_parquet_view(connection, "citations", citation_paths)
        connection.execute(
            """
            CREATE TABLE edges AS
            SELECT DISTINCT u.grant_publication_id AS citing_id,
                            u.grant_publication_date AS citing_date,
                            'CN' || c.cited_document_number || c.cited_kind AS cited_key
            FROM citations c
            JOIN universe u USING (source_record_id)
            WHERE c.cited_country = 'CN'
              AND regexp_full_match(c.cited_document_number, '^[0-9]{9}$')
              AND c.cited_kind IS NOT NULL
            """
        )
        connection.execute(
            """
            CREATE TABLE member_observed_fc AS
            SELECT u.grant_publication_id,
                   count(DISTINCT e.citing_id) AS observed_fc
            FROM universe u
            LEFT JOIN edges e
              ON e.cited_key = u.grant_publication_id
             AND e.citing_date >= u.grant_publication_date
            GROUP BY u.grant_publication_id
            """
        )
        stats = {
            "citation_rows": connection.execute(
                "SELECT count(*) FROM citations"
            ).fetchone()[0],
            "distinct_edges": connection.execute(
                "SELECT count(*) FROM edges"
            ).fetchone()[0],
            "cited_at_least_once": connection.execute(
                "SELECT count(*) FROM member_observed_fc WHERE observed_fc > 0"
            ).fetchone()[0],
        }
        _copy_query(
            connection,
            "SELECT * FROM member_observed_fc",
            output_root / "member_observed_fc.parquet",
        )
        _write_json(output_root / "citation_stats.json", stats)
        return stats
    finally:
        connection.close()


def build_gates(config: PipelineConfig) -> dict[str, int]:
    config = config.validated()
    output_root = _prepare_stage(config, "gates")
    connection = duckdb.connect()
    try:
        _read_parquet_view(connection, "pair_stats", (output_root / "pair_stats.parquet",))
        _read_parquet_view(
            connection, "pair_members", (output_root / "pair_members.parquet",)
        )
        _read_parquet_view(
            connection,
            "member_fc",
            (output_root / "member_observed_fc.parquet",),
        )
        subclass_gate = (
            "AND substr(code_a, 1, 4) <> substr(code_b, 1, 4)"
            if config.require_different_subclass
            else ""
        )
        connection.execute(
            f"""
            CREATE TABLE candidate_pairs AS
            SELECT * FROM pair_stats
            WHERE n_members >= {config.min_members}
              AND follow_on_count >= {config.min_follow_on}
              AND code_a_prior_patents >= {config.min_prior_patents}
              AND code_b_prior_patents >= {config.min_prior_patents}
              AND origin_date >= DATE '{_date_literal(config.min_origin_date)}'
              {subclass_gate}
            """
        )
        connection.execute(
            """
            CREATE TABLE candidate_metrics AS
            SELECT c.code_a, c.code_b, c.origin_date, c.n_members,
                   c.origin_count, c.follow_on_count,
                   c.code_a_first_observed, c.code_b_first_observed,
                   c.code_a_prior_patents, c.code_b_prior_patents,
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY f.observed_fc)
                       AS median_observed_fc,
                   avg(CASE WHEN f.observed_fc = 0 THEN 1.0 ELSE 0.0 END)
                       AS zero_fc_share,
                   max(f.observed_fc) AS max_observed_fc,
                   sum(f.observed_fc) AS total_observed_fc
            FROM candidate_pairs c
            JOIN pair_members m USING (code_a, code_b)
            JOIN member_fc f ON f.grant_publication_id = m.grant_publication_id
            GROUP BY ALL
            """
        )
        connection.execute(
            f"""
            CREATE TABLE ranking AS
            SELECT *, row_number() OVER (
                ORDER BY median_observed_fc ASC, zero_fc_share DESC,
                         n_members DESC, origin_date ASC, code_a ASC, code_b ASC
            ) AS rank
            FROM candidate_metrics
            WHERE median_observed_fc <= {config.max_median_observed_fc}
              AND zero_fc_share >= {config.min_zero_fc_share}
            """
        )
        connection.execute(
            """
            CREATE TABLE ranked_members AS
            SELECT r.code_a, r.code_b, r.rank,
                   m.grant_publication_id, m.grant_publication_date,
                   f.observed_fc
            FROM ranking r
            JOIN pair_members m USING (code_a, code_b)
            JOIN member_fc f ON f.grant_publication_id = m.grant_publication_id
            """
        )
        counts = {
            "total_pairs": connection.execute(
                "SELECT count(*) FROM pair_stats"
            ).fetchone()[0],
            "candidate_pairs": connection.execute(
                "SELECT count(*) FROM candidate_pairs"
            ).fetchone()[0],
            "numeric_pass_pairs": connection.execute(
                "SELECT count(*) FROM ranking"
            ).fetchone()[0],
        }
        shortlist = connection.execute(
            "SELECT * FROM ranking ORDER BY rank LIMIT 10"
        ).fetchall()
        columns = [row[0] for row in connection.execute("DESCRIBE ranking").fetchall()]
        shortlist_payload = [
            {key: str(value) if isinstance(value, date) else value for key, value in zip(columns, row)}
            for row in shortlist
        ]
        _copy_query(
            connection,
            "SELECT * FROM candidate_pairs",
            output_root / "candidate_pairs.parquet",
        )
        _copy_query(
            connection,
            "SELECT * FROM ranked_members",
            output_root / "candidate_membership.parquet",
        )
        _copy_query(
            connection,
            "SELECT * FROM ranking",
            output_root / "ranking.parquet",
        )
        _write_json(output_root / "gate_counts.json", counts)
        _write_json(output_root / "shortlist.json", shortlist_payload)
        return counts
    finally:
        connection.close()


def run_all(config: PipelineConfig) -> dict[str, object]:
    config = config.validated()
    universe = build_universe(config)
    pairs = build_pairs(config)
    citations = build_citations(config)
    gates = build_gates(config)
    return {
        "status": "PASS",
        "candidate_count": gates["numeric_pass_pairs"],
        "universe": universe,
        "pairs": pairs,
        "citations": citations,
        "gates": gates,
    }
