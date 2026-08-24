"""Parse WIPO 2024.01 scheme/validity evidence and apply conservative gates."""

from __future__ import annotations

import re
import zipfile
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from xml.etree.ElementTree import iterparse

from .dates import add_years

MAIN_GROUP_RE = re.compile(r"^([A-H])(0[1-9]|[1-9][0-9])([A-Z])([1-9][0-9]*)$")


@dataclass(frozen=True)
class SchemeEntry:
    symbol: str
    entry_type: str
    editions: tuple[date, ...]
    title: str


@dataclass(frozen=True)
class ValidityRecord:
    symbol: str
    entry_type: str
    classification_level: str | None
    validity_from: date
    validity_to: date | None
    core_predecessor: str | None


@dataclass(frozen=True)
class ValiditySummary:
    symbol_first_appearance_date: date
    first_classifying_date: date | None
    current_contiguous_classifying_start: date | None
    specific_scope_episode_start: date | None
    entry_type_at_date: str | None
    record_count: int


@dataclass(frozen=True)
class VersionDecision:
    code: str
    wipo_symbol: str
    disposition: str
    reason_codes: tuple[str, ...]
    scheme_entry_type: str | None
    scheme_title: str | None
    symbol_first_appearance_date: date | None
    first_classifying_date: date | None
    current_contiguous_classifying_start: date | None
    specific_scope_episode_start: date | None
    entry_type_at_origin: str | None


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_edition_list(value: str | None) -> tuple[date, ...]:
    if not value:
        return ()
    return tuple(
        date(int(part[:4]), int(part[4:6]), int(part[6:8]))
        for part in value.split(",")
        if len(part) == 8 and part.isdigit()
    )


def main_group_to_wipo_symbol(code: str) -> str:
    match = MAIN_GROUP_RE.fullmatch(code)
    if match is None:
        raise ValueError(f"invalid canonical IPC main group: {code}")
    section, ipc_class, subclass, main_group = match.groups()
    group_number = int(main_group)
    if group_number > 9999:
        raise ValueError(f"main group exceeds WIPO symbol width: {code}")
    return f"{section}{ipc_class}{subclass}{group_number:04d}000000"


def parse_scheme_zip(path: Path, member: str) -> dict[str, SchemeEntry]:
    entries: dict[str, SchemeEntry] = {}
    with zipfile.ZipFile(path) as archive:
        data = archive.read(member)
    for event, element in iterparse(BytesIO(data), events=("end",)):
        if _local_name(element.tag) != "ipcEntry":
            continue
        symbol = element.attrib.get("symbol")
        entry_type = element.attrib.get("entryType")
        if symbol and entry_type:
            title = " ".join(
                text.strip()
                for child in element.iter()
                if _local_name(child.tag) == "text"
                and (text := child.text)
                and text.strip()
            )
            entries[symbol] = SchemeEntry(
                symbol=symbol,
                entry_type=entry_type,
                editions=_parse_edition_list(element.attrib.get("edition")),
                title=title,
            )
        element.clear()
    return entries


def parse_validity_zip(
    path: Path, member: str
) -> dict[str, tuple[ValidityRecord, ...]]:
    records: dict[str, list[ValidityRecord]] = defaultdict(list)
    with zipfile.ZipFile(path) as archive:
        data = archive.read(member)
    current_section: str | None = None
    current_class: str | None = None
    current_subclass: str | None = None
    for event, element in iterparse(BytesIO(data), events=("end",)):
        local = _local_name(element.tag)
        if local == "subclass-description":
            values = {
                _local_name(child.tag): (child.text or "").strip() for child in element
            }
            current_section = values.get("section")
            current_class = values.get("class")
            current_subclass = values.get("subclass")
            element.clear()
            continue
        if local != "ipcr-symbol":
            continue
        group_values = {
            _local_name(child.tag): (child.text or "").strip() for child in element
        }
        main_group = group_values.get("main-group")
        subgroup = group_values.get("subgroup")
        if (
            current_section
            and current_class
            and current_subclass
            and main_group
            and subgroup is not None
        ):
            symbol = (
                f"{current_section}{int(current_class):02d}{current_subclass}"
                f"{int(main_group):04d}{int(subgroup):06d}"
            )
            start_raw = element.attrib["validity-date-from"]
            end_raw = element.attrib.get("validity-date-to")
            records[symbol].append(
                ValidityRecord(
                    symbol=symbol,
                    entry_type=element.attrib.get("entry-type", ""),
                    classification_level=element.attrib.get("classification-level"),
                    validity_from=date(
                        int(start_raw[:4]), int(start_raw[4:6]), int(start_raw[6:8])
                    ),
                    validity_to=(
                        date(int(end_raw[:4]), int(end_raw[4:6]), int(end_raw[6:8]))
                        if end_raw
                        else None
                    ),
                    core_predecessor=element.attrib.get("core-predecessor"),
                )
            )
        element.clear()
    return {
        symbol: tuple(sorted(values, key=lambda value: value.validity_from))
        for symbol, values in records.items()
    }


def parse_warning_symbols_zip(path: Path, member: str) -> set[str]:
    with zipfile.ZipFile(path) as archive:
        data = archive.read(member)
    symbols: set[str] = set()
    for event, element in iterparse(BytesIO(data), events=("start",)):
        if _local_name(element.tag) == "ipcWarning":
            symbol = element.attrib.get("symbol")
            if symbol:
                symbols.add(symbol)
    return symbols


def summarize_validity(
    records: tuple[ValidityRecord, ...], at_date: date
) -> ValiditySummary:
    if not records:
        raise ValueError("validity records must not be empty")
    first_appearance = min(record.validity_from for record in records)
    classifying = [record for record in records if record.entry_type == "K"]
    first_classifying = (
        min(record.validity_from for record in classifying) if classifying else None
    )
    applicable = [
        record
        for record in records
        if record.validity_from <= at_date
        and (record.validity_to is None or at_date <= record.validity_to)
    ]
    applicable_types = {record.entry_type for record in applicable}
    entry_type = next(iter(applicable_types)) if len(applicable_types) == 1 else None
    scope_start = max((record.validity_from for record in applicable), default=None)

    intervals = sorted(
        (
            record.validity_from,
            record.validity_to or date.max,
        )
        for record in classifying
    )
    merged: list[list[date]] = []
    for start, end in intervals:
        if not merged or start > merged[-1][1] + timedelta(days=1):
            merged.append([start, end])
        elif end > merged[-1][1]:
            merged[-1][1] = end
    contiguous_start = next(
        (start for start, end in merged if start <= at_date <= end), None
    )
    return ValiditySummary(
        symbol_first_appearance_date=first_appearance,
        first_classifying_date=first_classifying,
        current_contiguous_classifying_start=contiguous_start,
        specific_scope_episode_start=scope_start,
        entry_type_at_date=entry_type,
        record_count=len(records),
    )


def _warning_applies(symbol: str, warning_symbols: set[str]) -> bool:
    return any(symbol.startswith(warning) for warning in warning_symbols)


def classify_main_group_version(
    *,
    code: str,
    origin_date: date,
    snapshot_date: date,
    scheme_entries: Mapping[str, SchemeEntry],
    validity_records: Mapping[str, tuple[ValidityRecord, ...]],
    warning_symbols: set[str],
    min_code_age_years: int,
) -> VersionDecision:
    if origin_date > snapshot_date:
        raise ValueError("origin_date must not be after snapshot_date")
    symbol = main_group_to_wipo_symbol(code)
    scheme = scheme_entries.get(symbol)
    records = validity_records.get(symbol)
    if scheme is None or not records:
        return VersionDecision(
            code,
            symbol,
            "CONCORDANCE_REQUIRED",
            ("WIPO_EVIDENCE_MISSING",),
            scheme.entry_type if scheme else None,
            scheme.title if scheme else None,
            None,
            None,
            None,
            None,
            None,
        )
    summary = summarize_validity(records, origin_date)
    common = (
        code,
        symbol,
        scheme.entry_type,
        scheme.title,
        summary.symbol_first_appearance_date,
        summary.first_classifying_date,
        summary.current_contiguous_classifying_start,
        summary.specific_scope_episode_start,
        summary.entry_type_at_date,
    )
    if scheme.entry_type == "I" or summary.entry_type_at_date == "I":
        return VersionDecision(
            common[0], common[1], "FAIL", ("PURE_INDEXING",), *common[2:]
        )
    if scheme.entry_type != "K" or summary.entry_type_at_date != "K":
        return VersionDecision(
            common[0],
            common[1],
            "CONCORDANCE_REQUIRED",
            ("ENTRY_TYPE_HOLD",),
            *common[2:],
        )
    if summary.current_contiguous_classifying_start is None:
        return VersionDecision(
            common[0], common[1], "FAIL", ("NOT_CLASSIFYING_AT_ORIGIN",), *common[2:]
        )
    if (
        add_years(summary.current_contiguous_classifying_start, min_code_age_years)
        > origin_date
    ):
        return VersionDecision(
            common[0], common[1], "FAIL", ("RECENT_CLASSIFYING_CODE",), *common[2:]
        )
    if _warning_applies(symbol, warning_symbols):
        return VersionDecision(
            common[0],
            common[1],
            "CONCORDANCE_REQUIRED",
            ("RECLASSIFICATION_WARNING",),
            *common[2:],
        )

    return VersionDecision(
        common[0],
        common[1],
        "CONCORDANCE_REQUIRED",
        ("HISTORICAL_RCL_NOT_AUDITED",),
        *common[2:],
    )
