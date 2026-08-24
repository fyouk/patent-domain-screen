"""Fail-closed validation for immutable PatentsView source ZIP files."""

import csv
import hashlib
import io
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path


class SourceContractError(RuntimeError):
    """Raised when a source file does not match its registered contract."""


@dataclass(frozen=True)
class SourceFileContract:
    name: str
    bytes: int
    md5: str
    zip_member: str
    required_columns: tuple[str, ...]


@dataclass(frozen=True)
class SourceValidation:
    path: Path
    bytes: int
    md5: str
    zip_member: str
    header: tuple[str, ...]


def load_source_contracts(manifest_path: Path) -> tuple[SourceFileContract, ...]:
    """Load source-file contracts from the versioned JSON manifest."""

    with Path(manifest_path).open(encoding="utf-8") as source:
        manifest = json.load(source)
    contracts = []
    for item in manifest["files"]:
        contracts.append(
            SourceFileContract(
                name=item["name"],
                bytes=int(item["bytes"]),
                md5=item["md5"],
                zip_member=item["zip_member"],
                required_columns=tuple(item["required_columns"]),
            )
        )
    return tuple(contracts)


def _stream_md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_source_file(
    path: Path, contract: SourceFileContract
) -> SourceValidation:
    """Validate identity and schema while leaving the TSV inside its ZIP."""

    path = Path(path)
    if not path.is_file():
        raise SourceContractError(f"source file missing: {path}")
    if path.name != contract.name:
        raise SourceContractError(
            f"filename mismatch: expected {contract.name!r}, got {path.name!r}"
        )

    actual_bytes = path.stat().st_size
    if actual_bytes != contract.bytes:
        raise SourceContractError(
            f"byte-size mismatch for {path.name}: "
            f"expected {contract.bytes}, got {actual_bytes}"
        )

    actual_md5 = _stream_md5(path)
    if actual_md5.lower() != contract.md5.lower():
        raise SourceContractError(
            f"MD5 mismatch for {path.name}: "
            f"expected {contract.md5}, got {actual_md5}"
        )

    try:
        with zipfile.ZipFile(path) as archive:
            if contract.zip_member not in archive.namelist():
                raise SourceContractError(
                    f"ZIP member {contract.zip_member!r} missing from {path.name}"
                )
            with archive.open(contract.zip_member) as raw:
                with io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as text:
                    row = next(csv.reader(text, delimiter="\t"), None)
    except zipfile.BadZipFile as exc:
        raise SourceContractError(f"invalid ZIP file: {path}") from exc

    header = tuple(row or ())
    missing = sorted(set(contract.required_columns) - set(header))
    if missing:
        raise SourceContractError(
            f"{path.name} missing required columns: {', '.join(missing)}"
        )

    return SourceValidation(
        path=path,
        bytes=actual_bytes,
        md5=actual_md5,
        zip_member=contract.zip_member,
        header=header,
    )


def validate_registered_sources(
    raw_dir: Path, filenames: tuple[str, ...]
) -> tuple[SourceValidation, ...]:
    """Validate named files against the manifest stored beside the raw data."""

    raw_dir = Path(raw_dir)
    contracts = {
        contract.name: contract
        for contract in load_source_contracts(raw_dir / "source-manifest.json")
    }
    unknown = sorted(set(filenames) - set(contracts))
    if unknown:
        raise SourceContractError(
            f"source file has no registered contract: {', '.join(unknown)}"
        )
    return tuple(
        validate_source_file(raw_dir / filename, contracts[filename])
        for filename in filenames
    )
