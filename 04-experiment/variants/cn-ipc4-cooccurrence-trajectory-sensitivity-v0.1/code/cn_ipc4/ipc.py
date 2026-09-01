from __future__ import annotations

import re


_CANONICAL_MAIN_GROUP = re.compile(
    r"^(?P<subclass>[A-H](?:0[1-9]|[1-9][0-9])[A-Z])"
    r"(?:[1-9]|[1-9][0-9]{1,3})$"
)


def canonical_ipc_subclass(main_group: str) -> str | None:
    """Return a structured IPC subclass from one canonical main group."""

    if not isinstance(main_group, str):
        return None
    match = _CANONICAL_MAIN_GROUP.fullmatch(main_group)
    return match.group("subclass") if match is not None else None
