from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[5]
RECENCY_CODE_ROOT = (
    PROJECT_ROOT / "04-experiment/variants/recency-v0.2/code"
)
if str(RECENCY_CODE_ROOT) not in sys.path:
    sys.path.insert(0, str(RECENCY_CODE_ROOT))

from recency_domain.wipo import (  # noqa: E402
    SchemeEntry,
    ValidityRecord,
    main_group_to_wipo_symbol,
    summarize_validity,
)


@dataclass(frozen=True)
class CodeVintageEvidence:
    ipc_main_group: str
    wipo_symbol: str
    scheme_entry_type: str | None
    scheme_title: str | None
    symbol_first_appearance_date: date | None
    first_classifying_date: date | None
    current_contiguous_classifying_start: date | None
    entry_type_at_snapshot: str | None
    warning_applies: bool | None
    concordance_status: str


def build_code_vintage_evidence(
    *,
    codes: Iterable[str],
    snapshot_date: date,
    scheme_entries: Mapping[str, SchemeEntry],
    validity_records: Mapping[str, tuple[ValidityRecord, ...]],
    warning_symbols: set[str],
) -> tuple[CodeVintageEvidence, ...]:
    """Build administrative code-vintage evidence without claiming lineage."""

    rows: list[CodeVintageEvidence] = []
    for code in sorted(set(codes)):
        symbol = main_group_to_wipo_symbol(code)
        scheme = scheme_entries.get(symbol)
        records = validity_records.get(symbol)
        if scheme is None or not records:
            rows.append(
                CodeVintageEvidence(
                    ipc_main_group=code,
                    wipo_symbol=symbol,
                    scheme_entry_type=scheme.entry_type if scheme else None,
                    scheme_title=scheme.title if scheme else None,
                    symbol_first_appearance_date=None,
                    first_classifying_date=None,
                    current_contiguous_classifying_start=None,
                    entry_type_at_snapshot=None,
                    warning_applies=None,
                    concordance_status="WIPO_EVIDENCE_MISSING",
                )
            )
            continue
        summary = summarize_validity(records, snapshot_date)
        rows.append(
            CodeVintageEvidence(
                ipc_main_group=code,
                wipo_symbol=symbol,
                scheme_entry_type=scheme.entry_type,
                scheme_title=scheme.title,
                symbol_first_appearance_date=(
                    summary.symbol_first_appearance_date
                ),
                first_classifying_date=summary.first_classifying_date,
                current_contiguous_classifying_start=(
                    summary.current_contiguous_classifying_start
                ),
                entry_type_at_snapshot=summary.entry_type_at_date,
                warning_applies=any(
                    symbol.startswith(warning) for warning in warning_symbols
                ),
                concordance_status="HISTORICAL_RCL_NOT_AUDITED",
            )
        )
    return tuple(rows)
