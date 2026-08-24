"""Bind and validate the manually selected target-domain candidate artifacts."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import statistics
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import pyarrow.parquet as pq

from .validation import validate_output_directory


SELECTION_MANIFEST_NAME = "selection-manifest.json"
SELECTION_SPEC_VERSION = "pilot-v0.1-selection-v1"
TARGET_CODE_A = "H02K33"
TARGET_CODE_B = "H04N5"
TARGET_LABEL_EN = (
    "Electromagnetic motion actuation in camera and imaging-optics systems"
)
TARGET_LABEL_ZH = "相机与成像光学系统中的电磁运动致动专利集合"
BOUNDARY_RULE_VERSION = "dd1-ipc-pair-plus-dd3-functional-exclusion-v1"
EXPECTED_EXCLUDED_PATENT_IDS = ("11405718",)
INTERPRETATION_STATUS = (
    "BOUNDARY_AUDITED_CANDIDATE_TARGET_DOMAIN; US grant-level pilot; "
    "family dedup pending"
)
BOUNDARY_DECISION = (
    "H02K33 x H04N5 seed, excluding US11405718 under DD3 because the claimed "
    "inventive focus is acoustic noise isolation rather than optical motion "
    "actuation"
)

SELECTION_OUTPUT_FILES = (
    "selected_target_domain_members.parquet",
    "selected_target_domain_members.csv",
    "selected_target_domain_core.parquet",
    "selected_target_domain_core.csv",
    "selected_target_domain_metrics.json",
    "selected_target_domain_boundary_sample.csv",
)
SELECTION_EVIDENCE_FILES = (
    "candidate_membership_pre_citation.parquet",
    "candidate_member_citation_metrics.parquet",
    "candidate_ranking.parquet",
    "run-manifest.json",
)
SELECTION_SUPPORT_PATHS = (
    "04-experiment/sql/export-selected-target.sql",
    "05-writing/目标专利域识别报告.md",
)
RANKING_FIELDS = (
    "code_a",
    "code_b",
    "origin_date",
    "patent_count",
    "origin_patent_count",
    "follow_on_patent_count",
    "code_a_first_observed_date",
    "code_b_first_observed_date",
    "code_a_prior_patent_count",
    "code_b_prior_patent_count",
    "eligible_patent_count",
    "mean_forward_citations_3y",
    "median_forward_citations_3y",
    "p90_forward_citations_3y",
    "zero_citation_share_3y",
    "origin_year",
    "origin_year_peer_count",
    "low_citation_percentile",
    "meets_scale_20",
    "meets_primary_scale_30",
    "meets_scale_50",
    "meets_scale_100",
    "numeric_status",
    "numeric_reason_codes",
)
SELECTION_METRIC_EXTRA_FIELDS = (
    "interpretation_status",
    "boundary_decision",
    "systematic_full_text_sample_count",
    "systematic_sample_in_count",
    "systematic_sample_adjacent_count",
    "systematic_sample_out_count",
    "exported_member_count",
    "distinct_title_count",
    "exported_origin_patent_count",
    "exported_complete_window_count",
    "h02k33_invention_information_count",
    "h04n5_invention_information_count",
    "both_codes_invention_information_count",
    "preliminary_audited_core_count",
    "core_complete_window_count",
    "core_mean_forward_citations_3y",
    "core_median_forward_citations_3y",
    "core_p90_forward_citations_3y",
    "core_zero_citation_share_3y",
    "largest_exact_title_cluster",
)
FLOAT_RANKING_FIELDS = (
    "mean_forward_citations_3y",
    "median_forward_citations_3y",
    "zero_citation_share_3y",
    "low_citation_percentile",
)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sql_path(path: Path) -> str:
    return str(Path(path).resolve()).replace("'", "''")


def _descriptor(path: Path) -> dict[str, int | str]:
    descriptor: dict[str, int | str] = {
        "bytes": path.stat().st_size,
        "sha256": _file_sha256(path),
    }
    if path.suffix == ".parquet":
        descriptor["rows"] = pq.ParquetFile(path).metadata.num_rows
    elif path.suffix == ".csv":
        with path.open(encoding="utf-8", newline="") as source:
            descriptor["rows"] = sum(1 for _ in csv.DictReader(source))
    elif path.suffix == ".json" and path.name != "run-manifest.json":
        with path.open(encoding="utf-8") as source:
            payload = json.load(source)
        descriptor["rows"] = len(payload) if isinstance(payload, list) else 1
    return descriptor


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
        delete=False,
    )
    temporary_path = Path(handle.name)
    try:
        with handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise


def _required_paths(
    *, project_root: Path, output_dir: Path
) -> tuple[dict[str, Path], dict[str, Path], dict[str, Path]]:
    outputs = {
        filename: output_dir / filename for filename in SELECTION_OUTPUT_FILES
    }
    evidence = {
        filename: output_dir / filename for filename in SELECTION_EVIDENCE_FILES
    }
    support = {
        relative: project_root / relative for relative in SELECTION_SUPPORT_PATHS
    }
    return outputs, evidence, support


def write_selection_manifest(
    *,
    project_root: Path,
    output_dir: Path,
    overwrite: bool = False,
) -> Path:
    """Atomically bind the selected seed, audited core, and supporting evidence."""

    project_root = Path(project_root).resolve()
    output_dir = Path(output_dir).resolve()
    manifest_path = output_dir / SELECTION_MANIFEST_NAME
    if manifest_path.exists() and not overwrite:
        raise FileExistsError(manifest_path)

    outputs, evidence, support = _required_paths(
        project_root=project_root,
        output_dir=output_dir,
    )
    missing = [
        str(path)
        for path in (*outputs.values(), *evidence.values(), *support.values())
        if not path.is_file()
    ]
    if missing:
        raise FileNotFoundError(
            "cannot publish selection manifest; missing files: "
            + ", ".join(missing)
        )

    payload = {
        "schema_version": 1,
        "spec_version": SELECTION_SPEC_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "selection": {
            "code_a": TARGET_CODE_A,
            "code_b": TARGET_CODE_B,
            "candidate_domain_label_en": TARGET_LABEL_EN,
            "candidate_domain_label_zh": TARGET_LABEL_ZH,
            "boundary_rule_version": BOUNDARY_RULE_VERSION,
            "excluded_patent_ids": list(EXPECTED_EXCLUDED_PATENT_IDS),
            "interpretation_status": INTERPRETATION_STATUS,
        },
        "outputs": {
            filename: _descriptor(path) for filename, path in outputs.items()
        },
        "evidence": {
            filename: _descriptor(path) for filename, path in evidence.items()
        },
        "support": {
            relative: _descriptor(path) for relative, path in support.items()
        },
    }
    _atomic_write_json(manifest_path, payload)
    return manifest_path


def _append_descriptor_issues(
    issues: list[str],
    *,
    reported: object,
    expected_paths: dict[str, Path],
    missing_code: str,
    mismatch_code: str,
) -> None:
    if not isinstance(reported, dict):
        issues.append(f"{missing_code}:DESCRIPTOR_MAP")
        return
    expected_names = set(expected_paths)
    reported_names = set(reported)
    for name in sorted(expected_names - reported_names):
        issues.append(f"{missing_code}:{name}")
    for name in sorted(reported_names - expected_names):
        issues.append(f"SELECTION_MANIFEST_UNEXPECTED_FILE:{name}")
    for name in sorted(expected_names & reported_names):
        path = expected_paths[name]
        if not path.is_file():
            issues.append(f"{missing_code}:{name}")
            continue
        try:
            actual = _descriptor(path)
        except (OSError, ValueError, json.JSONDecodeError):
            issues.append(f"{mismatch_code}:{name}")
            continue
        if reported[name] != actual:
            issues.append(f"{mismatch_code}:{name}")


def _read_csv_ids(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    return [row.get("patent_id", "") for row in rows], rows


def _normalize_scalar(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    text = str(value)
    if text.lower() in {"true", "false"}:
        return text.lower()
    return text


def _normalized_rows(rows: list[dict[str, object]]) -> list[dict[str, str]]:
    return sorted(
        (
            {key: _normalize_scalar(value) for key, value in row.items()}
            for row in rows
        ),
        key=lambda row: row.get("patent_id", ""),
    )


def _numbers_match(left: object, right: object, tolerance: float = 1e-12) -> bool:
    if left is None or right is None:
        return left is None and right is None
    try:
        left_float = float(left)
        right_float = float(right)
    except (TypeError, ValueError):
        return left == right
    return math.isclose(left_float, right_float, rel_tol=0.0, abs_tol=tolerance)


def _quantile_disc_90(values: list[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(0.90 * len(ordered)) - 1]


def _validate_semantics(
    *, project_root: Path, output_dir: Path
) -> list[str]:
    issues: list[str] = []

    source_path = output_dir / "candidate_membership_pre_citation.parquet"
    member_metrics_path = output_dir / "candidate_member_citation_metrics.parquet"
    ranking_path = output_dir / "candidate_ranking.parquet"
    seed_path = output_dir / "selected_target_domain_members.parquet"
    core_path = output_dir / "selected_target_domain_core.parquet"
    patent_ipc_path = (
        project_root
        / "03-data/processed/pv-2024-12-31/v1/patent_ipc_main_group.parquet"
    )
    try:
        con = duckdb.connect()
        con.execute(
            f"""
            CREATE VIEW source_membership AS
            SELECT * FROM read_parquet('{_sql_path(source_path)}');
            CREATE VIEW ranking AS
            SELECT * FROM read_parquet('{_sql_path(ranking_path)}');
            CREATE VIEW member_metrics AS
            SELECT * FROM read_parquet('{_sql_path(member_metrics_path)}');
            CREATE VIEW seed AS
            SELECT * FROM read_parquet('{_sql_path(seed_path)}');
            CREATE VIEW core AS
            SELECT * FROM read_parquet('{_sql_path(core_path)}');
            CREATE VIEW evidence_patent_ipc AS
            SELECT patent_id, ipc_main_group, has_inventive, has_additional
            FROM read_parquet('{_sql_path(patent_ipc_path)}');
            """,
        )
    except (duckdb.Error, OSError):
        return ["SELECTION_PARQUET_UNREADABLE"]

    try:
        target_filter = (
            f"code_a = '{TARGET_CODE_A}' AND code_b = '{TARGET_CODE_B}'"
        )
        if con.execute(
            f"SELECT count(*) FROM ranking WHERE {target_filter}"
        ).fetchone()[0] != 1:
            issues.append("SELECTION_RANKING_TARGET_INVALID")

        if con.execute(
            f"SELECT count(*) FROM seed WHERE NOT ({target_filter})"
        ).fetchone()[0]:
            issues.append("SELECTION_SEED_PAIR_MISMATCH")

        if con.execute(
            """
            SELECT count(*) FROM (
                SELECT patent_id, count(*) AS n
                FROM seed GROUP BY patent_id HAVING n <> 1
            )
            """
        ).fetchone()[0]:
            issues.append("SELECTION_SEED_KEY_INVALID")

        if con.execute(
            f"""
            SELECT count(*) FROM (
                (
                    SELECT patent_id FROM source_membership
                    WHERE {target_filter}
                    EXCEPT SELECT patent_id FROM seed
                )
                UNION ALL
                (
                    SELECT patent_id FROM seed
                    EXCEPT SELECT patent_id FROM source_membership
                    WHERE {target_filter}
                )
            )
            """
        ).fetchone()[0]:
            issues.append("SELECTION_SEED_SET_MISMATCH")

        if con.execute(
            f"""
            SELECT count(*)
            FROM seed AS selected
            INNER JOIN source_membership AS source
              USING (code_a, code_b, patent_id)
            WHERE selected.filing_date IS DISTINCT FROM source.filing_date
               OR selected.grant_date IS DISTINCT FROM source.patent_date
               OR selected.patent_title IS DISTINCT FROM source.patent_title
               OR selected.wipo_kind IS DISTINCT FROM source.wipo_kind
               OR selected.is_origin_patent
                    IS DISTINCT FROM source.is_origin_patent
               OR NOT ({'selected.' + target_filter.replace(' AND ', ' AND selected.')})
            """
        ).fetchone()[0]:
            issues.append("SELECTION_SEED_BASE_FIELDS_MISMATCH")

        if con.execute(
            """
            SELECT count(*)
            FROM seed AS selected
            LEFT JOIN member_metrics AS metric
              USING (code_a, code_b, patent_id)
            WHERE selected.has_complete_3y_citation_window
                    IS DISTINCT FROM (metric.patent_id IS NOT NULL)
               OR selected.forward_citations_3y
                    IS DISTINCT FROM metric.forward_citations_3y
            """
        ).fetchone()[0]:
            issues.append("SELECTION_MEMBER_CITATION_MISMATCH")

        if con.execute(
            """
            WITH actual AS (
                SELECT
                    selected.patent_id,
                    coalesce(bool_or(
                        ipc.ipc_main_group = 'H02K33'
                        AND ipc.has_inventive
                    ), false) AS h02k33_invention_information,
                    coalesce(bool_or(
                        ipc.ipc_main_group = 'H02K33'
                        AND ipc.has_additional
                    ), false) AS h02k33_non_invention_information,
                    coalesce(bool_or(
                        ipc.ipc_main_group = 'H04N5'
                        AND ipc.has_inventive
                    ), false) AS h04n5_invention_information,
                    coalesce(bool_or(
                        ipc.ipc_main_group = 'H04N5'
                        AND ipc.has_additional
                    ), false) AS h04n5_non_invention_information
                FROM seed AS selected
                LEFT JOIN evidence_patent_ipc AS ipc
                  ON ipc.patent_id = selected.patent_id
                 AND ipc.ipc_main_group IN ('H02K33', 'H04N5')
                GROUP BY selected.patent_id
            )
            SELECT count(*)
            FROM seed AS reported
            INNER JOIN actual USING (patent_id)
            WHERE reported.h02k33_invention_information
                    IS DISTINCT FROM actual.h02k33_invention_information
               OR reported.h02k33_non_invention_information
                    IS DISTINCT FROM actual.h02k33_non_invention_information
               OR reported.h04n5_invention_information
                    IS DISTINCT FROM actual.h04n5_invention_information
               OR reported.h04n5_non_invention_information
                    IS DISTINCT FROM actual.h04n5_non_invention_information
            """
        ).fetchone()[0]:
            issues.append("SELECTION_IPC_ROLE_MISMATCH")

        if con.execute(
            """
            SELECT count(*) FROM (
                (
                    SELECT patent_id FROM seed
                    WHERE included_in_preliminary_audited_core
                    EXCEPT SELECT patent_id FROM core
                )
                UNION ALL
                (
                    SELECT patent_id FROM core
                    EXCEPT SELECT patent_id FROM seed
                    WHERE included_in_preliminary_audited_core
                )
            )
            """
        ).fetchone()[0]:
            issues.append("SELECTION_CORE_SET_MISMATCH")

        if con.execute(
            """
            SELECT count(*) FROM (
                (
                    SELECT * FROM seed
                    WHERE included_in_preliminary_audited_core
                    EXCEPT ALL SELECT * FROM core
                )
                UNION ALL
                (
                    SELECT * FROM core
                    EXCEPT ALL SELECT * FROM seed
                    WHERE included_in_preliminary_audited_core
                )
            )
            """
        ).fetchone()[0]:
            issues.append("SELECTION_CORE_ROWS_MISMATCH")

        if con.execute(
            """
            SELECT count(*) FROM core
            WHERE NOT included_in_preliminary_audited_core
            """
        ).fetchone()[0]:
            issues.append("SELECTION_CORE_FLAG_INVALID")

        excluded = tuple(
            row[0]
            for row in con.execute(
                """
                SELECT patent_id FROM seed
                WHERE NOT included_in_preliminary_audited_core
                ORDER BY patent_id
                """
            ).fetchall()
        )
        if excluded != EXPECTED_EXCLUDED_PATENT_IDS:
            issues.append("SELECTION_EXCLUDED_SET_MISMATCH")

        if con.execute(
            """
            SELECT count(*) FROM seed
            WHERE candidate_domain_label_en IS DISTINCT FROM ?
               OR candidate_domain_label_zh IS DISTINCT FROM ?
               OR boundary_rule_version IS DISTINCT FROM ?
               OR boundary_audit_status IS NULL
            """,
            [TARGET_LABEL_EN, TARGET_LABEL_ZH, BOUNDARY_RULE_VERSION],
        ).fetchone()[0]:
            issues.append("SELECTION_BOUNDARY_METADATA_MISMATCH")
    except duckdb.Error:
        issues.append("SELECTION_SCHEMA_INVALID")
    finally:
        con.close()

    try:
        seed_rows = pq.read_table(seed_path).to_pylist()
        core_rows = pq.read_table(core_path).to_pylist()
        seed_ids = [str(row["patent_id"]) for row in seed_rows]
        core_ids = [str(row["patent_id"]) for row in core_rows]
        seed_csv_ids, _ = _read_csv_ids(
            output_dir / "selected_target_domain_members.csv"
        )
        _, seed_csv_rows = _read_csv_ids(
            output_dir / "selected_target_domain_members.csv"
        )
        core_csv_ids, core_csv_rows = _read_csv_ids(
            output_dir / "selected_target_domain_core.csv"
        )
        if (
            len(seed_csv_ids) != len(set(seed_csv_ids))
            or set(seed_csv_ids) != set(seed_ids)
            or _normalized_rows(seed_csv_rows) != _normalized_rows(seed_rows)
        ):
            issues.append("SELECTION_SEED_CSV_PARQUET_MISMATCH")
        if (
            len(core_csv_ids) != len(set(core_csv_ids))
            or set(core_csv_ids) != set(core_ids)
            or _normalized_rows(core_csv_rows) != _normalized_rows(core_rows)
        ):
            issues.append("SELECTION_CORE_CSV_PARQUET_MISMATCH")
    except (OSError, KeyError, ValueError):
        return issues + ["SELECTION_TABULAR_ARTIFACT_UNREADABLE"]

    try:
        with (output_dir / "selected_target_domain_metrics.json").open(
            encoding="utf-8"
        ) as source:
            metrics_payload = json.load(source)
        if not isinstance(metrics_payload, list) or len(metrics_payload) != 1:
            raise ValueError("metrics must contain exactly one row")
        metrics = metrics_payload[0]
        if not isinstance(metrics, dict):
            raise ValueError("metrics row must be an object")
        ranking_rows = pq.read_table(ranking_path).to_pylist()
        ranking_matches = [
            row
            for row in ranking_rows
            if row.get("code_a") == TARGET_CODE_A
            and row.get("code_b") == TARGET_CODE_B
        ]
        if len(ranking_matches) != 1:
            raise ValueError("ranking target must be unique")
        ranking = ranking_matches[0]
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return issues + ["SELECTION_METRICS_UNREADABLE"]

    expected_metric_fields = set(RANKING_FIELDS) | set(
        SELECTION_METRIC_EXTRA_FIELDS
    )
    if set(metrics) != expected_metric_fields:
        issues.append("SELECTION_METRICS_SCHEMA_MISMATCH")
    if any(
        not _numbers_match(metrics.get(field), ranking.get(field))
        for field in FLOAT_RANKING_FIELDS
    ) or any(
        _normalize_scalar(metrics.get(field))
        != _normalize_scalar(ranking.get(field))
        for field in RANKING_FIELDS
        if field not in FLOAT_RANKING_FIELDS
    ):
        issues.append("SELECTION_METRICS_RANKING_MISMATCH")

    core_values = [
        int(row["forward_citations_3y"])
        for row in core_rows
        if row.get("forward_citations_3y") is not None
    ]
    expected_core_metrics: dict[str, object] = {
        "exported_member_count": len(seed_rows),
        "preliminary_audited_core_count": len(core_rows),
        "core_complete_window_count": len(core_values),
        "core_mean_forward_citations_3y": (
            statistics.fmean(core_values) if core_values else None
        ),
        "core_median_forward_citations_3y": (
            float(statistics.median(core_values)) if core_values else None
        ),
        "core_p90_forward_citations_3y": _quantile_disc_90(core_values),
        "core_zero_citation_share_3y": (
            sum(value == 0 for value in core_values) / len(core_values)
            if core_values
            else None
        ),
    }
    if any(
        not _numbers_match(metrics.get(field), expected)
        for field, expected in expected_core_metrics.items()
    ):
        issues.append("SELECTION_CORE_METRICS_MISMATCH")

    complete_seed_count = sum(
        row.get("forward_citations_3y") is not None for row in seed_rows
    )
    title_counts: dict[object, int] = {}
    for row in seed_rows:
        title = row.get("patent_title")
        title_counts[title] = title_counts.get(title, 0) + 1
    expected_seed_metrics = {
        "exported_member_count": len(seed_rows),
        "distinct_title_count": len(title_counts),
        "exported_origin_patent_count": sum(
            bool(row.get("is_origin_patent")) for row in seed_rows
        ),
        "exported_complete_window_count": complete_seed_count,
        "h02k33_invention_information_count": sum(
            bool(row.get("h02k33_invention_information")) for row in seed_rows
        ),
        "h04n5_invention_information_count": sum(
            bool(row.get("h04n5_invention_information")) for row in seed_rows
        ),
        "both_codes_invention_information_count": sum(
            bool(row.get("h02k33_invention_information"))
            and bool(row.get("h04n5_invention_information"))
            for row in seed_rows
        ),
        "largest_exact_title_cluster": max(title_counts.values(), default=0),
    }
    if any(
        metrics.get(field) != expected
        for field, expected in expected_seed_metrics.items()
    ):
        issues.append("SELECTION_SEED_METRICS_MISMATCH")
    if (
        metrics.get("interpretation_status") != INTERPRETATION_STATUS
        or metrics.get("boundary_decision") != BOUNDARY_DECISION
    ):
        issues.append("SELECTION_INTERPRETATION_METADATA_MISMATCH")

    try:
        _, audit_rows = _read_csv_ids(
            output_dir / "selected_target_domain_boundary_sample.csv"
        )
        audit_ids = [row["patent_id"] for row in audit_rows]
        decisions = [row["decision"] for row in audit_rows]
    except (OSError, KeyError):
        return issues + ["SELECTION_BOUNDARY_SAMPLE_UNREADABLE"]
    if (
        len(audit_ids) != len(set(audit_ids))
        or not set(audit_ids).issubset(set(seed_ids))
        or len(audit_ids) != metrics.get("systematic_full_text_sample_count")
    ):
        issues.append("SELECTION_BOUNDARY_SAMPLE_SET_MISMATCH")
    expected_decision_counts = {
        "IN": metrics.get("systematic_sample_in_count"),
        "ADJACENT": metrics.get("systematic_sample_adjacent_count"),
        "OUT": metrics.get("systematic_sample_out_count"),
    }
    actual_decision_counts = {
        decision: decisions.count(decision)
        for decision in ("IN", "ADJACENT", "OUT")
    }
    if actual_decision_counts != expected_decision_counts or any(
        decision not in actual_decision_counts for decision in decisions
    ):
        issues.append("SELECTION_BOUNDARY_SAMPLE_COUNTS_MISMATCH")
    origin_ids = {
        str(row["patent_id"]) for row in seed_rows if row.get("is_origin_patent")
    }
    if not origin_ids.issubset(set(audit_ids)) or not set(
        EXPECTED_EXCLUDED_PATENT_IDS
    ).issubset(set(audit_ids)):
        issues.append("SELECTION_BOUNDARY_SAMPLE_PRESSURE_CASE_MISSING")
    seed_by_id = {str(row["patent_id"]): row for row in seed_rows}
    for row in audit_rows:
        patent_id = row["patent_id"]
        decision = row["decision"]
        seed_row = seed_by_id.get(patent_id)
        if seed_row is None:
            continue
        is_excluded = patent_id in EXPECTED_EXCLUDED_PATENT_IDS
        expected_decision = "ADJACENT" if is_excluded else "IN"
        expected_status = (
            "FULL_TEXT_ADJACENT_EXCLUDED"
            if is_excluded
            else "SYSTEMATIC_SAMPLE_IN"
        )
        if (
            decision != expected_decision
            or bool(seed_row.get("included_in_preliminary_audited_core"))
                is is_excluded
            or seed_row.get("boundary_audit_status") != expected_status
        ):
            issues.append("SELECTION_BOUNDARY_SAMPLE_DECISION_MISMATCH")
            break
    return issues


def validate_selection_artifacts(
    *, project_root: Path, output_dir: Path
) -> list[str]:
    """Return stable issue codes for the selected-domain evidence package."""

    project_root = Path(project_root).resolve()
    output_dir = Path(output_dir).resolve()
    manifest_path = output_dir / SELECTION_MANIFEST_NAME
    if not manifest_path.is_file():
        return [f"MISSING_OUTPUT:{SELECTION_MANIFEST_NAME}"]
    try:
        with manifest_path.open(encoding="utf-8") as source:
            manifest = json.load(source)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return ["SELECTION_MANIFEST_UNREADABLE"]

    issues: list[str] = []
    if manifest.get("schema_version") != 1:
        issues.append("SELECTION_MANIFEST_SCHEMA_MISMATCH")
    if manifest.get("spec_version") != SELECTION_SPEC_VERSION:
        issues.append("SELECTION_MANIFEST_SPEC_MISMATCH")
    expected_selection = {
        "code_a": TARGET_CODE_A,
        "code_b": TARGET_CODE_B,
        "candidate_domain_label_en": TARGET_LABEL_EN,
        "candidate_domain_label_zh": TARGET_LABEL_ZH,
        "boundary_rule_version": BOUNDARY_RULE_VERSION,
        "excluded_patent_ids": list(EXPECTED_EXCLUDED_PATENT_IDS),
        "interpretation_status": INTERPRETATION_STATUS,
    }
    if manifest.get("selection") != expected_selection:
        issues.append("SELECTION_MANIFEST_DECISION_MISMATCH")

    outputs, evidence, support = _required_paths(
        project_root=project_root,
        output_dir=output_dir,
    )
    _append_descriptor_issues(
        issues,
        reported=manifest.get("outputs"),
        expected_paths=outputs,
        missing_code="SELECTION_FILE_MISSING",
        mismatch_code="SELECTION_FILE_HASH_MISMATCH",
    )
    _append_descriptor_issues(
        issues,
        reported=manifest.get("evidence"),
        expected_paths=evidence,
        missing_code="SELECTION_EVIDENCE_MISSING",
        mismatch_code="SELECTION_EVIDENCE_HASH_MISMATCH",
    )
    _append_descriptor_issues(
        issues,
        reported=manifest.get("support"),
        expected_paths=support,
        missing_code="SELECTION_SUPPORT_MISSING",
        mismatch_code="SELECTION_SUPPORT_HASH_MISMATCH",
    )
    if any("MISSING" in issue for issue in issues):
        return issues
    core_issues = validate_output_directory(
        output_dir,
        stage="final",
        project_root=project_root,
    )
    issues.extend(f"CORE_OUTPUT_INVALID:{issue}" for issue in core_issues)
    issues.extend(
        _validate_semantics(project_root=project_root, output_dir=output_dir)
    )
    return list(dict.fromkeys(issues))
