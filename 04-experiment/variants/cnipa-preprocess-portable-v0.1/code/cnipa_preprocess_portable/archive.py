from __future__ import annotations

import io
import posixpath
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from .source import SourceIdentity, freeze_identity


class ArchiveError(RuntimeError):
    """Raised when an archive cannot be safely inspected."""


@dataclass(frozen=True)
class ArchiveManifest:
    source: SourceIdentity
    members: tuple[str, ...]
    xml_members: tuple[str, ...]
    nested_zip_members: tuple[str, ...]
    nested_xml_counts: dict[str, int]
    uncompressed_bytes: int

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _safe_member_name(name: str) -> str:
    if not name or "\x00" in name or name.startswith("/"):
        raise ArchiveError(f"unsafe archive member: {name!r}")
    normalized = posixpath.normpath(name)
    path = PurePosixPath(name)
    if normalized != name or any(part in {"", ".", ".."} for part in path.parts):
        raise ArchiveError(f"unsafe archive member: {name!r}")
    return name


def _nested_xml_count(raw: bytes, member_name: str, max_members: int) -> int:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as nested:
            infos = nested.infolist()
            if len(infos) > max_members:
                raise ArchiveError(
                    f"nested archive member count exceeds limit: {member_name}"
                )
            if nested.testzip() is not None:
                raise ArchiveError(f"nested CRC check failed: {member_name}")
            names = [_safe_member_name(info.filename) for info in infos]
            if len(names) != len(set(names)):
                raise ArchiveError(f"duplicate nested archive member: {member_name}")
            return sum(
                1
                for info in infos
                if not info.is_dir() and info.filename.lower().endswith(".xml")
            )
    except zipfile.BadZipFile as error:
        raise ArchiveError(f"nested member is not a valid ZIP: {member_name}") from error


def inspect_archive(
    path: Path | str,
    *,
    max_members: int = 100_000,
    max_uncompressed_bytes: int = 8 * 1024**3,
    max_nested_member_bytes: int = 512 * 1024**2,
) -> ArchiveManifest:
    """Inspect one outer archive without extracting it to the filesystem."""

    source = freeze_identity(Path(path))
    members: list[str] = []
    xml_members: list[str] = []
    nested_zip_members: list[str] = []
    nested_xml_counts: dict[str, int] = {}
    uncompressed_bytes = 0
    try:
        with zipfile.ZipFile(source.absolute_path) as outer:
            infos = outer.infolist()
            if len(infos) > max_members:
                raise ArchiveError("outer archive member count exceeds limit")
            if outer.testzip() is not None:
                raise ArchiveError("outer CRC check failed")
            for info in infos:
                name = _safe_member_name(info.filename)
                if name in members:
                    raise ArchiveError(f"duplicate archive member: {name}")
                members.append(name)
                if info.is_dir():
                    continue
                uncompressed_bytes += info.file_size
                if uncompressed_bytes > max_uncompressed_bytes:
                    raise ArchiveError("outer uncompressed size exceeds limit")
                if name.lower().endswith(".xml"):
                    xml_members.append(name)
                if name.lower().endswith(".zip"):
                    if info.file_size > max_nested_member_bytes:
                        raise ArchiveError(f"nested member exceeds limit: {name}")
                    with outer.open(info) as handle:
                        raw = handle.read(max_nested_member_bytes + 1)
                    if len(raw) > max_nested_member_bytes:
                        raise ArchiveError(f"nested member exceeds limit: {name}")
                    nested_zip_members.append(name)
                    nested_xml_counts[name] = _nested_xml_count(
                        raw, name, max_members
                    )
    except zipfile.BadZipFile as error:
        raise ArchiveError(f"outer file is not a valid ZIP: {source.absolute_path}") from error
    source.verify_unchanged()
    return ArchiveManifest(
        source=source,
        members=tuple(members),
        xml_members=tuple(xml_members),
        nested_zip_members=tuple(nested_zip_members),
        nested_xml_counts=nested_xml_counts,
        uncompressed_bytes=uncompressed_bytes,
    )
