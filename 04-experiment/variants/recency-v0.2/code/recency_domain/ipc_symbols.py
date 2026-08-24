"""Canonical IPC symbols and at-issue I/N/ST.8 role rollups."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class ComponentRole:
    role: str
    has_inventive: bool
    has_non_inventive: bool
    has_unknown: bool
    has_strong_basic_human_inventive: bool
    exact_symbol_conflict_count: int
    exact_symbol_count: int


def canonical_main_group(
    section: str | None,
    ipc_class: str | None,
    subclass: str | None,
    main_group: str | None,
) -> str:
    section_value = (section or "").strip().upper()
    subclass_value = (subclass or "").strip().upper()
    class_value = (ipc_class or "").strip()
    group_value = (main_group or "").strip()
    if not re.fullmatch(r"[A-H]", section_value):
        raise ValueError("invalid IPC section")
    if not re.fullmatch(r"[A-Z]", subclass_value):
        raise ValueError("invalid IPC subclass")
    if not class_value.isdigit() or not 1 <= int(class_value) <= 99:
        raise ValueError("invalid IPC class")
    if not group_value.isdigit() or not 1 <= int(group_value) <= 9999:
        raise ValueError("invalid IPC main group")
    return f"{section_value}{int(class_value):02d}{subclass_value}{int(group_value)}"


def canonical_full_symbol(
    section: str | None,
    ipc_class: str | None,
    subclass: str | None,
    main_group: str | None,
    subgroup: str | None,
) -> str:
    main = canonical_main_group(section, ipc_class, subclass, main_group)
    subgroup_value = (subgroup or "").strip()
    if not subgroup_value.isdigit() or not 0 <= int(subgroup_value) <= 999999:
        raise ValueError("invalid IPC subgroup")
    prefix, group = main[:4], int(main[4:])
    return f"{prefix}{group:04d}{int(subgroup_value):06d}"


def rollup_component_role(
    rows: Iterable[Mapping[str, object]],
) -> ComponentRole:
    values: list[Mapping[str, object]] = list(rows)
    has_i = any(row.get("classification_value") == "I" for row in values)
    has_n = any(row.get("classification_value") == "N" for row in values)
    has_unknown = (
        any(row.get("classification_value") not in {"I", "N"} for row in values)
        or not values
    )
    strong_i = any(
        row.get("classification_value") == "I"
        and row.get("classification_status") == "B"
        and row.get("classification_data_source") == "H"
        for row in values
    )
    by_symbol: dict[object, set[object]] = defaultdict(set)
    for row in values:
        symbol = row.get("full_symbol")
        if isinstance(symbol, str) and symbol:
            by_symbol[symbol].add(row.get("classification_value"))
    conflicts = sum({"I", "N"}.issubset(roles) for roles in by_symbol.values())
    if has_i and has_n:
        role = "I_AND_N_DESCENDANTS"
    elif has_i and has_unknown:
        role = "I_WITH_UNKNOWN"
    elif has_i:
        role = "I_ONLY"
    elif has_n and has_unknown:
        role = "N_WITH_UNKNOWN"
    elif has_n:
        role = "N_ONLY"
    else:
        role = "UNKNOWN_ONLY"
    return ComponentRole(
        role=role,
        has_inventive=has_i,
        has_non_inventive=has_n,
        has_unknown=has_unknown,
        has_strong_basic_human_inventive=strong_i,
        exact_symbol_conflict_count=conflicts,
        exact_symbol_count=len(by_symbol),
    )
