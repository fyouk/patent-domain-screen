from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
import os
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from .proximity import PairProximityDecision, classify_pair


OUTPUT_FILES = (
    "pair-proximity-ledger.parquet",
    "same-class-excluded-pairs.parquet",
    "same-section-review-pairs.parquet",
    "cross-section-retained-pairs.parquet",
    "retained-pairs.parquet",
    "retained-early-references.parquet",
    "retained-strict-origin-pairs.parquet",
    "retained-semantic-review-sample.parquet",
    "excluded-semantic-review-sample.parquet",
)

_DECISION_COLUMNS = (
    "code_a_section",
    "code_b_section",
    "code_a_class",
    "code_b_class",
    "proximity_relation",
    "filter_disposition",
    "proximity_excluded",
    "proximity_semantic_review_flag",
    "downstream_semantic_audit_required",
    "citation_qualification_status",
    "proximity_reason_codes",
)


@dataclass(frozen=True)
class ProximityFilterSummary:
    run_status: str
    source_pair_count: int
    same_class_excluded_count: int
    same_section_review_count: int
    cross_section_retained_count: int
    invalid_hold_count: int
    retained_pair_count: int
    source_early_reference_count: int
    retained_early_reference_count: int
    source_strict_origin_pair_count: int
    retained_strict_origin_pair_count: int
    source_pair_membership_sum: int
    retained_pair_membership_sum: int
    source_early_membership_sum: int
    retained_early_membership_sum: int
    source_sample_count: int
    retained_sample_count: int
    excluded_sample_count: int
    partition_metrics: dict[str, dict[str, int]]
    sample_partition_metrics: dict[str, int]


def _write_table_no_replace(table: pa.Table, output: Path) -> None:
    if output.exists():
        raise FileExistsError(output)
    temporary = output.with_name(f".{output.name}.{uuid4().hex}.tmp")
    try:
        pq.write_table(table, temporary, compression="zstd")
        os.link(temporary, output, follow_symlinks=False)
    finally:
        temporary.unlink(missing_ok=True)


def _cleanup_staging(staging: Path) -> None:
    if not staging.exists():
        return
    for child in staging.iterdir():
        if child.is_file() or child.is_symlink():
            child.unlink(missing_ok=True)
    staging.rmdir()


def _publish_staging(staging: Path, output_root: Path) -> None:
    published: list[Path] = []
    try:
        for name in OUTPUT_FILES:
            source = staging / name
            if not source.is_file():
                raise RuntimeError(f"staged proximity output is missing: {source}")
            destination = output_root / name
            os.link(source, destination, follow_symlinks=False)
            published.append(destination)
    except BaseException:
        for destination in reversed(published):
            destination.unlink(missing_ok=True)
        raise


def _require_columns(table: pa.Table, required: set[str], label: str) -> None:
    missing = sorted(required - set(table.column_names))
    if missing:
        raise ValueError(f"{label} is missing required columns: {missing}")


def _decision_arrays(
    decisions: list[PairProximityDecision],
) -> dict[str, pa.Array]:
    rows = [asdict(decision) for decision in decisions]
    return {
        "code_a_section": pa.array(
            [row["code_a_section"] for row in rows], type=pa.string()
        ),
        "code_b_section": pa.array(
            [row["code_b_section"] for row in rows], type=pa.string()
        ),
        "code_a_class": pa.array(
            [row["code_a_class"] for row in rows], type=pa.string()
        ),
        "code_b_class": pa.array(
            [row["code_b_class"] for row in rows], type=pa.string()
        ),
        "proximity_relation": pa.array(
            [row["proximity_relation"] for row in rows], type=pa.string()
        ),
        "filter_disposition": pa.array(
            [row["filter_disposition"] for row in rows], type=pa.string()
        ),
        "proximity_excluded": pa.array(
            [row["proximity_excluded"] for row in rows], type=pa.bool_()
        ),
        "proximity_semantic_review_flag": pa.array(
            [row["proximity_semantic_review_flag"] for row in rows],
            type=pa.bool_(),
        ),
        "downstream_semantic_audit_required": pa.array(
            [row["downstream_semantic_audit_required"] for row in rows],
            type=pa.bool_(),
        ),
        "citation_qualification_status": pa.array(
            [row["citation_qualification_status"] for row in rows],
            type=pa.string(),
        ),
        "proximity_reason_codes": pa.array(
            [list(row["reason_codes"]) for row in rows],
            type=pa.list_(pa.string()),
        ),
    }


def _append_decisions(
    table: pa.Table,
    decisions: list[PairProximityDecision],
) -> pa.Table:
    collisions = sorted(set(_DECISION_COLUMNS) & set(table.column_names))
    if collisions:
        raise ValueError(f"proximity output column collision: {collisions}")
    result = table
    for name, values in _decision_arrays(decisions).items():
        result = result.append_column(name, values)
    return result


def _filter(table: pa.Table, mask: list[bool]) -> pa.Table:
    return table.filter(pa.array(mask, type=pa.bool_()))


def _population_metrics(
    mask: list[bool],
    application_counts: list[int],
    follow_on_counts: list[int],
    recent_counts: list[int],
) -> dict[str, int]:
    return {
        "pair_count": sum(mask),
        "application_membership_sum": sum(
            value
            for value, included in zip(application_counts, mask, strict=True)
            if included
        ),
        "follow_on_membership_sum": sum(
            value
            for value, included in zip(follow_on_counts, mask, strict=True)
            if included
        ),
        "recent_membership_sum": sum(
            value
            for value, included in zip(recent_counts, mask, strict=True)
            if included
        ),
    }


def _assert_metric_sum(
    total: dict[str, int], parts: tuple[dict[str, int], ...], label: str
) -> None:
    for key, expected in total.items():
        actual = sum(part[key] for part in parts)
        if actual != expected:
            raise RuntimeError(
                f"proximity partition conservation failed for {label}.{key}: "
                f"{actual} != {expected}"
            )


def _summarize_ledger(
    ledger: pa.Table,
    *,
    strict_origin_start: date,
    strict_origin_end: date,
    sample_partition_metrics: dict[str, int],
) -> ProximityFilterSummary:
    _require_columns(
        ledger,
        {
            "origin_date",
            "application_count",
            "follow_on_application_count",
            "recent_application_count",
            "pair_status",
            "proximity_relation",
            "filter_disposition",
        },
        "proximity ledger",
    )
    relation = ledger.column("proximity_relation").to_pylist()
    disposition = ledger.column("filter_disposition").to_pylist()
    statuses = ledger.column("pair_status").to_pylist()
    origins = ledger.column("origin_date").to_pylist()
    application_counts = [
        int(value) for value in ledger.column("application_count").to_pylist()
    ]
    follow_on_counts = [
        int(value)
        for value in ledger.column("follow_on_application_count").to_pylist()
    ]
    recent_counts = [
        int(value)
        for value in ledger.column("recent_application_count").to_pylist()
    ]
    same_class = [value == "SAME_IPC_CLASS" for value in relation]
    same_section = [
        value == "SAME_IPC_SECTION_DIFFERENT_CLASS" for value in relation
    ]
    cross_section = [value == "CROSS_IPC_SECTION" for value in relation]
    invalid = [
        value == "INVALID_STRUCTURED_IPC_SUBCLASS" for value in relation
    ]
    retained = [
        value
        in {
            "RETAINED_SEMANTIC_REVIEW_REQUIRED",
            "RETAINED_CROSS_SECTION",
        }
        for value in disposition
    ]
    early = [value == "EARLY_LARGE_TRAJECTORY_REFERENCE" for value in statuses]
    strict_origin = [
        value is not None
        and strict_origin_start <= value <= strict_origin_end
        for value in origins
    ]

    masks = {
        "all_pairs": [True] * ledger.num_rows,
        "same_class_excluded": same_class,
        "invalid_held": invalid,
        "retained": retained,
        "same_section_retained": same_section,
        "cross_section_retained": cross_section,
        "early_all": early,
        "early_same_class_excluded": [
            value and group
            for value, group in zip(early, same_class, strict=True)
        ],
        "early_invalid_held": [
            value and group for value, group in zip(early, invalid, strict=True)
        ],
        "early_retained": [
            value and group for value, group in zip(early, retained, strict=True)
        ],
        "early_same_section_retained": [
            value and group
            for value, group in zip(early, same_section, strict=True)
        ],
        "early_cross_section_retained": [
            value and group
            for value, group in zip(early, cross_section, strict=True)
        ],
        "strict_origin_all": strict_origin,
        "strict_origin_same_class_excluded": [
            value and group
            for value, group in zip(strict_origin, same_class, strict=True)
        ],
        "strict_origin_invalid_held": [
            value and group
            for value, group in zip(strict_origin, invalid, strict=True)
        ],
        "strict_origin_retained": [
            value and group
            for value, group in zip(strict_origin, retained, strict=True)
        ],
        "strict_origin_same_section_retained": [
            value and group
            for value, group in zip(strict_origin, same_section, strict=True)
        ],
        "strict_origin_cross_section_retained": [
            value and group
            for value, group in zip(strict_origin, cross_section, strict=True)
        ],
    }
    metrics = {
        name: _population_metrics(
            mask, application_counts, follow_on_counts, recent_counts
        )
        for name, mask in masks.items()
    }
    _assert_metric_sum(
        metrics["all_pairs"],
        (
            metrics["same_class_excluded"],
            metrics["invalid_held"],
            metrics["retained"],
        ),
        "all_pairs",
    )
    _assert_metric_sum(
        metrics["retained"],
        (
            metrics["same_section_retained"],
            metrics["cross_section_retained"],
        ),
        "retained",
    )
    for prefix in ("early", "strict_origin"):
        _assert_metric_sum(
            metrics[f"{prefix}_all"],
            (
                metrics[f"{prefix}_same_class_excluded"],
                metrics[f"{prefix}_invalid_held"],
                metrics[f"{prefix}_retained"],
            ),
            prefix,
        )
        _assert_metric_sum(
            metrics[f"{prefix}_retained"],
            (
                metrics[f"{prefix}_same_section_retained"],
                metrics[f"{prefix}_cross_section_retained"],
            ),
            f"{prefix}_retained",
        )
    required_sample_metrics = {
        "source",
        "excluded_same_class",
        "invalid_held",
        "retained",
        "retained_same_section_review",
        "retained_cross_section",
    }
    if set(sample_partition_metrics) != required_sample_metrics:
        raise RuntimeError("semantic sample partition metrics are incomplete")
    if sample_partition_metrics["source"] != (
        sample_partition_metrics["excluded_same_class"]
        + sample_partition_metrics["invalid_held"]
        + sample_partition_metrics["retained"]
    ):
        raise RuntimeError("semantic sample partition conservation failed")
    if sample_partition_metrics["retained"] != (
        sample_partition_metrics["retained_same_section_review"]
        + sample_partition_metrics["retained_cross_section"]
    ):
        raise RuntimeError("retained semantic sample partition conservation failed")
    return ProximityFilterSummary(
        run_status="PROXIMITY_FILTER_COMPLETED",
        source_pair_count=metrics["all_pairs"]["pair_count"],
        same_class_excluded_count=metrics["same_class_excluded"]["pair_count"],
        same_section_review_count=metrics["same_section_retained"]["pair_count"],
        cross_section_retained_count=metrics["cross_section_retained"]["pair_count"],
        invalid_hold_count=metrics["invalid_held"]["pair_count"],
        retained_pair_count=metrics["retained"]["pair_count"],
        source_early_reference_count=metrics["early_all"]["pair_count"],
        retained_early_reference_count=metrics["early_retained"]["pair_count"],
        source_strict_origin_pair_count=metrics["strict_origin_all"]["pair_count"],
        retained_strict_origin_pair_count=metrics["strict_origin_retained"]["pair_count"],
        source_pair_membership_sum=metrics["all_pairs"]["application_membership_sum"],
        retained_pair_membership_sum=metrics["retained"]["application_membership_sum"],
        source_early_membership_sum=metrics["early_all"]["application_membership_sum"],
        retained_early_membership_sum=metrics["early_retained"]["application_membership_sum"],
        source_sample_count=sample_partition_metrics["source"],
        retained_sample_count=sample_partition_metrics["retained"],
        excluded_sample_count=(
            sample_partition_metrics["excluded_same_class"]
            + sample_partition_metrics["invalid_held"]
        ),
        partition_metrics=metrics,
        sample_partition_metrics=sample_partition_metrics,
    )


def recompute_summary_from_outputs(
    output_root: Path,
    *,
    strict_origin_start: date = date(2020, 1, 1),
    strict_origin_end: date = date(2024, 12, 31),
    parent_pair_ledger_path: Path | None = None,
    parent_semantic_sample_path: Path | None = None,
) -> ProximityFilterSummary:
    output_root = Path(output_root).resolve(strict=True)
    ledger = pq.read_table(output_root / "pair-proximity-ledger.parquet")
    if parent_pair_ledger_path is not None:
        parent_ledger = pq.read_table(Path(parent_pair_ledger_path).resolve(strict=True))
        if not ledger.select(parent_ledger.column_names).equals(parent_ledger):
            raise ValueError(
                "proximity output ledger does not preserve the parent ledger"
            )
    relation = ledger.column("proximity_relation").to_pylist()
    disposition = ledger.column("filter_disposition").to_pylist()
    statuses = ledger.column("pair_status").to_pylist()
    origins = ledger.column("origin_date").to_pylist()
    expected_masks = {
        "same-class-excluded-pairs.parquet": [
            value == "SAME_IPC_CLASS" for value in relation
        ],
        "same-section-review-pairs.parquet": [
            value == "SAME_IPC_SECTION_DIFFERENT_CLASS" for value in relation
        ],
        "cross-section-retained-pairs.parquet": [
            value == "CROSS_IPC_SECTION" for value in relation
        ],
        "retained-pairs.parquet": [
            value
            in {
                "RETAINED_SEMANTIC_REVIEW_REQUIRED",
                "RETAINED_CROSS_SECTION",
            }
            for value in disposition
        ],
    }
    expected_masks["retained-early-references.parquet"] = [
        retained and status == "EARLY_LARGE_TRAJECTORY_REFERENCE"
        for retained, status in zip(
            expected_masks["retained-pairs.parquet"], statuses, strict=True
        )
    ]
    expected_masks["retained-strict-origin-pairs.parquet"] = [
        retained
        and origin is not None
        and strict_origin_start <= origin <= strict_origin_end
        for retained, origin in zip(
            expected_masks["retained-pairs.parquet"], origins, strict=True
        )
    ]
    for name, mask in expected_masks.items():
        expected = _filter(ledger, mask)
        actual = pq.read_table(output_root / name)
        if not actual.equals(expected):
            raise ValueError(f"proximity output partition drift: {name}")
    retained_sample = pq.read_table(
        output_root / "retained-semantic-review-sample.parquet"
    )
    excluded_sample = pq.read_table(
        output_root / "excluded-semantic-review-sample.parquet"
    )
    if any(retained_sample.column("proximity_excluded").to_pylist()):
        raise ValueError("retained semantic sample partition drift")
    if not all(excluded_sample.column("proximity_excluded").to_pylist()):
        raise ValueError("excluded semantic sample partition drift")
    if parent_semantic_sample_path is not None:
        parent_sample = pq.read_table(
            Path(parent_semantic_sample_path).resolve(strict=True)
        )
        _require_columns(
            parent_sample,
            {"code_a", "code_b", "pair_status"},
            "parent semantic sample",
        )
        decision_by_key = {
            (row["code_a"], row["code_b"]): classify_pair(
                row["code_a"], row["code_b"]
            )
            for row in ledger.select(["code_a", "code_b"]).to_pylist()
        }
        parent_sample_keys = list(
            zip(
                parent_sample.column("code_a").to_pylist(),
                parent_sample.column("code_b").to_pylist(),
                strict=True,
            )
        )
        if any(
            not isinstance(code_a, str) or not isinstance(code_b, str)
            for code_a, code_b in parent_sample_keys
        ):
            raise ValueError("parent semantic sample has a null or non-string key")
        unknown = sorted(set(parent_sample_keys) - set(decision_by_key))
        if unknown:
            raise ValueError(
                f"parent semantic sample contains unknown pair keys: {unknown[:5]}"
            )
        expected_sample = _append_decisions(
            parent_sample,
            [decision_by_key[key] for key in parent_sample_keys],
        )
        expected_retained_mask = [
            not decision_by_key[key].proximity_excluded
            for key in parent_sample_keys
        ]
        expected_retained = _filter(expected_sample, expected_retained_mask)
        expected_excluded = _filter(
            expected_sample, [not value for value in expected_retained_mask]
        )
        if not retained_sample.equals(expected_retained):
            raise ValueError(
                "retained semantic sample does not preserve the parent partition"
            )
        if not excluded_sample.equals(expected_excluded):
            raise ValueError(
                "excluded semantic sample does not preserve the parent partition"
            )
    retained_sample_relations = retained_sample.column(
        "proximity_relation"
    ).to_pylist()
    excluded_sample_relations = excluded_sample.column(
        "proximity_relation"
    ).to_pylist()
    sample_metrics = {
        "source": retained_sample.num_rows + excluded_sample.num_rows,
        "excluded_same_class": sum(
            value == "SAME_IPC_CLASS" for value in excluded_sample_relations
        ),
        "invalid_held": sum(
            value == "INVALID_STRUCTURED_IPC_SUBCLASS"
            for value in excluded_sample_relations
        ),
        "retained": retained_sample.num_rows,
        "retained_same_section_review": sum(
            value == "SAME_IPC_SECTION_DIFFERENT_CLASS"
            for value in retained_sample_relations
        ),
        "retained_cross_section": sum(
            value == "CROSS_IPC_SECTION" for value in retained_sample_relations
        ),
    }
    return _summarize_ledger(
        ledger,
        strict_origin_start=strict_origin_start,
        strict_origin_end=strict_origin_end,
        sample_partition_metrics=sample_metrics,
    )


def run_proximity_filter(
    *,
    pair_ledger_path: Path,
    semantic_sample_path: Path,
    output_root: Path,
    strict_origin_start: date = date(2020, 1, 1),
    strict_origin_end: date = date(2024, 12, 31),
) -> ProximityFilterSummary:
    if strict_origin_end < strict_origin_start:
        raise ValueError("strict origin end precedes strict origin start")
    output_root = Path(output_root)
    existing = [output_root / name for name in OUTPUT_FILES if (output_root / name).exists()]
    if existing:
        raise FileExistsError(f"refusing to overwrite proximity outputs: {existing}")
    pair_ledger_path = Path(pair_ledger_path).resolve(strict=True)
    semantic_sample_path = Path(semantic_sample_path).resolve(strict=True)
    output_root.mkdir(parents=True, exist_ok=True)
    staging = output_root / f".proximity-staging-{uuid4().hex}"
    staging.mkdir()
    try:
        ledger_source = pq.read_table(pair_ledger_path)
        sample_source = pq.read_table(semantic_sample_path)
        _require_columns(
            ledger_source,
            {"code_a", "code_b", "origin_date", "application_count", "pair_status"},
            "pair ledger",
        )
        _require_columns(
            sample_source,
            {"code_a", "code_b", "pair_status"},
            "semantic sample",
        )
        code_a_values = ledger_source.column("code_a").to_pylist()
        code_b_values = ledger_source.column("code_b").to_pylist()
        if any(
            not isinstance(code_a, str) or not isinstance(code_b, str)
            for code_a, code_b in zip(
                code_a_values, code_b_values, strict=True
            )
        ):
            raise ValueError("pair ledger contains a null or non-string pair key")
        pair_keys = list(zip(code_a_values, code_b_values, strict=True))
        if len(pair_keys) != len(set(pair_keys)):
            raise ValueError("pair ledger contains a duplicate pair key")
        decisions = [
            classify_pair(code_a, code_b)
            for code_a, code_b in pair_keys
        ]
        ledger = _append_decisions(ledger_source, decisions)
        relation = [decision.proximity_relation for decision in decisions]
        excluded_mask = [decision.proximity_excluded for decision in decisions]
        retained_mask = [not excluded for excluded in excluded_mask]
        origin_values = ledger_source.column("origin_date").to_pylist()
        status_values = ledger_source.column("pair_status").to_pylist()
        early_mask = [
            value == "EARLY_LARGE_TRAJECTORY_REFERENCE"
            for value in status_values
        ]
        strict_origin_mask = [
            value is not None
            and strict_origin_start <= value <= strict_origin_end
            for value in origin_values
        ]
        same_class_mask = [value == "SAME_IPC_CLASS" for value in relation]
        same_section_mask = [
            value == "SAME_IPC_SECTION_DIFFERENT_CLASS" for value in relation
        ]
        cross_section_mask = [value == "CROSS_IPC_SECTION" for value in relation]

        sample_code_a = sample_source.column("code_a").to_pylist()
        sample_code_b = sample_source.column("code_b").to_pylist()
        if any(
            not isinstance(code_a, str) or not isinstance(code_b, str)
            for code_a, code_b in zip(
                sample_code_a, sample_code_b, strict=True
            )
        ):
            raise ValueError("semantic sample contains a null or non-string pair key")
        sample_keys = list(zip(sample_code_a, sample_code_b, strict=True))
        decision_by_key = dict(zip(pair_keys, decisions, strict=True))
        unknown_sample_keys = sorted(set(sample_keys) - set(pair_keys))
        if unknown_sample_keys:
            raise ValueError(
                f"semantic sample contains unknown pair keys: {unknown_sample_keys[:5]}"
            )
        sample_decisions = [decision_by_key[key] for key in sample_keys]
        sample = _append_decisions(sample_source, sample_decisions)
        sample_retained_mask = [
            not decision.proximity_excluded for decision in sample_decisions
        ]
        sample_excluded_mask = [not value for value in sample_retained_mask]

        outputs = {
            "pair-proximity-ledger.parquet": ledger,
            "same-class-excluded-pairs.parquet": _filter(ledger, same_class_mask),
            "same-section-review-pairs.parquet": _filter(ledger, same_section_mask),
            "cross-section-retained-pairs.parquet": _filter(ledger, cross_section_mask),
            "retained-pairs.parquet": _filter(ledger, retained_mask),
            "retained-early-references.parquet": _filter(
                ledger,
                [retained and early for retained, early in zip(retained_mask, early_mask, strict=True)],
            ),
            "retained-strict-origin-pairs.parquet": _filter(
                ledger,
                [
                    retained and strict_origin
                    for retained, strict_origin in zip(
                        retained_mask, strict_origin_mask, strict=True
                    )
                ],
            ),
            "retained-semantic-review-sample.parquet": _filter(
                sample, sample_retained_mask
            ),
            "excluded-semantic-review-sample.parquet": _filter(
                sample, sample_excluded_mask
            ),
        }
        for name in OUTPUT_FILES:
            _write_table_no_replace(outputs[name], staging / name)
        summary = recompute_summary_from_outputs(
            staging,
            strict_origin_start=strict_origin_start,
            strict_origin_end=strict_origin_end,
            parent_pair_ledger_path=pair_ledger_path,
            parent_semantic_sample_path=semantic_sample_path,
        )
        _publish_staging(staging, output_root)
        return summary
    finally:
        _cleanup_staging(staging)
