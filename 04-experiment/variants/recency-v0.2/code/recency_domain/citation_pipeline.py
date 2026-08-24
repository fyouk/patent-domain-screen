"""Single-scan, fixed-window citation evidence for recency-v0.2."""

from __future__ import annotations

import csv
import os
import tempfile
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from .citations import aggregate_window_metrics
from .config import RecencyConfig
from .dates import add_years, citation_is_in_window
from .gates import (
    CITATION_NOT_MATURE,
    NUMERIC_PASS,
    STRUCTURAL,
    lower_midrank_percentile,
)

_CITATION_SOURCE_COLUMNS = (
    "patent_id",
    "citation_sequence",
    "citation_patent_id",
    "citation_date",
    "record_name",
    "wipo_kind",
    "citation_category",
)


@dataclass(frozen=True)
class CitationPipelineResult:
    candidate_patent_count: int
    source_row_count: int
    source_batch_count: int
    raw_focal_hit_row_count: int
    distinct_focal_edge_count: int
    duplicate_focal_edge_count: int
    missing_grant_date_edge_count: int
    nonpositive_time_edge_count: int
    member_window_row_count: int
    pair_window_row_count: int
    primary_ranking_row_count: int


_HIT_SCHEMA = pa.schema(
    [
        ("citing_patent_id", pa.string()),
        ("cited_patent_id", pa.string()),
        ("citing_grant_date", pa.date32()),
        ("cited_grant_date", pa.date32()),
        ("edge_date_status", pa.string()),
        ("in_window_1y", pa.bool_()),
        ("in_window_2y", pa.bool_()),
        ("in_window_3y", pa.bool_()),
    ]
)

_MEMBER_WINDOW_SCHEMA = pa.schema(
    [
        ("code_a", pa.string()),
        ("code_b", pa.string()),
        ("origin_date", pa.date32()),
        ("patent_id", pa.string()),
        ("focal_grant_date", pa.date32()),
        ("window_years", pa.int16()),
        ("window_end_date", pa.date32()),
        ("window_complete", pa.bool_()),
        ("forward_citation_count", pa.int64()),
    ]
)

_PAIR_WINDOW_SCHEMA = pa.schema(
    [
        ("code_a", pa.string()),
        ("code_b", pa.string()),
        ("origin_date", pa.date32()),
        ("patent_count", pa.int64()),
        ("meets_primary_scale_30", pa.bool_()),
        ("window_years", pa.int16()),
        ("eligible_patent_count", pa.int64()),
        ("mean_forward_citations", pa.float64()),
        ("median_forward_citations", pa.float64()),
        ("p90_forward_citations", pa.int64()),
        ("zero_citation_share", pa.float64()),
    ]
)

_RANKING_SCHEMA = pa.schema(
    [
        ("display_rank", pa.int64()),
        ("same_origin_date_rank", pa.int64()),
        ("code_a", pa.string()),
        ("code_b", pa.string()),
        ("origin_date", pa.date32()),
        ("origin_year", pa.int32()),
        ("patent_count", pa.int64()),
        ("eligible_patent_count_1y", pa.int64()),
        ("origin_year_peer_count_1y", pa.int64()),
        ("mean_forward_citations_1y", pa.float64()),
        ("median_forward_citations_1y", pa.float64()),
        ("p90_forward_citations_1y", pa.int64()),
        ("zero_citation_share_1y", pa.float64()),
        ("low_citation_midrank_1y", pa.float64()),
        ("numeric_gate_pass", pa.bool_()),
        ("status", pa.string()),
        ("reason_codes", pa.list_(pa.string())),
    ]
)


def _as_date(value: Any, *, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as error:
            raise ValueError(f"invalid {field}: {value!r}") from error
    raise ValueError(f"invalid {field}: {value!r}")


def _read_rows(path: Path, columns: Iterable[str]) -> list[dict[str, Any]]:
    path = Path(path)
    requested = tuple(columns)
    available = set(pq.read_schema(path).names)
    missing = sorted(set(requested) - available)
    if missing:
        raise ValueError(f"missing Parquet columns in {path}: {missing}")
    return pq.read_table(path, columns=list(requested)).to_pylist()


def _scan_focal_edges(
    *,
    citation_zip_path: Path,
    citation_zip_member: str,
    focal_patent_ids: set[str],
    block_size: int,
) -> tuple[set[tuple[str, str]], int, int, int, int]:
    if block_size <= 0:
        raise ValueError("block_size must be positive")
    focal_values = pa.array(sorted(focal_patent_ids), type=pa.string())
    edges: set[tuple[str, str]] = set()
    source_rows = 0
    batch_count = 0
    raw_hits = 0
    duplicate_hits = 0
    with zipfile.ZipFile(citation_zip_path) as archive:
        if citation_zip_member not in archive.namelist():
            raise ValueError(f"citation ZIP member missing: {citation_zip_member}")
        with archive.open(citation_zip_member) as source:
            raw_header = source.readline()
            try:
                observed_header = tuple(
                    next(
                        csv.reader(
                            [raw_header.decode("utf-8-sig").rstrip("\r\n")],
                            delimiter="\t",
                        )
                    )
                )
            except (UnicodeDecodeError, csv.Error, StopIteration) as error:
                raise ValueError("citation source header unreadable") from error
            if observed_header != _CITATION_SOURCE_COLUMNS:
                raise ValueError(
                    "citation source header mismatch: "
                    f"expected {_CITATION_SOURCE_COLUMNS!r}, got {observed_header!r}"
                )
            reader = pacsv.open_csv(
                source,
                read_options=pacsv.ReadOptions(
                    block_size=block_size,
                    column_names=list(_CITATION_SOURCE_COLUMNS),
                ),
                parse_options=pacsv.ParseOptions(delimiter="\t"),
                convert_options=pacsv.ConvertOptions(
                    include_columns=["patent_id", "citation_patent_id"],
                    column_types={
                        "patent_id": pa.string(),
                        "citation_patent_id": pa.string(),
                    },
                    strings_can_be_null=True,
                    null_values=[""],
                ),
            )
            for batch in reader:
                source_rows += batch.num_rows
                batch_count += 1
                mask = pc.is_in(
                    batch.column("citation_patent_id"), value_set=focal_values
                )
                selected = batch.filter(pc.fill_null(mask, False))
                raw_hits += selected.num_rows
                citing_values = selected.column("patent_id").to_pylist()
                cited_values = selected.column("citation_patent_id").to_pylist()
                for citing, cited in zip(citing_values, cited_values, strict=True):
                    if citing is None or cited is None:
                        continue
                    edge = (str(citing), str(cited))
                    if edge in edges:
                        duplicate_hits += 1
                    else:
                        edges.add(edge)
    return edges, source_rows, batch_count, raw_hits, duplicate_hits


def _load_grant_dates(
    all_grant_clock_path: Path, required_ids: set[str]
) -> dict[str, date]:
    schema = pq.read_schema(all_grant_clock_path)
    missing = {"patent_id", "patent_date"} - set(schema.names)
    if missing:
        raise ValueError(f"all-grant clock columns missing: {sorted(missing)}")
    values = pa.array(sorted(required_ids), type=pa.string())
    result: dict[str, date] = {}
    parquet = pq.ParquetFile(all_grant_clock_path)
    for batch in parquet.iter_batches(columns=["patent_id", "patent_date"]):
        mask = pc.is_in(batch.column("patent_id"), value_set=values)
        selected = batch.filter(pc.fill_null(mask, False))
        for row in selected.to_pylist():
            patent_id = row["patent_id"]
            raw_date = row["patent_date"]
            if patent_id is None or raw_date is None:
                continue
            grant_date = _as_date(raw_date, field="patent_date")
            prior = result.get(str(patent_id))
            if prior is not None and prior != grant_date:
                raise ValueError(f"conflicting patent clock dates: {patent_id}")
            result[str(patent_id)] = grant_date
    return result


def _publish_parquet_set(
    outputs: Iterable[tuple[list[dict[str, Any]], pa.Schema, Path]],
) -> None:
    items = [(rows, schema, Path(path)) for rows, schema, path in outputs]
    paths = [path for _, _, path in items]
    if len(paths) != len(set(paths)):
        raise ValueError("citation output paths must be distinct")
    for path in paths:
        if path.exists():
            raise FileExistsError(path)
    staged: list[tuple[Path, Path, int]] = []
    published: list[tuple[Path, int, int]] = []
    try:
        for rows, schema, path in items:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
            staged.append((temporary, path, len(rows)))
            pq.write_table(
                pa.Table.from_pylist(rows, schema=schema),
                temporary,
                compression="zstd",
            )
            if pq.ParquetFile(temporary).metadata.num_rows != len(rows):
                raise RuntimeError(f"staged Parquet row count mismatch: {path}")
        for temporary, path, _ in staged:
            source_stat = temporary.stat()
            os.link(temporary, path, follow_symlinks=False)
            published.append((path, source_stat.st_dev, source_stat.st_ino))
            temporary.unlink()
    except BaseException:
        for temporary, _, _ in staged:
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


def build_citation_outputs(
    *,
    structural_pairs_path: Path,
    structural_membership_path: Path,
    all_grant_clock_path: Path,
    citation_zip_path: Path,
    citation_zip_member: str,
    filtered_hits_output_path: Path,
    member_window_output_path: Path,
    pair_window_output_path: Path,
    primary_ranking_output_path: Path,
    config: RecencyConfig,
    block_size: int = 32 * 1024 * 1024,
) -> CitationPipelineResult:
    """Build citation artifacts using one raw scan and an all-US-grant clock.

    ``all_grant_clock_path`` must include grant dates for citing grants outside the
    utility focal universe (for example, design or plant grants). Focal dates are
    still checked patent by patent against structural membership.
    """

    output_paths = (
        Path(filtered_hits_output_path),
        Path(member_window_output_path),
        Path(pair_window_output_path),
        Path(primary_ranking_output_path),
    )
    for path in output_paths:
        if path.exists():
            raise FileExistsError(path)

    pair_rows = _read_rows(
        structural_pairs_path,
        (
            "code_a",
            "code_b",
            "origin_date",
            "patent_count",
            "meets_primary_scale_30",
        ),
    )
    member_rows = _read_rows(
        structural_membership_path,
        ("code_a", "code_b", "patent_id", "patent_date"),
    )
    pairs: dict[tuple[str, str], dict[str, Any]] = {}
    for raw in pair_rows:
        key = (str(raw["code_a"]), str(raw["code_b"]))
        if key in pairs:
            raise ValueError(f"duplicate structural pair: {key}")
        pairs[key] = {
            **raw,
            "code_a": key[0],
            "code_b": key[1],
            "origin_date": _as_date(raw["origin_date"], field="origin_date"),
            "patent_count": int(raw["patent_count"]),
            "meets_primary_scale_30": bool(raw["meets_primary_scale_30"]),
        }

    members: list[dict[str, Any]] = []
    membership_keys: set[tuple[str, str, str]] = set()
    focal_ids: set[str] = set()
    for raw in member_rows:
        code_key = (str(raw["code_a"]), str(raw["code_b"]))
        if code_key not in pairs:
            raise ValueError(f"membership has no structural pair: {code_key}")
        patent_id = str(raw["patent_id"])
        key = (*code_key, patent_id)
        if key in membership_keys:
            raise ValueError(f"duplicate structural membership: {key}")
        membership_keys.add(key)
        focal_ids.add(patent_id)
        members.append(
            {
                "code_a": code_key[0],
                "code_b": code_key[1],
                "patent_id": patent_id,
                "patent_date": _as_date(raw["patent_date"], field="patent_date"),
            }
        )

    membership_counts: dict[tuple[str, str], int] = {key: 0 for key in pairs}
    for member in members:
        membership_counts[(member["code_a"], member["code_b"])] += 1
    for key, pair in pairs.items():
        if membership_counts[key] != pair["patent_count"]:
            raise ValueError(f"pair membership count mismatch: {key}")
        expected_primary = pair["patent_count"] >= config.primary_scale
        if pair["meets_primary_scale_30"] != expected_primary:
            raise ValueError(f"primary scale flag mismatch: {key}")

    (
        edges,
        source_rows,
        source_batches,
        raw_hits,
        duplicate_hits,
    ) = _scan_focal_edges(
        citation_zip_path=Path(citation_zip_path),
        citation_zip_member=citation_zip_member,
        focal_patent_ids=focal_ids,
        block_size=block_size,
    )
    required_clock_ids = focal_ids | {citing for citing, _ in edges}
    grant_dates = _load_grant_dates(Path(all_grant_clock_path), required_clock_ids)
    for member in members:
        clock_date = grant_dates.get(member["patent_id"])
        if clock_date is None:
            raise ValueError(f"focal patent clock missing: {member['patent_id']}")
        if clock_date != member["patent_date"]:
            raise ValueError(f"focal grant date mismatch: {member['patent_id']}")

    windows = tuple(
        sorted(
            {
                config.primary_citation_window_years,
                *config.sensitivity_citation_window_years,
            }
        )
    )
    focal_counts = {
        patent_id: {years: 0 for years in windows} for patent_id in focal_ids
    }
    hit_output: list[dict[str, Any]] = []
    missing_date_edges = 0
    nonpositive_edges = 0
    for citing_id, cited_id in sorted(edges):
        citing_date = grant_dates.get(citing_id)
        cited_date = grant_dates.get(cited_id)
        if citing_date is None or cited_date is None:
            missing_date_edges += 1
            status = "MISSING_GRANT_DATE"
            in_windows = {years: None for years in windows}
        elif citing_date <= cited_date:
            nonpositive_edges += 1
            status = "NONPOSITIVE_TIME"
            in_windows = {years: False for years in windows}
        else:
            in_windows = {
                years: citation_is_in_window(cited_date, citing_date, years)
                for years in windows
            }
            status = "POSITIVE_TIME"
            for years, inside in in_windows.items():
                if inside:
                    focal_counts[cited_id][years] += 1
        hit_output.append(
            {
                "citing_patent_id": citing_id,
                "cited_patent_id": cited_id,
                "citing_grant_date": citing_date,
                "cited_grant_date": cited_date,
                "edge_date_status": status,
                "in_window_1y": in_windows.get(1),
                "in_window_2y": in_windows.get(2),
                "in_window_3y": in_windows.get(3),
            }
        )

    member_output: list[dict[str, Any]] = []
    for member in sorted(
        members,
        key=lambda row: (row["code_a"], row["code_b"], row["patent_id"]),
    ):
        pair = pairs[(member["code_a"], member["code_b"])]
        for years in windows:
            window_end = add_years(member["patent_date"], years)
            complete = window_end <= config.snapshot_date
            member_output.append(
                {
                    "code_a": member["code_a"],
                    "code_b": member["code_b"],
                    "origin_date": pair["origin_date"],
                    "patent_id": member["patent_id"],
                    "focal_grant_date": member["patent_date"],
                    "window_years": years,
                    "window_end_date": window_end,
                    "window_complete": complete,
                    "forward_citation_count": (
                        focal_counts[member["patent_id"]][years] if complete else None
                    ),
                }
            )

    counts_by_pair_window: dict[tuple[str, str, int], dict[str, int]] = {}
    for row in member_output:
        if row["window_complete"]:
            key = (row["code_a"], row["code_b"], row["window_years"])
            counts_by_pair_window.setdefault(key, {})[row["patent_id"]] = int(
                row["forward_citation_count"]
            )
    pair_output: list[dict[str, Any]] = []
    for key, pair in sorted(
        pairs.items(),
        key=lambda item: (
            -item[1]["origin_date"].toordinal(),
            item[0][0],
            item[0][1],
        ),
    ):
        for years in windows:
            metrics = aggregate_window_metrics(
                counts_by_pair_window.get((*key, years), {})
            )
            pair_output.append(
                {
                    "code_a": key[0],
                    "code_b": key[1],
                    "origin_date": pair["origin_date"],
                    "patent_count": pair["patent_count"],
                    "meets_primary_scale_30": pair["meets_primary_scale_30"],
                    "window_years": years,
                    "eligible_patent_count": metrics.eligible_patent_count,
                    "mean_forward_citations": metrics.mean_forward_citations,
                    "median_forward_citations": metrics.median_forward_citations,
                    "p90_forward_citations": metrics.p90_forward_citations,
                    "zero_citation_share": metrics.zero_citation_share,
                }
            )

    primary_year = config.primary_citation_window_years
    primary_metrics = {
        (row["code_a"], row["code_b"]): row
        for row in pair_output
        if row["window_years"] == primary_year and row["meets_primary_scale_30"]
    }
    mature_by_year: dict[int, list[dict[str, Any]]] = {}
    for row in primary_metrics.values():
        if row["eligible_patent_count"] >= config.min_window_eligible_patents:
            mature_by_year.setdefault(row["origin_date"].year, []).append(row)

    ranking: list[dict[str, Any]] = []
    for key, metrics in primary_metrics.items():
        origin_year = metrics["origin_date"].year
        eligible = metrics["eligible_patent_count"]
        peers = mature_by_year.get(origin_year, [])
        peer_count = len(peers)
        own_median = metrics["median_forward_citations"]
        peer_medians = [row["median_forward_citations"] for row in peers]
        midrank = (
            lower_midrank_percentile(float(own_median), peer_medians)
            if eligible >= config.min_window_eligible_patents
            and own_median is not None
            and all(value is not None for value in peer_medians)
            else None
        )
        if eligible < config.min_window_eligible_patents:
            status = CITATION_NOT_MATURE
            reasons = ["CITATION_WINDOW_SAMPLE_TOO_SMALL"]
        else:
            reasons = []
            if peer_count <= 1:
                reasons.append("ORIGIN_YEAR_PEER_SET_TOO_SMALL")
            if (
                metrics["median_forward_citations"] is None
                or metrics["zero_citation_share"] is None
                or midrank is None
            ):
                reasons.append("MISSING_CITATION_METRICS")
            if not reasons:
                if (
                    metrics["median_forward_citations"]
                    > config.max_median_forward_citations
                ):
                    reasons.append("MEDIAN_CITATIONS_TOO_HIGH")
                if metrics["zero_citation_share"] < config.min_zero_citation_share:
                    reasons.append("ZERO_CITATION_SHARE_TOO_LOW")
                if midrank > config.low_percentile:
                    reasons.append("CITATION_PERCENTILE_TOO_HIGH")
            status = STRUCTURAL if reasons else NUMERIC_PASS
        ranking.append(
            {
                "display_rank": 0,
                "same_origin_date_rank": 0,
                "code_a": key[0],
                "code_b": key[1],
                "origin_date": metrics["origin_date"],
                "origin_year": origin_year,
                "patent_count": metrics["patent_count"],
                "eligible_patent_count_1y": eligible,
                "origin_year_peer_count_1y": peer_count,
                "mean_forward_citations_1y": metrics["mean_forward_citations"],
                "median_forward_citations_1y": metrics["median_forward_citations"],
                "p90_forward_citations_1y": metrics["p90_forward_citations"],
                "zero_citation_share_1y": metrics["zero_citation_share"],
                "low_citation_midrank_1y": midrank,
                "numeric_gate_pass": status == NUMERIC_PASS,
                "status": status,
                "reason_codes": reasons,
            }
        )

    ranking.sort(
        key=lambda row: (
            -row["origin_date"].toordinal(),
            row["code_a"],
            row["code_b"],
        )
    )
    origin_date_counts: dict[date, int] = {}
    for index, row in enumerate(ranking, start=1):
        row["display_rank"] = index
        origin_date_counts[row["origin_date"]] = (
            origin_date_counts.get(row["origin_date"], 0) + 1
        )
        row["same_origin_date_rank"] = origin_date_counts[row["origin_date"]]

    _publish_parquet_set(
        (
            (hit_output, _HIT_SCHEMA, output_paths[0]),
            (member_output, _MEMBER_WINDOW_SCHEMA, output_paths[1]),
            (pair_output, _PAIR_WINDOW_SCHEMA, output_paths[2]),
            (ranking, _RANKING_SCHEMA, output_paths[3]),
        )
    )
    return CitationPipelineResult(
        candidate_patent_count=len(focal_ids),
        source_row_count=source_rows,
        source_batch_count=source_batches,
        raw_focal_hit_row_count=raw_hits,
        distinct_focal_edge_count=len(edges),
        duplicate_focal_edge_count=duplicate_hits,
        missing_grant_date_edge_count=missing_date_edges,
        nonpositive_time_edge_count=nonpositive_edges,
        member_window_row_count=len(member_output),
        pair_window_row_count=len(pair_output),
        primary_ranking_row_count=len(ranking),
    )


def validate_citation_outputs(
    *,
    structural_pairs_path: Path,
    structural_membership_path: Path,
    all_grant_clock_path: Path,
    citation_zip_path: Path,
    citation_zip_member: str,
    filtered_hits_output_path: Path,
    member_window_output_path: Path,
    pair_window_output_path: Path,
    primary_ranking_output_path: Path,
    config: RecencyConfig,
    block_size: int = 32 * 1024 * 1024,
) -> list[str]:
    """Rescan the frozen citation source and compare every output field."""

    required = (
        Path(structural_pairs_path),
        Path(structural_membership_path),
        Path(all_grant_clock_path),
        Path(citation_zip_path),
        Path(filtered_hits_output_path),
        Path(member_window_output_path),
        Path(pair_window_output_path),
        Path(primary_ranking_output_path),
    )
    if any(not path.is_file() for path in required):
        return ["CITATION_REQUIRED_INPUT_MISSING"]
    issues: list[str] = []
    try:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            expected_hits = root / "hits.parquet"
            expected_members = root / "members.parquet"
            expected_pairs = root / "pairs.parquet"
            expected_ranking = root / "ranking.parquet"
            build_citation_outputs(
                structural_pairs_path=structural_pairs_path,
                structural_membership_path=structural_membership_path,
                all_grant_clock_path=all_grant_clock_path,
                citation_zip_path=citation_zip_path,
                citation_zip_member=citation_zip_member,
                filtered_hits_output_path=expected_hits,
                member_window_output_path=expected_members,
                pair_window_output_path=expected_pairs,
                primary_ranking_output_path=expected_ranking,
                config=config,
                block_size=block_size,
            )
            comparisons = (
                (
                    Path(filtered_hits_output_path),
                    expected_hits,
                    "CITATION_FILTERED_HITS_OUTPUT_MISMATCH",
                ),
                (
                    Path(member_window_output_path),
                    expected_members,
                    "CITATION_MEMBER_WINDOW_OUTPUT_MISMATCH",
                ),
                (
                    Path(pair_window_output_path),
                    expected_pairs,
                    "CITATION_PAIR_WINDOW_OUTPUT_MISMATCH",
                ),
                (
                    Path(primary_ranking_output_path),
                    expected_ranking,
                    "CITATION_PRIMARY_RANKING_OUTPUT_MISMATCH",
                ),
            )
            for actual_path, expected_path, issue in comparisons:
                actual = pq.read_table(actual_path).combine_chunks()
                expected = pq.read_table(expected_path).combine_chunks()
                if not actual.equals(expected):
                    issues.append(issue)
    except (OSError, RuntimeError, TypeError, ValueError, pa.ArrowException):
        return ["CITATION_RECOMPUTE_FAILED"]
    return issues
