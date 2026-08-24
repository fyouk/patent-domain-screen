from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path
from typing import Any


class AdapterError(RuntimeError):
    """Raised when a normalization source row cannot be bound safely."""


DATE_RE = re.compile(r"20\d{6}\Z")
VOLUME_RE = re.compile(r"20\d{6}\.z\d{2}\Z")
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
MDTM_RE = re.compile(r"\d{14}\.\d{3}\Z")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(8 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _contained(path: Path, root: Path) -> Path:
    try:
        resolved_root = root.resolve(strict=True)
        resolved = path.resolve(strict=True)
        resolved.relative_to(resolved_root)
    except (OSError, ValueError) as error:
        raise AdapterError(f"source path escapes source root: {path}") from error
    return resolved


def _regular(path: Path) -> os.stat_result:
    if path.is_symlink() or not path.is_file():
        raise AdapterError(f"source is not a regular non-symlink file: {path}")
    result = path.stat()
    if not stat.S_ISREG(result.st_mode):
        raise AdapterError(f"source is not a regular file: {path}")
    return result


def _identity(path: Path, expected: dict[str, Any] | None = None) -> dict[str, Any]:
    result = _regular(path)
    observed = {
        "absolute_path": str(path.resolve()),
        "device": result.st_dev,
        "inode": result.st_ino,
        "size": result.st_size,
        "mtime_ns": result.st_mtime_ns,
        "ctime_ns": result.st_ctime_ns,
        "blocks": getattr(result, "st_blocks", 0),
        "sha256": _sha256(path),
    }
    if expected is None:
        return observed
    for field in ("device", "inode", "size", "mtime_ns", "ctime_ns", "blocks"):
        if field in expected and expected[field] != observed[field]:
            raise AdapterError(f"source identity drift for {path}: {field}")
    if "sha256" in expected and expected["sha256"] != observed["sha256"]:
        raise AdapterError(f"source identity drift for {path}: sha256")
    return observed


def build_source_contract(
    row: dict[str, Any],
    *,
    source_root: Path,
    cutoff_digest: str,
    parser_schema_digest: str,
) -> dict[str, Any]:
    """Bind local A/B volumes without claiming remote identity or production readiness."""

    product = row.get("product")
    release_date = row.get("release_date")
    if product not in {"A", "B"} or not isinstance(release_date, str) or not DATE_RE.fullmatch(release_date):
        raise AdapterError("membership row has invalid product or release date")
    if not SHA256_RE.fullmatch(cutoff_digest) or not SHA256_RE.fullmatch(parser_schema_digest):
        raise AdapterError("contract digests must be lowercase SHA-256")
    root = Path(source_root).resolve(strict=True)
    volumes = row.get("companion_volumes")
    if not isinstance(volumes, list) or not volumes:
        raise AdapterError("membership row has no companion volumes")
    bound_volumes: list[dict[str, Any]] = []
    for volume in volumes:
        basename = volume.get("basename")
        remote_path = volume.get("remote_path")
        if not isinstance(basename, str) or not VOLUME_RE.fullmatch(basename):
            raise AdapterError("companion basename is not canonical")
        if Path(remote_path).name != basename:
            raise AdapterError("companion remote basename does not match path")
        if not isinstance(volume.get("remote_size"), int) or volume["remote_size"] <= 0:
            raise AdapterError("companion remote size is invalid")
        if not isinstance(volume.get("remote_mdtm"), str) or not MDTM_RE.fullmatch(volume["remote_mdtm"]):
            raise AdapterError("companion remote MDTM is invalid")
        companion = _contained(Path(str(volume["companion_path"])), root)
        final = _contained(Path(str(volume["final_volume_path"])), root)
        companion_identity = _identity(companion, volume.get("companion_identity"))
        final_identity = _identity(final, volume.get("final_volume_identity"))
        if companion.name != basename or final.name != f"{release_date}.zip":
            raise AdapterError("published volume basename is not canonical")
        if companion_identity["size"] != volume["remote_size"]:
            raise AdapterError("remote and local companion sizes differ")
        bound_volumes.append(
            {
                "basename": basename,
                "remote_path": remote_path,
                "remote_size": volume["remote_size"],
                "remote_mdtm": volume["remote_mdtm"],
                "companion_path": str(companion),
                "companion_identity": companion_identity,
                "final_volume_path": str(final),
                "final_volume_identity": final_identity,
            }
        )
    return {
        "product": product,
        "release_date": release_date,
        "source_root": str(root),
        "cutoff_digest": cutoff_digest,
        "parser_schema_digest": parser_schema_digest,
        "companion_volumes": bound_volumes,
        "companion_remote_path": bound_volumes[0]["remote_path"],
        "final_volume_path": bound_volumes[0]["final_volume_path"],
        "final_remote_identity_status": "INHERITED_LOCAL_ONLY",
        "source_identity_bound": True,
    }
