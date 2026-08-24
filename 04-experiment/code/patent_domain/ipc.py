"""IPC main-group normalization and within-patent pair generation."""

from itertools import combinations
import re
from typing import Iterable


class IPCFormatError(ValueError):
    """Raised when structured IPC fields cannot form a valid main-group code."""


def canonical_ipc_main_group(
    section: object,
    ipc_class: object,
    subclass: object,
    main_group: object,
) -> str:
    """Build a canonical IPC main-group code from structured source columns.

    The compact code has variable length because IPC main-group numbers have
    variable length.  For example, ``H + 3 + M + 007`` becomes ``H03M7``.
    """

    section_text = str(section).strip().upper()
    class_text = str(ipc_class).strip()
    subclass_text = str(subclass).strip().upper()
    main_group_text = str(main_group).strip()

    if len(section_text) != 1 or section_text not in "ABCDEFGH":
        raise IPCFormatError(f"invalid IPC section: {section!r}")
    if not re.fullmatch(r"[0-9]+", class_text) or not 1 <= int(class_text) <= 99:
        raise IPCFormatError(f"invalid IPC class: {ipc_class!r}")
    if len(subclass_text) != 1 or subclass_text not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        raise IPCFormatError(f"invalid IPC subclass: {subclass!r}")
    if not re.fullmatch(r"[0-9]+", main_group_text) or int(main_group_text) <= 0:
        raise IPCFormatError(f"invalid IPC main group: {main_group!r}")

    return (
        f"{section_text}{int(class_text):02d}{subclass_text}"
        f"{int(main_group_text)}"
    )


def unordered_pairs(codes: Iterable[str]) -> list[tuple[str, str]]:
    """Return sorted, unique unordered pairs after within-patent deduplication."""

    unique_codes = sorted(set(codes))
    return list(combinations(unique_codes, 2))
