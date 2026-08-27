from __future__ import annotations

from dataclasses import dataclass
import re


FULL_SYMBOL_PATTERN = re.compile(
    r"^([A-H])([0-9]{2})([A-Z])([0-9]+)/([0-9]+)$"
)


@dataclass(frozen=True)
class IPCParseResult:
    main_groups: tuple[str, ...]
    held_tokens: tuple[str, ...]
    status: str


def normalize_ipc_field(value: object) -> IPCParseResult:
    """Parse a semicolon-delimited IPC field into canonical main groups.

    Tokens with role-like suffixes or malformed structure remain held. They are
    never silently repaired into pair-forming assignments.
    """

    raw = "" if value is None else str(value)
    main_groups: set[str] = set()
    held_tokens: list[str] = []
    for item in raw.split(";"):
        token = re.sub(r"\s+", "", item).upper()
        if not token:
            continue
        match = FULL_SYMBOL_PATTERN.fullmatch(token)
        if match is None:
            held_tokens.append(token)
            continue
        section, ipc_class, subclass, main_group, _ = match.groups()
        if int(main_group) <= 0:
            held_tokens.append(token)
            continue
        main_groups.add(
            f"{section}{int(ipc_class):02d}{subclass}{int(main_group)}"
        )

    if main_groups and not held_tokens:
        status = "PASS"
    elif main_groups:
        status = "PARTIAL_HOLD"
    else:
        status = "HOLD"
    return IPCParseResult(
        main_groups=tuple(sorted(main_groups)),
        held_tokens=tuple(held_tokens),
        status=status,
    )
