#!/usr/bin/env python3
"""CLI for the isolated, frozen recency-v0.2 experiment."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path

from recency_domain.assessment import (
    build_assessment_outputs,
    validate_assessment_outputs,
)
from recency_domain.citation_pipeline import (
    build_citation_outputs,
    validate_citation_outputs,
)
from recency_domain.config import (
    load_and_validate_config,
    validate_spec_lock,
)
from recency_domain.grant_clock import (
    build_all_grant_clock,
    validate_all_grant_clock,
)
from recency_domain.ipc_detail import (
    stream_candidate_ipc_detail,
    validate_candidate_ipc_detail,
)
from recency_domain.paths import assert_allowed_write_path
from recency_domain.provenance import (
    sealed_baseline_hashes_from_config,
    validate_sealed_baseline,
    validate_sealed_baseline_receipt,
)
from recency_domain.release import (
    REPORT_PATH,
    RUN_ARTIFACT_FILES,
    create_release_staging,
    publish_staged_release,
    stage_run_artifacts,
    stage_selection_summary,
    validate_run_manifest,
    validate_selection_manifest,
    write_run_manifest,
    write_selection_manifest,
)
from recency_domain.source_contract import (
    validate_ipc_source_contract,
    validate_zip_source_contract,
)
from recency_domain.structure import (
    build_structural_outputs,
    validate_structural_outputs,
)
from recency_domain.version_audit import (
    build_version_audit_outputs,
    validate_version_audit_outputs,
)
from recency_domain.wipo import (
    parse_scheme_zip,
    parse_validity_zip,
    parse_warning_symbols_zip,
)
from recency_domain.wipo_sources import validate_wipo_source_bundle

PROJECT_ROOT = Path(__file__).resolve().parents[4]
CONFIG_PATH = PROJECT_ROOT / "config/screening-recency-v0.2.toml"
LOCK_PATH = PROJECT_ROOT / "config/screening-recency-v0.2.lock.json"
METHOD_PATH = PROJECT_ROOT / "04-experiment/variants/recency-v0.2/METHOD.md"
BASELINE_PATH = PROJECT_ROOT / "04-experiment/variants/recency-v0.2/baseline-v0.1.json"
PROCESSED_DIR = PROJECT_ROOT / "03-data/processed/pv-2024-12-31/v1"
RUNTIME_DIR = PROJECT_ROOT / "06-runtime/recency-v0.2"
STRUCTURAL_PAIRS = RUNTIME_DIR / "structural_candidates.parquet"
STRUCTURAL_MEMBERSHIP = RUNTIME_DIR / "structural_membership.parquet"
STRUCTURE_RECEIPT = RUNTIME_DIR / "structure-receipt.json"
IPC_DETAIL = RUNTIME_DIR / "candidate_ipc_at_issue_detail.parquet"
IPC_DETAIL_RECEIPT = RUNTIME_DIR / "ipc-detail-receipt.json"
IPC_SOURCE_CONTRACT = (
    PROJECT_ROOT / "04-experiment/variants/recency-v0.2/source-contract.json"
)
RAW_IPC_ZIP = PROJECT_ROOT / "03-data/raw/patentsview-2024/g_ipc_at_issue.tsv.zip"
DATABASE_PATH = RUNTIME_DIR / "work.duckdb"
STRUCTURE_VALIDATION_DATABASE = RUNTIME_DIR / "validate-structure.duckdb"
WIPO_DIR = RUNTIME_DIR / "wipo-2024.01"
VERSION_COMPONENT_AUDIT = RUNTIME_DIR / "version_component_audit.parquet"
VERSION_PAIR_AUDIT = RUNTIME_DIR / "version_pair_audit.parquet"
ORIGIN_ROLE_AUDIT = RUNTIME_DIR / "origin_role_audit.parquet"
PATENT_SOURCE_CONTRACT = (
    PROJECT_ROOT / "04-experiment/variants/recency-v0.2/patent-source-contract.json"
)
CITATION_SOURCE_CONTRACT = (
    PROJECT_ROOT / "04-experiment/variants/recency-v0.2/citation-source-contract.json"
)
RAW_PATENT_ZIP = PROJECT_ROOT / "03-data/raw/patentsview-2024/g_patent.tsv.zip"
RAW_CITATION_ZIP = (
    PROJECT_ROOT / "03-data/raw/patentsview-2024/g_us_patent_citation.tsv.zip"
)
ALL_GRANT_CLOCK = RUNTIME_DIR / "all_grant_clock.parquet"
CITATION_HITS = RUNTIME_DIR / "citation_hits.parquet"
MEMBER_CITATION_WINDOWS = RUNTIME_DIR / "member_citation_windows.parquet"
PAIR_CITATION_WINDOWS = RUNTIME_DIR / "pair_citation_windows.parquet"
PRIMARY_RANKING = RUNTIME_DIR / "primary_ranking.parquet"
ASSESSMENT_DIR = RUNTIME_DIR / "release-inputs"
CANDIDATE_ASSESSMENT = ASSESSMENT_DIR / "candidate_assessment.parquet"
NUMERIC_PASS_SHORTLIST = ASSESSMENT_DIR / "numeric_pass_shortlist.parquet"
CITATION_NOT_MATURE = ASSESSMENT_DIR / "citation_not_mature_candidates.parquet"
RUN_SUMMARY = ASSESSMENT_DIR / "run-summary.json"
PRIMARY_RANKING_CSV = ASSESSMENT_DIR / "primary_ranking.csv"
NUMERIC_PASS_CSV = ASSESSMENT_DIR / "numeric_pass_shortlist.csv"
CITATION_NOT_MATURE_CSV = ASSESSMENT_DIR / "citation_not_mature_candidates.csv"
SELECTION_SUMMARY = ASSESSMENT_DIR / "selection-summary.json"
OUTPUT_DIR = PROJECT_ROOT / "04-experiment/output/recency-v0.2"
REPORT_FILE = PROJECT_ROOT / REPORT_PATH


def _emit(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _atomic_json(path: Path, payload: object) -> None:
    path = assert_allowed_write_path(PROJECT_ROOT, path)
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path, follow_symlinks=False)
        temporary.unlink()
    except BaseException:
        if "temporary" in locals():
            temporary.unlink(missing_ok=True)
        raise


def freeze_check() -> dict[str, object]:
    issues = validate_spec_lock(
        config_path=CONFIG_PATH,
        method_path=METHOD_PATH,
        lock_path=LOCK_PATH,
    )
    try:
        load_and_validate_config(CONFIG_PATH)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        issues.append(f"CONFIG_INVALID:{type(exc).__name__}")
    try:
        expected_hashes = sealed_baseline_hashes_from_config(CONFIG_PATH)
    except (KeyError, OSError, TypeError, ValueError):
        issues.append("SEALED_BASELINE_CONFIG_INVALID")
    else:
        _, receipt_issues = validate_sealed_baseline_receipt(
            BASELINE_PATH, expected_hashes
        )
        issues.extend(receipt_issues)
        issues.extend(validate_sealed_baseline(PROJECT_ROOT, expected_hashes))
    return {
        "status": "PASS" if not issues else "FAIL",
        "spec_version": "recency-v0.2",
        "stage": "freeze-check",
        "issues": issues,
    }


def build_structure() -> dict[str, object]:
    preflight = freeze_check()
    if preflight["issues"]:
        return preflight
    for path in (STRUCTURAL_PAIRS, STRUCTURAL_MEMBERSHIP, STRUCTURE_RECEIPT):
        assert_allowed_write_path(PROJECT_ROOT, path)
        if path.exists():
            raise FileExistsError(path)
    assert_allowed_write_path(PROJECT_ROOT, DATABASE_PATH)
    result = build_structural_outputs(
        database_path=DATABASE_PATH,
        pair_stats_path=PROCESSED_DIR / "pair_stats_basic.parquet",
        patent_clock_path=PROCESSED_DIR / "patent_clock.parquet",
        patent_ipc_path=PROCESSED_DIR / "patent_ipc_main_group.parquet",
        pair_output_path=STRUCTURAL_PAIRS,
        membership_output_path=STRUCTURAL_MEMBERSHIP,
        config=load_and_validate_config(CONFIG_PATH),
    )
    payload = {
        "status": "PASS",
        "spec_version": "recency-v0.2",
        "stage": "structure",
        "outputs": {
            "pairs": str(STRUCTURAL_PAIRS.relative_to(PROJECT_ROOT)),
            "membership": str(STRUCTURAL_MEMBERSHIP.relative_to(PROJECT_ROOT)),
        },
        "counts": asdict(result),
        "issues": [],
    }
    _atomic_json(STRUCTURE_RECEIPT, payload)
    return payload


def extract_ipc_detail() -> dict[str, object]:
    preflight = freeze_check()
    issues = list(preflight["issues"])
    if not STRUCTURAL_MEMBERSHIP.is_file():
        issues.append("STRUCTURAL_MEMBERSHIP_MISSING")
    issues.extend(
        validate_ipc_source_contract(
            archive_path=RAW_IPC_ZIP,
            contract_path=IPC_SOURCE_CONTRACT,
        )
    )
    if issues:
        return {
            "status": "FAIL",
            "spec_version": "recency-v0.2",
            "stage": "ipc-detail",
            "issues": issues,
        }
    for path in (IPC_DETAIL, IPC_DETAIL_RECEIPT):
        assert_allowed_write_path(PROJECT_ROOT, path)
        if path.exists():
            raise FileExistsError(path)
    result = stream_candidate_ipc_detail(
        zip_path=RAW_IPC_ZIP,
        zip_member="g_ipc_at_issue.tsv",
        membership_path=STRUCTURAL_MEMBERSHIP,
        output_path=IPC_DETAIL,
    )
    payload = {
        "status": "PASS",
        "spec_version": "recency-v0.2",
        "stage": "ipc-detail",
        "output": str(IPC_DETAIL.relative_to(PROJECT_ROOT)),
        "counts": asdict(result),
        "issues": [],
    }
    _atomic_json(IPC_DETAIL_RECEIPT, payload)
    return payload


def validate_raw_sources_stage() -> dict[str, object]:
    issues = list(freeze_check()["issues"])
    for archive, contract, prefix in (
        (RAW_IPC_ZIP, IPC_SOURCE_CONTRACT, "IPC_SOURCE"),
        (RAW_PATENT_ZIP, PATENT_SOURCE_CONTRACT, "PATENT_SOURCE"),
        (RAW_CITATION_ZIP, CITATION_SOURCE_CONTRACT, "CITATION_SOURCE"),
    ):
        issues.extend(
            validate_zip_source_contract(
                archive_path=archive,
                contract_path=contract,
                issue_prefix=prefix,
            )
        )
    return {
        "status": "PASS" if not issues else "FAIL",
        "spec_version": "recency-v0.2",
        "stage": "raw-source-contracts",
        "issues": issues,
    }


def validate_ipc_detail_stage() -> dict[str, object]:
    issues = list(freeze_check()["issues"])
    issues.extend(
        validate_ipc_source_contract(
            archive_path=RAW_IPC_ZIP,
            contract_path=IPC_SOURCE_CONTRACT,
        )
    )
    if not STRUCTURAL_MEMBERSHIP.is_file():
        issues.append("STRUCTURAL_MEMBERSHIP_MISSING")
    if not issues:
        issues.extend(
            validate_candidate_ipc_detail(
                zip_path=RAW_IPC_ZIP,
                zip_member="g_ipc_at_issue.tsv",
                membership_path=STRUCTURAL_MEMBERSHIP,
                output_path=IPC_DETAIL,
            )
        )
    return {
        "status": "PASS" if not issues else "FAIL",
        "spec_version": "recency-v0.2",
        "stage": "validate-ipc-detail",
        "issues": issues,
    }


def validate_structure_stage() -> dict[str, object]:
    issues = list(freeze_check()["issues"])
    issues.extend(
        validate_structural_outputs(
            database_path=STRUCTURE_VALIDATION_DATABASE,
            pair_stats_path=PROCESSED_DIR / "pair_stats_basic.parquet",
            patent_clock_path=PROCESSED_DIR / "patent_clock.parquet",
            patent_ipc_path=PROCESSED_DIR / "patent_ipc_main_group.parquet",
            pair_output_path=STRUCTURAL_PAIRS,
            membership_output_path=STRUCTURAL_MEMBERSHIP,
            config=load_and_validate_config(CONFIG_PATH),
        )
    )
    return {
        "status": "PASS" if not issues else "FAIL",
        "spec_version": "recency-v0.2",
        "stage": "validate-structure",
        "issues": issues,
    }


def _load_wipo_evidence() -> tuple[dict, dict, set[str]]:
    scheme = parse_scheme_zip(
        WIPO_DIR / "ipc_scheme_20240101.zip",
        "EN_ipc_scheme_20240101.xml",
    )
    validity = parse_validity_zip(
        WIPO_DIR / "ipcr_validity_20240101_core_2024.zip",
        "ipcr_validity_20240101_core_2024.xml",
    )
    warnings = parse_warning_symbols_zip(
        WIPO_DIR / "ipc_warnings_20240101.zip",
        "EN_ipc_warnings_20240101.xml",
    )
    return scheme, validity, warnings


def _version_preflight() -> tuple[list[str], dict[str, object]]:
    issues = list(freeze_check()["issues"])
    source_issues, source_receipt = validate_wipo_source_bundle(
        project_root=PROJECT_ROOT
    )
    issues.extend(source_issues)
    if not STRUCTURAL_PAIRS.is_file() or not STRUCTURAL_MEMBERSHIP.is_file():
        issues.append("STRUCTURAL_OUTPUTS_MISSING")
    if not IPC_DETAIL.is_file():
        issues.append("IPC_DETAIL_MISSING")
    return issues, source_receipt


def build_version_audit_stage() -> dict[str, object]:
    issues, source_receipt = _version_preflight()
    if issues:
        return {
            "status": "FAIL",
            "spec_version": "recency-v0.2",
            "stage": "version-audit",
            "issues": issues,
            "wipo_sources": source_receipt,
        }
    for path in (
        VERSION_COMPONENT_AUDIT,
        VERSION_PAIR_AUDIT,
        ORIGIN_ROLE_AUDIT,
    ):
        assert_allowed_write_path(PROJECT_ROOT, path)
        if path.exists():
            raise FileExistsError(path)
    scheme, validity, warnings = _load_wipo_evidence()
    config = load_and_validate_config(CONFIG_PATH)
    result = build_version_audit_outputs(
        pair_path=STRUCTURAL_PAIRS,
        membership_path=STRUCTURAL_MEMBERSHIP,
        ipc_detail_path=IPC_DETAIL,
        component_output_path=VERSION_COMPONENT_AUDIT,
        pair_output_path=VERSION_PAIR_AUDIT,
        origin_role_output_path=ORIGIN_ROLE_AUDIT,
        scheme_entries=scheme,
        validity_records=validity,
        warning_symbols=warnings,
        snapshot_date=config.snapshot_date,
        min_code_age_years=config.min_code_age_years,
        version_batch_size=25,
    )
    return {
        "status": "PASS",
        "spec_version": "recency-v0.2",
        "stage": "version-audit",
        "counts": asdict(result),
        "issues": [],
        "wipo_sources": source_receipt,
    }


def validate_version_audit_stage() -> dict[str, object]:
    issues, source_receipt = _version_preflight()
    if not issues:
        scheme, validity, warnings = _load_wipo_evidence()
        config = load_and_validate_config(CONFIG_PATH)
        issues.extend(
            validate_version_audit_outputs(
                pair_path=STRUCTURAL_PAIRS,
                membership_path=STRUCTURAL_MEMBERSHIP,
                ipc_detail_path=IPC_DETAIL,
                component_output_path=VERSION_COMPONENT_AUDIT,
                pair_output_path=VERSION_PAIR_AUDIT,
                origin_role_output_path=ORIGIN_ROLE_AUDIT,
                scheme_entries=scheme,
                validity_records=validity,
                warning_symbols=warnings,
                snapshot_date=config.snapshot_date,
                min_code_age_years=config.min_code_age_years,
                version_batch_size=25,
            )
        )
    return {
        "status": "PASS" if not issues else "FAIL",
        "spec_version": "recency-v0.2",
        "stage": "validate-version-audit",
        "issues": issues,
        "wipo_sources": source_receipt,
    }


def _grant_clock_preflight() -> list[str]:
    issues = list(freeze_check()["issues"])
    issues.extend(
        validate_zip_source_contract(
            archive_path=RAW_PATENT_ZIP,
            contract_path=PATENT_SOURCE_CONTRACT,
            issue_prefix="PATENT_SOURCE",
        )
    )
    return issues


def build_grant_clock_stage() -> dict[str, object]:
    issues = _grant_clock_preflight()
    if issues:
        return {
            "status": "FAIL",
            "spec_version": "recency-v0.2",
            "stage": "grant-clock",
            "issues": issues,
        }
    assert_allowed_write_path(PROJECT_ROOT, ALL_GRANT_CLOCK)
    result = build_all_grant_clock(
        zip_path=RAW_PATENT_ZIP,
        zip_member="g_patent.tsv",
        output_path=ALL_GRANT_CLOCK,
    )
    return {
        "status": "PASS",
        "spec_version": "recency-v0.2",
        "stage": "grant-clock",
        "counts": asdict(result),
        "issues": [],
    }


def validate_grant_clock_stage() -> dict[str, object]:
    issues = _grant_clock_preflight()
    if not issues:
        issues.extend(
            validate_all_grant_clock(
                zip_path=RAW_PATENT_ZIP,
                zip_member="g_patent.tsv",
                output_path=ALL_GRANT_CLOCK,
            )
        )
    return {
        "status": "PASS" if not issues else "FAIL",
        "spec_version": "recency-v0.2",
        "stage": "validate-grant-clock",
        "issues": issues,
    }


def _citation_preflight() -> list[str]:
    issues = list(freeze_check()["issues"])
    issues.extend(
        validate_zip_source_contract(
            archive_path=RAW_CITATION_ZIP,
            contract_path=CITATION_SOURCE_CONTRACT,
            issue_prefix="CITATION_SOURCE",
        )
    )
    for path, issue in (
        (STRUCTURAL_PAIRS, "STRUCTURAL_PAIRS_MISSING"),
        (STRUCTURAL_MEMBERSHIP, "STRUCTURAL_MEMBERSHIP_MISSING"),
        (ALL_GRANT_CLOCK, "ALL_GRANT_CLOCK_MISSING"),
    ):
        if not path.is_file():
            issues.append(issue)
    return issues


def build_citation_stage() -> dict[str, object]:
    issues = _citation_preflight()
    if issues:
        return {
            "status": "FAIL",
            "spec_version": "recency-v0.2",
            "stage": "citation",
            "issues": issues,
        }
    for path in (
        CITATION_HITS,
        MEMBER_CITATION_WINDOWS,
        PAIR_CITATION_WINDOWS,
        PRIMARY_RANKING,
    ):
        assert_allowed_write_path(PROJECT_ROOT, path)
    result = build_citation_outputs(
        structural_pairs_path=STRUCTURAL_PAIRS,
        structural_membership_path=STRUCTURAL_MEMBERSHIP,
        all_grant_clock_path=ALL_GRANT_CLOCK,
        citation_zip_path=RAW_CITATION_ZIP,
        citation_zip_member="g_us_patent_citation.tsv",
        filtered_hits_output_path=CITATION_HITS,
        member_window_output_path=MEMBER_CITATION_WINDOWS,
        pair_window_output_path=PAIR_CITATION_WINDOWS,
        primary_ranking_output_path=PRIMARY_RANKING,
        config=load_and_validate_config(CONFIG_PATH),
    )
    return {
        "status": "PASS",
        "spec_version": "recency-v0.2",
        "stage": "citation",
        "counts": asdict(result),
        "issues": [],
    }


def validate_citation_stage() -> dict[str, object]:
    issues = _citation_preflight()
    if not issues:
        issues.extend(
            validate_citation_outputs(
                structural_pairs_path=STRUCTURAL_PAIRS,
                structural_membership_path=STRUCTURAL_MEMBERSHIP,
                all_grant_clock_path=ALL_GRANT_CLOCK,
                citation_zip_path=RAW_CITATION_ZIP,
                citation_zip_member="g_us_patent_citation.tsv",
                filtered_hits_output_path=CITATION_HITS,
                member_window_output_path=MEMBER_CITATION_WINDOWS,
                pair_window_output_path=PAIR_CITATION_WINDOWS,
                primary_ranking_output_path=PRIMARY_RANKING,
                config=load_and_validate_config(CONFIG_PATH),
            )
        )
    return {
        "status": "PASS" if not issues else "FAIL",
        "spec_version": "recency-v0.2",
        "stage": "validate-citation",
        "issues": issues,
    }


def _assessment_arguments() -> dict[str, object]:
    return {
        "structural_pairs_path": STRUCTURAL_PAIRS,
        "structural_membership_path": STRUCTURAL_MEMBERSHIP,
        "version_pair_audit_path": VERSION_PAIR_AUDIT,
        "primary_ranking_path": PRIMARY_RANKING,
        "pair_citation_windows_path": PAIR_CITATION_WINDOWS,
        "candidate_assessment_output_path": CANDIDATE_ASSESSMENT,
        "numeric_pass_output_path": NUMERIC_PASS_SHORTLIST,
        "citation_not_mature_output_path": CITATION_NOT_MATURE,
        "run_summary_output_path": RUN_SUMMARY,
        "primary_ranking_csv_output_path": PRIMARY_RANKING_CSV,
        "numeric_pass_csv_output_path": NUMERIC_PASS_CSV,
        "citation_not_mature_csv_output_path": CITATION_NOT_MATURE_CSV,
        "config": load_and_validate_config(CONFIG_PATH),
    }


def build_assessment_stage() -> dict[str, object]:
    issues = list(freeze_check()["issues"])
    if issues:
        return {
            "status": "FAIL",
            "spec_version": "recency-v0.2",
            "stage": "assessment",
            "issues": issues,
        }
    for path in (
        CANDIDATE_ASSESSMENT,
        NUMERIC_PASS_SHORTLIST,
        CITATION_NOT_MATURE,
        RUN_SUMMARY,
        PRIMARY_RANKING_CSV,
        NUMERIC_PASS_CSV,
        CITATION_NOT_MATURE_CSV,
    ):
        assert_allowed_write_path(PROJECT_ROOT, path)
    result = build_assessment_outputs(**_assessment_arguments())
    return {
        "status": "PASS",
        "spec_version": "recency-v0.2",
        "stage": "assessment",
        "counts": asdict(result),
        "issues": [],
    }


def validate_assessment_stage() -> dict[str, object]:
    issues = list(freeze_check()["issues"])
    if not issues:
        issues.extend(validate_assessment_outputs(**_assessment_arguments()))
    return {
        "status": "PASS" if not issues else "FAIL",
        "spec_version": "recency-v0.2",
        "stage": "validate-assessment",
        "issues": issues,
    }


def _core_validation_receipts() -> dict[str, dict[str, object]]:
    return {
        "freeze-check": freeze_check(),
        "raw-source-contracts": validate_raw_sources_stage(),
        "validate-structure": validate_structure_stage(),
        "validate-ipc-detail": validate_ipc_detail_stage(),
        "validate-version-audit": validate_version_audit_stage(),
        "validate-grant-clock": validate_grant_clock_stage(),
        "validate-citation": validate_citation_stage(),
        "validate-assessment": validate_assessment_stage(),
    }


def validate_all_stage() -> dict[str, object]:
    receipts = _core_validation_receipts()
    issues = [
        f"STAGE_FAILED:{stage}"
        for stage, receipt in receipts.items()
        if receipt.get("status") != "PASS" or receipt.get("issues") != []
    ]
    return {
        "status": "PASS" if not issues else "FAIL",
        "spec_version": "recency-v0.2",
        "stage": "validate-all",
        "issues": issues,
        "receipts": receipts,
    }


def _run_artifact_sources() -> dict[str, Path]:
    runtime_sources = {
        "structural_candidates.parquet": STRUCTURAL_PAIRS,
        "structural_membership.parquet": STRUCTURAL_MEMBERSHIP,
        "candidate_ipc_at_issue_detail.parquet": IPC_DETAIL,
        "version_component_audit.parquet": VERSION_COMPONENT_AUDIT,
        "version_pair_audit.parquet": VERSION_PAIR_AUDIT,
        "origin_role_audit.parquet": ORIGIN_ROLE_AUDIT,
        "citation_hits.parquet": CITATION_HITS,
        "member_citation_windows.parquet": MEMBER_CITATION_WINDOWS,
        "pair_citation_windows.parquet": PAIR_CITATION_WINDOWS,
        "primary_ranking.parquet": PRIMARY_RANKING,
        "candidate_assessment.parquet": CANDIDATE_ASSESSMENT,
        "numeric_pass_shortlist.parquet": NUMERIC_PASS_SHORTLIST,
        "citation_not_mature_candidates.parquet": CITATION_NOT_MATURE,
        "run-summary.json": RUN_SUMMARY,
        "primary_ranking.csv": PRIMARY_RANKING_CSV,
        "numeric_pass_shortlist.csv": NUMERIC_PASS_CSV,
        "citation_not_mature_candidates.csv": CITATION_NOT_MATURE_CSV,
    }
    if set(runtime_sources) != set(RUN_ARTIFACT_FILES):
        raise RuntimeError("run artifact source allowlist drift")
    return runtime_sources


def _ensure_selection_summary() -> dict[str, object]:
    expected = {
        "schema_version": "recency-selection-summary-v1",
        "spec_version": "recency-v0.2",
        "run_status": "NO_RECENT_TARGET_FOUND_UNDER_RECENCY_V0.2",
        "numeric_pass_count": 0,
        "audit_queue_exhausted": True,
        "selected_pair": None,
        "report_path": REPORT_PATH,
    }
    if SELECTION_SUMMARY.is_file():
        observed = json.loads(SELECTION_SUMMARY.read_text(encoding="utf-8"))
        if observed != expected:
            raise ValueError("selection summary source mismatch")
    else:
        _atomic_json(SELECTION_SUMMARY, expected)
    return expected


def publish_release_stage() -> dict[str, object]:
    validation = validate_all_stage()
    if validation["issues"]:
        return validation
    if not REPORT_FILE.is_file():
        return {
            "status": "FAIL",
            "spec_version": "recency-v0.2",
            "stage": "publish-release",
            "issues": ["REPORT_MISSING"],
        }
    _ensure_selection_summary()
    staging = create_release_staging(OUTPUT_DIR)
    stage_run_artifacts(staging, _run_artifact_sources())
    write_run_manifest(
        project_root=PROJECT_ROOT,
        staging_dir=staging,
        core_receipts=validation["receipts"],
    )
    stage_selection_summary(staging, SELECTION_SUMMARY)
    write_selection_manifest(project_root=PROJECT_ROOT, staging_dir=staging)
    published = publish_staged_release(
        project_root=PROJECT_ROOT,
        staging_dir=staging,
        output_dir=OUTPUT_DIR,
    )
    return {
        "status": "PASS",
        "spec_version": "recency-v0.2",
        "stage": "publish-release",
        "output_dir": str(published.relative_to(PROJECT_ROOT)),
        "issues": [],
    }


def validate_release_stage() -> dict[str, object]:
    validation = validate_all_stage()
    issues = list(validation["issues"])
    issues.extend(validate_run_manifest(PROJECT_ROOT, OUTPUT_DIR, stage="final"))
    issues.extend(validate_selection_manifest(PROJECT_ROOT, OUTPUT_DIR))
    try:
        manifest = json.loads(
            (OUTPUT_DIR / "run-manifest.json").read_text(encoding="utf-8")
        )
        if manifest.get("core_receipts") != validation["receipts"]:
            issues.append("RUN_MANIFEST_CURRENT_CORE_RECEIPTS_MISMATCH")
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        issues.append("RUN_MANIFEST_CURRENT_CORE_RECEIPTS_UNREADABLE")
    issues = list(dict.fromkeys(issues))
    return {
        "status": "PASS" if not issues else "FAIL",
        "spec_version": "recency-v0.2",
        "stage": "validate-release",
        "issues": issues,
        "receipts": validation["receipts"],
    }


def plan() -> dict[str, object]:
    """Describe the locked paths without opening candidate data."""

    return {
        **freeze_check(),
        "candidate_query_executed": False,
        "runtime_dir": str(RUNTIME_DIR.relative_to(PROJECT_ROOT)),
        "output_dir": "04-experiment/output/recency-v0.2",
        "primary_order": "origin_date DESC, code_a ASC, code_b ASC",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "plan",
            "freeze-check",
            "build-structure",
            "validate-raw-sources",
            "extract-ipc-detail",
            "validate-ipc-detail",
            "validate-structure",
            "build-version-audit",
            "validate-version-audit",
            "build-grant-clock",
            "validate-grant-clock",
            "build-citation",
            "validate-citation",
            "build-assessment",
            "validate-assessment",
            "validate-all",
            "publish-release",
            "validate-release",
        ),
    )
    return parser


def main() -> None:
    command = build_parser().parse_args().command
    if command == "plan":
        payload = plan()
    elif command == "freeze-check":
        payload = freeze_check()
    elif command == "build-structure":
        payload = build_structure()
    elif command == "validate-raw-sources":
        payload = validate_raw_sources_stage()
    elif command == "extract-ipc-detail":
        payload = extract_ipc_detail()
    elif command == "validate-ipc-detail":
        payload = validate_ipc_detail_stage()
    elif command == "validate-structure":
        payload = validate_structure_stage()
    elif command == "build-version-audit":
        payload = build_version_audit_stage()
    elif command == "validate-version-audit":
        payload = validate_version_audit_stage()
    elif command == "build-grant-clock":
        payload = build_grant_clock_stage()
    elif command == "validate-grant-clock":
        payload = validate_grant_clock_stage()
    elif command == "build-citation":
        payload = build_citation_stage()
    elif command == "validate-citation":
        payload = validate_citation_stage()
    elif command == "build-assessment":
        payload = build_assessment_stage()
    elif command == "validate-assessment":
        payload = validate_assessment_stage()
    elif command == "validate-all":
        payload = validate_all_stage()
    elif command == "publish-release":
        payload = publish_release_stage()
    else:
        payload = validate_release_stage()
    _emit(payload)
    if payload.get("status") != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
