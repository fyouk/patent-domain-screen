#!/usr/bin/env python3
"""Command-line entrypoint for the frozen patent-domain screening pilot."""

import argparse
import json
import tomllib
from dataclasses import asdict, is_dataclass
from datetime import date
from pathlib import Path

from patent_domain.citation_stream import stream_filter_candidate_citations
from patent_domain.full_pipeline import (
    build_candidate_citation_metrics,
    build_patent_clock,
    build_patent_ipc,
    rank_pair_candidates,
    screen_pair_candidates,
)
from patent_domain.prepare import PREPARE_SPECS, prepare_source_table
from patent_domain.provenance import (
    assert_run_identity_compatible,
    write_run_manifest,
)
from patent_domain.source_contract import (
    load_source_contracts,
    validate_registered_sources,
    validate_source_file,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = PROJECT_ROOT / "03-data/raw/patentsview-2024"
PROCESSED_DIR = PROJECT_ROOT / "03-data/processed/pv-2024-12-31/v1"
OUTPUT_DIR = PROJECT_ROOT / "04-experiment/output/pilot-v0.1"
RUNTIME_DIR = PROJECT_ROOT / "06-runtime/pilot-v0.1"
DATABASE_PATH = RUNTIME_DIR / "work.duckdb"


def _config() -> dict:
    with (PROJECT_ROOT / "config/screening.toml").open("rb") as source:
        return tomllib.load(source)


def _emit(result) -> None:
    payload = asdict(result) if is_dataclass(result) else result
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _guard_overwrite(overwrite: bool) -> None:
    if overwrite:
        assert_run_identity_compatible(
            project_root=PROJECT_ROOT,
            output_dir=OUTPUT_DIR,
        )


def validate_sources() -> list[dict]:
    results = []
    for contract in load_source_contracts(RAW_DIR / "source-manifest.json"):
        result = validate_source_file(RAW_DIR / contract.name, contract)
        results.append(
            {
                "name": contract.name,
                "bytes": result.bytes,
                "md5": result.md5,
                "zip_member": result.zip_member,
                "header": result.header,
            }
        )
    return results


def prepare(table: str, overwrite: bool) -> list[dict]:
    _guard_overwrite(overwrite)
    names = ("application", "patent", "ipc") if table == "all" else (table,)
    validate_registered_sources(
        RAW_DIR,
        tuple(PREPARE_SPECS[name].filename for name in names),
    )
    return [asdict(prepare_source_table(PROJECT_ROOT, name, overwrite=overwrite)) for name in names]


def build_clock(overwrite: bool):
    _guard_overwrite(overwrite)
    cfg = _config()
    return build_patent_clock(
        database_path=DATABASE_PATH,
        patent_parquet=PROCESSED_DIR / "source_patent.parquet",
        application_parquet=PROCESSED_DIR / "source_application.parquet",
        output_parquet=PROCESSED_DIR / "patent_clock.parquet",
        earliest_date=date(1790, 1, 1),
        snapshot_date=date.fromisoformat(cfg["snapshot"]["date"]),
        overwrite=overwrite,
    )


def build_ipc(overwrite: bool):
    _guard_overwrite(overwrite)
    return build_patent_ipc(
        database_path=DATABASE_PATH,
        ipc_parquet=PROCESSED_DIR / "source_ipc_at_issue.parquet",
        patent_clock_parquet=PROCESSED_DIR / "patent_clock.parquet",
        output_parquet=PROCESSED_DIR / "patent_ipc_main_group.parquet",
        overwrite=overwrite,
    )


def screen_pairs(overwrite: bool):
    _guard_overwrite(overwrite)
    cfg = _config()
    return screen_pair_candidates(
        database_path=DATABASE_PATH,
        patent_clock_parquet=PROCESSED_DIR / "patent_clock.parquet",
        patent_ipc_parquet=PROCESSED_DIR / "patent_ipc_main_group.parquet",
        pair_stats_output=PROCESSED_DIR / "pair_stats_basic.parquet",
        candidate_pairs_output=OUTPUT_DIR / "candidate_pairs_pre_citation.parquet",
        candidate_membership_output=OUTPUT_DIR
        / "candidate_membership_pre_citation.parquet",
        origin_start=date.fromisoformat(cfg["origin"]["start"]),
        origin_end=date.fromisoformat(cfg["origin"]["end"]),
        min_domain_patents=min(
            int(cfg["scale"]["min_domain_patents"]),
            *(int(value) for value in cfg["scale"]["sensitivity_domain_patents"]),
        ),
        min_follow_on_patents=int(cfg["scale"]["min_follow_on_patents"]),
        min_component_prior_years=int(
            cfg["component_maturity"]["min_prior_years"]
        ),
        min_component_prior_patents=int(
            cfg["component_maturity"]["min_prior_patents"]
        ),
        overwrite=overwrite,
    )


def filter_citations(overwrite: bool):
    _guard_overwrite(overwrite)
    cfg = _config()
    validate_registered_sources(
        RAW_DIR,
        ("g_us_patent_citation.tsv.zip",),
    )
    return stream_filter_candidate_citations(
        citation_zip=RAW_DIR / "g_us_patent_citation.tsv.zip",
        zip_member="g_us_patent_citation.tsv",
        candidate_membership_parquet=OUTPUT_DIR
        / "candidate_membership_pre_citation.parquet",
        output_parquet=RUNTIME_DIR / "candidate_citation_hits.parquet",
        snapshot_date=date.fromisoformat(cfg["snapshot"]["date"]),
        window_years=int(cfg["citation"]["window_years"]),
        overwrite=overwrite,
    )


def citation_metrics(overwrite: bool):
    _guard_overwrite(overwrite)
    cfg = _config()
    return build_candidate_citation_metrics(
        database_path=DATABASE_PATH,
        source_patent_parquet=PROCESSED_DIR / "source_patent.parquet",
        candidate_pairs_parquet=OUTPUT_DIR / "candidate_pairs_pre_citation.parquet",
        candidate_membership_parquet=OUTPUT_DIR
        / "candidate_membership_pre_citation.parquet",
        citation_hits_parquet=RUNTIME_DIR / "candidate_citation_hits.parquet",
        member_metrics_output=OUTPUT_DIR / "candidate_member_citation_metrics.parquet",
        pair_metrics_output=OUTPUT_DIR / "candidate_pair_citation_metrics.parquet",
        snapshot_date=date.fromisoformat(cfg["snapshot"]["date"]),
        window_years=int(cfg["citation"]["window_years"]),
        overwrite=overwrite,
    )


def rank(overwrite: bool):
    _guard_overwrite(overwrite)
    cfg = _config()
    return rank_pair_candidates(
        database_path=DATABASE_PATH,
        pair_metrics_parquet=OUTPUT_DIR / "candidate_pair_citation_metrics.parquet",
        ranking_output=OUTPUT_DIR / "candidate_ranking.parquet",
        shortlist_output=OUTPUT_DIR / "numeric_shortlist.parquet",
        min_window_eligible_patents=int(
            cfg["citation"]["min_window_eligible_patents"]
        ),
        max_median_forward_citations=float(
            cfg["citation"]["max_median_forward_citations"]
        ),
        min_zero_citation_share=float(
            cfg["citation"]["min_zero_citation_share"]
        ),
        low_percentile=float(cfg["citation"]["low_percentile"]),
        min_primary_domain_patents=int(cfg["scale"]["min_domain_patents"]),
        overwrite=overwrite,
    )


def manifest(overwrite: bool) -> dict:
    _guard_overwrite(overwrite)
    source_validation = validate_sources()
    path = write_run_manifest(
        project_root=PROJECT_ROOT,
        output_dir=OUTPUT_DIR,
        overwrite=overwrite,
    )
    return {
        "source_validation": source_validation,
        "run_manifest": str(path),
    }


def run_all(overwrite: bool) -> dict:
    results = {
        "source_validation": validate_sources(),
        "prepare": prepare("all", overwrite),
        "patent_clock": asdict(build_clock(overwrite)),
        "patent_ipc": asdict(build_ipc(overwrite)),
        "pair_screen": asdict(screen_pairs(overwrite)),
        "citation_filter": asdict(filter_citations(overwrite)),
        "citation_metrics": asdict(citation_metrics(overwrite)),
        "ranking": asdict(rank(overwrite)),
    }
    results["manifest"] = manifest(overwrite)
    return results


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "validate-sources",
            "prepare",
            "build-clock",
            "build-ipc",
            "screen-pairs",
            "filter-citations",
            "citation-metrics",
            "rank",
            "manifest",
            "all",
        ),
    )
    parser.add_argument(
        "--table",
        choices=("application", "patent", "ipc", "all"),
        default="all",
        help="table for the prepare command",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace generated outputs for an intentional full rerun",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    commands = {
        "validate-sources": lambda: validate_sources(),
        "prepare": lambda: prepare(args.table, args.overwrite),
        "build-clock": lambda: build_clock(args.overwrite),
        "build-ipc": lambda: build_ipc(args.overwrite),
        "screen-pairs": lambda: screen_pairs(args.overwrite),
        "filter-citations": lambda: filter_citations(args.overwrite),
        "citation-metrics": lambda: citation_metrics(args.overwrite),
        "rank": lambda: rank(args.overwrite),
        "manifest": lambda: manifest(args.overwrite),
        "all": lambda: run_all(args.overwrite),
    }
    _emit(commands[args.command]())


if __name__ == "__main__":
    main()
