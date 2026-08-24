from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import asdict, dataclass
from pathlib import Path


class SourceGateError(RuntimeError):
    """Raised when a source file cannot be proven to be stable and regular."""


def _file_token(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
        getattr(value, "st_blocks", 0),
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(8 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _regular_source(path: Path) -> tuple[Path, os.stat_result]:
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = candidate.absolute()
    if candidate.is_symlink():
        raise SourceGateError("source path must not be a symlink")
    try:
        value = candidate.stat(follow_symlinks=False)
    except OSError as error:
        raise SourceGateError(f"source path cannot be read: {error}") from error
    if not stat.S_ISREG(value.st_mode):
        raise SourceGateError("source path must identify a regular file")
    return candidate, value


@dataclass(frozen=True)
class SourceIdentity:
    absolute_path: str
    size: int
    sha256: str
    device: int
    inode: int
    mtime_ns: int
    ctime_ns: int
    blocks: int

    def verify_unchanged(self) -> None:
        source, current = _regular_source(Path(self.absolute_path))
        if source != Path(self.absolute_path):
            raise SourceGateError("source path canonicalization changed")
        if _file_token(current) != (
            self.device,
            self.inode,
            current.st_mode,
            self.size,
            self.mtime_ns,
            self.ctime_ns,
            self.blocks,
        ):
            raise SourceGateError("source metadata changed after freeze")
        if _sha256(source) != self.sha256:
            raise SourceGateError("source SHA-256 changed after freeze")

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def freeze_identity(path: Path | str) -> SourceIdentity:
    source, value = _regular_source(Path(path))
    identity = SourceIdentity(
        absolute_path=str(source),
        size=value.st_size,
        sha256=_sha256(source),
        device=value.st_dev,
        inode=value.st_ino,
        mtime_ns=value.st_mtime_ns,
        ctime_ns=value.st_ctime_ns,
        blocks=getattr(value, "st_blocks", 0),
    )
    identity.verify_unchanged()
    return identity
