"""Combine WIPO code-version evidence with at-issue origin-role evidence."""

from __future__ import annotations

import os
import tempfile
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .ipc_symbols import (
    ComponentRole,
    canonical_full_symbol,
    canonical_main_group,
    rollup_component_role,
)
from .wipo import (
    SchemeEntry,
    ValidityRecord,
    VersionDecision,
    classify_main_group_version,
)


@dataclass(frozen=True)
class VersionAuditBuildResult:
    audited_pair_count: int
    audited_component_count: int
    audited_origin_patent_count: int
    version_pass_pair_count: int
    origin_role_pass_pair_count: int
    audit_pass_pair_count: int


COMPONENT_SCHEMA = pa.schema(
    [
        ("code_a", pa.string()),
        ("code_b", pa.string()),
        ("origin_date", pa.date32()),
        ("version_batch_id", pa.int64()),
        ("component_position", pa.string()),
        ("component_code", pa.string()),
        ("wipo_symbol", pa.string()),
        ("scheme_entry_type", pa.string()),
        ("scheme_title", pa.string()),
        ("symbol_first_appearance_date", pa.date32()),
        ("first_classifying_date", pa.date32()),
        ("current_contiguous_classifying_start", pa.date32()),
        ("specific_scope_episode_start", pa.date32()),
        ("entry_type_at_origin", pa.string()),
        ("version_disposition", pa.string()),
        ("version_reason_codes", pa.list_(pa.string())),
    ]
)


ORIGIN_ROLE_SCHEMA = pa.schema(
    [
        ("code_a", pa.string()),
        ("code_b", pa.string()),
        ("origin_date", pa.date32()),
        ("version_batch_id", pa.int64()),
        ("patent_id", pa.string()),
        ("patent_date", pa.date32()),
        ("code_a_role", pa.string()),
        ("code_b_role", pa.string()),
        ("pair_role", pa.string()),
        ("role_coverage_complete", pa.bool_()),
        ("code_a_has_inventive", pa.bool_()),
        ("code_a_has_non_inventive", pa.bool_()),
        ("code_a_has_unknown", pa.bool_()),
        ("code_b_has_inventive", pa.bool_()),
        ("code_b_has_non_inventive", pa.bool_()),
        ("code_b_has_unknown", pa.bool_()),
        ("code_a_strong_basic_human_inventive", pa.bool_()),
        ("code_b_strong_basic_human_inventive", pa.bool_()),
        ("code_a_exact_symbol_count", pa.int64()),
        ("code_b_exact_symbol_count", pa.int64()),
        ("code_a_exact_symbol_conflict_count", pa.int64()),
        ("code_b_exact_symbol_conflict_count", pa.int64()),
        ("code_a_full_symbol_parse_error_count", pa.int64()),
        ("code_b_full_symbol_parse_error_count", pa.int64()),
        ("code_a_exact_symbols", pa.list_(pa.string())),
        ("code_b_exact_symbols", pa.list_(pa.string())),
        ("action_dates_complete", pa.bool_()),
        ("action_dates_match_grant_date", pa.bool_()),
        ("raw_relevant_row_count", pa.int64()),
    ]
)


PAIR_SCHEMA = pa.schema(
    [
        ("code_a", pa.string()),
        ("code_b", pa.string()),
        ("origin_date", pa.date32()),
        ("version_batch_id", pa.int64()),
        ("patent_count", pa.int64()),
        ("origin_patent_count", pa.int64()),
        ("audited_origin_patent_count", pa.int64()),
        ("origin_role_covered_patent_count", pa.int64()),
        ("origin_joint_ii_patent_count", pa.int64()),
        ("origin_action_date_complete_patent_count", pa.int64()),
        ("origin_action_date_match_patent_count", pa.int64()),
        ("origin_full_symbol_parse_error_patent_count", pa.int64()),
        ("code_a_version_disposition", pa.string()),
        ("code_b_version_disposition", pa.string()),
        ("code_a_version_reason_codes", pa.list_(pa.string())),
        ("code_b_version_reason_codes", pa.list_(pa.string())),
        ("version_disposition", pa.string()),
        ("origin_role_disposition", pa.string()),
        ("origin_role_reason_codes", pa.list_(pa.string())),
        ("audit_disposition", pa.string()),
        ("audit_blockers", pa.list_(pa.string())),
    ]
)


def _as_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        if len(text) == 8 and text.isdigit():
            return date(int(text[:4]), int(text[4:6]), int(text[6:8]))
        return date.fromisoformat(text)
    except ValueError:
        return None


def _write_parquet_set(
    rows_and_schemas_and_paths: Iterable[
        tuple[list[dict[str, object]], pa.Schema, Path]
    ],
) -> None:
    staged: list[tuple[Path, Path]] = []
    published: list[tuple[Path, int, int]] = []
    try:
        for rows, schema, output in rows_and_schemas_and_paths:
            final = Path(output)
            if final.exists():
                raise FileExistsError(final)
            final.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                prefix=f".{final.name}.",
                suffix=".tmp",
                dir=final.parent,
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
            pq.write_table(
                pa.Table.from_pylist(rows, schema=schema),
                temporary,
                compression="zstd",
            )
            staged.append((temporary, final))
        for temporary, final in staged:
            source_stat = temporary.stat()
            os.link(temporary, final, follow_symlinks=False)
            published.append((final, source_stat.st_dev, source_stat.st_ino))
            temporary.unlink()
    except BaseException:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)
        for final, expected_device, expected_inode in reversed(published):
            try:
                observed = final.stat()
                if (
                    observed.st_dev == expected_device
                    and observed.st_ino == expected_inode
                ):
                    final.unlink()
            except FileNotFoundError:
                pass
        raise


def _assign_batches(
    pairs: list[dict[str, object]], batch_size: int
) -> dict[tuple[str, str], int]:
    if batch_size <= 0:
        raise ValueError("version_batch_size must be positive")
    ordered = sorted(
        pairs,
        key=lambda row: (
            -_require_date(row.get("origin_date"), "origin_date").toordinal(),
            str(row["code_a"]),
            str(row["code_b"]),
        ),
    )
    groups: list[list[dict[str, object]]] = []
    for row in ordered:
        origin = _require_date(row.get("origin_date"), "origin_date")
        if (
            not groups
            or _require_date(groups[-1][0].get("origin_date"), "origin_date") != origin
        ):
            groups.append([])
        groups[-1].append(row)

    result: dict[tuple[str, str], int] = {}
    batch_id = 1
    batch_count = 0
    for group in groups:
        if batch_count and batch_count + len(group) > batch_size:
            batch_id += 1
            batch_count = 0
        for row in group:
            key = (str(row["code_a"]), str(row["code_b"]))
            result[key] = batch_id
        batch_count += len(group)
    return result


def _require_date(value: object, name: str) -> date:
    parsed = _as_date(value)
    if parsed is None:
        raise ValueError(f"{name} must be a valid date")
    return parsed


def _raw_rows_by_patent_and_code(
    detail_rows: Iterable[dict[str, object]],
) -> dict[tuple[str, str], list[dict[str, object]]]:
    grouped: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for raw in detail_rows:
        try:
            main = canonical_main_group(
                raw.get("section"),
                raw.get("ipc_class"),
                raw.get("subclass"),
                raw.get("main_group"),
            )
        except ValueError:
            continue
        try:
            full = canonical_full_symbol(
                raw.get("section"),
                raw.get("ipc_class"),
                raw.get("subclass"),
                raw.get("main_group"),
                raw.get("subgroup"),
            )
            parse_error = False
        except ValueError:
            full = None
            parse_error = True
        row = dict(raw)
        row["full_symbol"] = full
        row["full_symbol_parse_error"] = parse_error
        grouped[(str(raw.get("patent_id") or ""), main)].append(row)
    return grouped


def _pair_role(left: ComponentRole, right: ComponentRole) -> str:
    if not (left.has_inventive or left.has_non_inventive):
        return "UNKNOWN"
    if not (right.has_inventive or right.has_non_inventive):
        return "UNKNOWN"
    if left.has_inventive and right.has_inventive:
        return "II"
    if left.has_inventive:
        return "IN"
    if right.has_inventive:
        return "NI"
    return "NN"


def _component_row(
    *,
    pair: dict[str, object],
    batch_id: int,
    position: str,
    decision: VersionDecision,
) -> dict[str, object]:
    return {
        "code_a": str(pair["code_a"]),
        "code_b": str(pair["code_b"]),
        "origin_date": _require_date(pair.get("origin_date"), "origin_date"),
        "version_batch_id": batch_id,
        "component_position": position,
        "component_code": decision.code,
        "wipo_symbol": decision.wipo_symbol,
        "scheme_entry_type": decision.scheme_entry_type,
        "scheme_title": decision.scheme_title,
        "symbol_first_appearance_date": decision.symbol_first_appearance_date,
        "first_classifying_date": decision.first_classifying_date,
        "current_contiguous_classifying_start": (
            decision.current_contiguous_classifying_start
        ),
        "specific_scope_episode_start": decision.specific_scope_episode_start,
        "entry_type_at_origin": decision.entry_type_at_origin,
        "version_disposition": decision.disposition,
        "version_reason_codes": list(decision.reason_codes),
    }


def _pair_version_disposition(left: VersionDecision, right: VersionDecision) -> str:
    dispositions = {left.disposition, right.disposition}
    if "FAIL" in dispositions:
        return "FAIL"
    if "CONCORDANCE_REQUIRED" in dispositions:
        return "CONCORDANCE_REQUIRED"
    if dispositions == {"PASS"}:
        return "PASS"
    return "CONCORDANCE_REQUIRED"


def build_version_audit_outputs(
    *,
    pair_path: Path,
    membership_path: Path,
    ipc_detail_path: Path,
    component_output_path: Path,
    pair_output_path: Path,
    origin_role_output_path: Path,
    scheme_entries: Mapping[str, SchemeEntry],
    validity_records: Mapping[str, tuple[ValidityRecord, ...]],
    warning_symbols: set[str],
    snapshot_date: date,
    min_code_age_years: int,
    version_batch_size: int,
) -> VersionAuditBuildResult:
    """Audit primary structural pairs without changing their objective ordering."""

    primary_pairs = [
        row
        for row in pq.read_table(pair_path).to_pylist()
        if row.get("meets_primary_scale_30") is True
    ]
    if not primary_pairs:
        raise ValueError("no primary-scale structural pairs to audit")
    pair_keys = {(str(row["code_a"]), str(row["code_b"])) for row in primary_pairs}
    if len(pair_keys) != len(primary_pairs):
        raise ValueError("primary pair keys must be unique")

    membership_rows = [
        row
        for row in pq.read_table(membership_path).to_pylist()
        if (str(row.get("code_a")), str(row.get("code_b"))) in pair_keys
    ]
    origin_members: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for row in membership_rows:
        if row.get("is_origin_patent") is True:
            origin_members[(str(row["code_a"]), str(row["code_b"]))].append(row)

    detail_grouped = _raw_rows_by_patent_and_code(
        pq.read_table(ipc_detail_path).to_pylist()
    )
    batches = _assign_batches(primary_pairs, version_batch_size)
    component_rows: list[dict[str, object]] = []
    role_rows: list[dict[str, object]] = []
    pair_rows: list[dict[str, object]] = []

    ordered_pairs = sorted(
        primary_pairs,
        key=lambda row: (
            -_require_date(row.get("origin_date"), "origin_date").toordinal(),
            str(row["code_a"]),
            str(row["code_b"]),
        ),
    )
    for pair in ordered_pairs:
        code_a = str(pair["code_a"])
        code_b = str(pair["code_b"])
        key = (code_a, code_b)
        origin = _require_date(pair.get("origin_date"), "origin_date")
        batch_id = batches[key]
        decision_a = classify_main_group_version(
            code=code_a,
            origin_date=origin,
            snapshot_date=snapshot_date,
            scheme_entries=scheme_entries,
            validity_records=validity_records,
            warning_symbols=warning_symbols,
            min_code_age_years=min_code_age_years,
        )
        decision_b = classify_main_group_version(
            code=code_b,
            origin_date=origin,
            snapshot_date=snapshot_date,
            scheme_entries=scheme_entries,
            validity_records=validity_records,
            warning_symbols=warning_symbols,
            min_code_age_years=min_code_age_years,
        )
        component_rows.extend(
            [
                _component_row(
                    pair=pair,
                    batch_id=batch_id,
                    position="A",
                    decision=decision_a,
                ),
                _component_row(
                    pair=pair,
                    batch_id=batch_id,
                    position="B",
                    decision=decision_b,
                ),
            ]
        )

        expected_origin_count = int(pair.get("origin_patent_count") or 0)
        pair_origin_rows = sorted(
            origin_members.get(key, []), key=lambda row: str(row.get("patent_id"))
        )
        covered_count = 0
        ii_count = 0
        action_complete_count = 0
        action_match_count = 0
        full_symbol_error_patent_count = 0
        for member in pair_origin_rows:
            patent_id = str(member.get("patent_id") or "")
            patent_date = _require_date(member.get("patent_date"), "patent_date")
            raw_a = detail_grouped.get((patent_id, code_a), [])
            raw_b = detail_grouped.get((patent_id, code_b), [])
            role_a = rollup_component_role(raw_a)
            role_b = rollup_component_role(raw_b)
            pair_role = _pair_role(role_a, role_b)
            coverage = pair_role != "UNKNOWN"
            covered_count += int(coverage)
            ii_count += int(pair_role == "II")
            relevant = [*raw_a, *raw_b]
            parse_errors_a = sum(
                row.get("full_symbol_parse_error") is True for row in raw_a
            )
            parse_errors_b = sum(
                row.get("full_symbol_parse_error") is True for row in raw_b
            )
            full_symbol_error_patent_count += int(
                parse_errors_a > 0 or parse_errors_b > 0
            )
            action_dates = [_as_date(row.get("action_date")) for row in relevant]
            action_complete = bool(relevant) and all(
                value is not None for value in action_dates
            )
            action_match = action_complete and all(
                value == patent_date for value in action_dates
            )
            action_complete_count += int(action_complete)
            action_match_count += int(action_match)
            role_rows.append(
                {
                    "code_a": code_a,
                    "code_b": code_b,
                    "origin_date": origin,
                    "version_batch_id": batch_id,
                    "patent_id": patent_id,
                    "patent_date": patent_date,
                    "code_a_role": role_a.role,
                    "code_b_role": role_b.role,
                    "pair_role": pair_role,
                    "role_coverage_complete": coverage,
                    "code_a_has_inventive": role_a.has_inventive,
                    "code_a_has_non_inventive": role_a.has_non_inventive,
                    "code_a_has_unknown": role_a.has_unknown,
                    "code_b_has_inventive": role_b.has_inventive,
                    "code_b_has_non_inventive": role_b.has_non_inventive,
                    "code_b_has_unknown": role_b.has_unknown,
                    "code_a_strong_basic_human_inventive": (
                        role_a.has_strong_basic_human_inventive
                    ),
                    "code_b_strong_basic_human_inventive": (
                        role_b.has_strong_basic_human_inventive
                    ),
                    "code_a_exact_symbol_count": role_a.exact_symbol_count,
                    "code_b_exact_symbol_count": role_b.exact_symbol_count,
                    "code_a_exact_symbol_conflict_count": (
                        role_a.exact_symbol_conflict_count
                    ),
                    "code_b_exact_symbol_conflict_count": (
                        role_b.exact_symbol_conflict_count
                    ),
                    "code_a_full_symbol_parse_error_count": parse_errors_a,
                    "code_b_full_symbol_parse_error_count": parse_errors_b,
                    "code_a_exact_symbols": sorted(
                        {
                            str(row["full_symbol"])
                            for row in raw_a
                            if isinstance(row.get("full_symbol"), str)
                        }
                    ),
                    "code_b_exact_symbols": sorted(
                        {
                            str(row["full_symbol"])
                            for row in raw_b
                            if isinstance(row.get("full_symbol"), str)
                        }
                    ),
                    "action_dates_complete": action_complete,
                    "action_dates_match_grant_date": action_match,
                    "raw_relevant_row_count": len(relevant),
                }
            )

        role_reasons: list[str] = []
        if len(pair_origin_rows) != expected_origin_count:
            role_reasons.append("ORIGIN_COHORT_MEMBERSHIP_INCOMPLETE")
        if covered_count != expected_origin_count:
            role_reasons.append("ORIGIN_ROLE_COVERAGE_INCOMPLETE")
        if action_complete_count != expected_origin_count:
            role_reasons.append("ORIGIN_ACTION_DATE_INCOMPLETE")
        elif action_match_count != expected_origin_count:
            role_reasons.append("ORIGIN_ACTION_DATE_GRANT_MISMATCH")
        if full_symbol_error_patent_count:
            role_reasons.append("ORIGIN_FULL_SYMBOL_EVIDENCE_INCOMPLETE")
        if ii_count == 0 and covered_count == expected_origin_count:
            role_reasons.append("ORIGIN_PAIR_NOT_JOINTLY_INVENTIVE")

        if (
            len(pair_origin_rows) != expected_origin_count
            or covered_count != expected_origin_count
            or action_complete_count != expected_origin_count
            or action_match_count != expected_origin_count
            or full_symbol_error_patent_count
        ):
            role_disposition = "HOLD"
        elif ii_count == 0:
            role_disposition = "FAIL"
        else:
            role_disposition = "PASS"

        version_disposition = _pair_version_disposition(decision_a, decision_b)
        blockers: list[str] = []
        if version_disposition != "PASS":
            blockers.append(f"VERSION_{version_disposition}")
        blockers.extend(role_reasons)
        if version_disposition == "FAIL" or role_disposition == "FAIL":
            audit_disposition = "FAIL"
        elif (
            version_disposition == "CONCORDANCE_REQUIRED" or role_disposition == "HOLD"
        ):
            audit_disposition = "CONCORDANCE_REQUIRED"
        else:
            audit_disposition = "PASS"

        pair_rows.append(
            {
                "code_a": code_a,
                "code_b": code_b,
                "origin_date": origin,
                "version_batch_id": batch_id,
                "patent_count": int(pair["patent_count"]),
                "origin_patent_count": expected_origin_count,
                "audited_origin_patent_count": len(pair_origin_rows),
                "origin_role_covered_patent_count": covered_count,
                "origin_joint_ii_patent_count": ii_count,
                "origin_action_date_complete_patent_count": action_complete_count,
                "origin_action_date_match_patent_count": action_match_count,
                "origin_full_symbol_parse_error_patent_count": (
                    full_symbol_error_patent_count
                ),
                "code_a_version_disposition": decision_a.disposition,
                "code_b_version_disposition": decision_b.disposition,
                "code_a_version_reason_codes": list(decision_a.reason_codes),
                "code_b_version_reason_codes": list(decision_b.reason_codes),
                "version_disposition": version_disposition,
                "origin_role_disposition": role_disposition,
                "origin_role_reason_codes": role_reasons,
                "audit_disposition": audit_disposition,
                "audit_blockers": blockers,
            }
        )

    component_rows.sort(
        key=lambda row: (
            -_require_date(row["origin_date"], "origin_date").toordinal(),
            str(row["code_a"]),
            str(row["code_b"]),
            str(row["component_position"]),
        )
    )
    role_rows.sort(
        key=lambda row: (
            -_require_date(row["origin_date"], "origin_date").toordinal(),
            str(row["code_a"]),
            str(row["code_b"]),
            str(row["patent_id"]),
        )
    )
    _write_parquet_set(
        (
            (component_rows, COMPONENT_SCHEMA, Path(component_output_path)),
            (pair_rows, PAIR_SCHEMA, Path(pair_output_path)),
            (role_rows, ORIGIN_ROLE_SCHEMA, Path(origin_role_output_path)),
        )
    )
    return VersionAuditBuildResult(
        audited_pair_count=len(pair_rows),
        audited_component_count=len(component_rows),
        audited_origin_patent_count=len(role_rows),
        version_pass_pair_count=sum(
            row["version_disposition"] == "PASS" for row in pair_rows
        ),
        origin_role_pass_pair_count=sum(
            row["origin_role_disposition"] == "PASS" for row in pair_rows
        ),
        audit_pass_pair_count=sum(
            row["audit_disposition"] == "PASS" for row in pair_rows
        ),
    )


def validate_version_audit_outputs(
    *,
    pair_path: Path,
    membership_path: Path,
    ipc_detail_path: Path,
    component_output_path: Path,
    pair_output_path: Path,
    origin_role_output_path: Path,
    scheme_entries: Mapping[str, SchemeEntry],
    validity_records: Mapping[str, tuple[ValidityRecord, ...]],
    warning_symbols: set[str],
    snapshot_date: date,
    min_code_age_years: int,
    version_batch_size: int,
) -> list[str]:
    """Independently rebuild all audit rows and compare every published field."""

    required = (
        Path(pair_path),
        Path(membership_path),
        Path(ipc_detail_path),
        Path(component_output_path),
        Path(pair_output_path),
        Path(origin_role_output_path),
    )
    if any(not path.is_file() for path in required):
        return ["VERSION_AUDIT_REQUIRED_INPUT_MISSING"]
    issues: list[str] = []
    try:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            expected_component = root / "components.parquet"
            expected_pair = root / "pairs.parquet"
            expected_roles = root / "roles.parquet"
            build_version_audit_outputs(
                pair_path=pair_path,
                membership_path=membership_path,
                ipc_detail_path=ipc_detail_path,
                component_output_path=expected_component,
                pair_output_path=expected_pair,
                origin_role_output_path=expected_roles,
                scheme_entries=scheme_entries,
                validity_records=validity_records,
                warning_symbols=warning_symbols,
                snapshot_date=snapshot_date,
                min_code_age_years=min_code_age_years,
                version_batch_size=version_batch_size,
            )
            comparisons = (
                (
                    Path(component_output_path),
                    expected_component,
                    "VERSION_COMPONENT_OUTPUT_MISMATCH",
                ),
                (
                    Path(pair_output_path),
                    expected_pair,
                    "VERSION_PAIR_OUTPUT_MISMATCH",
                ),
                (
                    Path(origin_role_output_path),
                    expected_roles,
                    "VERSION_ORIGIN_ROLE_OUTPUT_MISMATCH",
                ),
            )
            for actual_path, expected_path, issue in comparisons:
                actual = pq.read_table(actual_path).combine_chunks()
                expected = pq.read_table(expected_path).combine_chunks()
                if not actual.equals(expected):
                    issues.append(issue)
    except (OSError, TypeError, ValueError, pa.ArrowException):
        return ["VERSION_AUDIT_RECOMPUTE_FAILED"]
    return issues
