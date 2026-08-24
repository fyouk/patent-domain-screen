from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .source import SourceGateError, _regular_source


class MultipartError(RuntimeError):
    """Raised when companion volume layout is incomplete or ambiguous."""


@dataclass(frozen=True)
class CompanionLayout:
    final_volume: Path
    companions: tuple[Path, ...]
    status: str


_COMPANION_RE = re.compile(r"^(?P<stem>.+)\.z(?P<number>[0-9]{2})$")


def resolve_companion_layout(final_volume: Path | str) -> CompanionLayout:
    final, _ = _regular_source(Path(final_volume))
    if final.suffix.lower() != ".zip":
        raise MultipartError("final volume must use the .zip suffix")
    candidates: list[tuple[int, Path]] = []
    for path in final.parent.iterdir():
        match = _COMPANION_RE.fullmatch(path.name)
        if match is None or match.group("stem") != final.stem:
            continue
        if path.is_symlink() or not path.is_file():
            raise MultipartError(f"companion is not a regular file: {path.name}")
        candidates.append((int(match.group("number")), path.resolve()))
    if not candidates:
        return CompanionLayout(final, (), "SINGLE_PART")
    candidates.sort()
    numbers = [number for number, _ in candidates]
    expected = list(range(1, max(numbers) + 1))
    if numbers != expected:
        raise MultipartError(
            f"volume gap for {final.name}: observed {numbers}, expected {expected}"
        )
    return CompanionLayout(
        final_volume=final,
        companions=tuple(path for _, path in candidates),
        status="MULTIPART",
    )
