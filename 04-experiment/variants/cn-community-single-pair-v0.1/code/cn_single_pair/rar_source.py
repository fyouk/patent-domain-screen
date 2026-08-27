from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from .source import stream_csv_observations


YEAR_MEMBER_PATTERN = re.compile(r"^.+?([0-9]{4})年\.csv$")
SOURCE_DRIFT_MARKER = "normalization-source-drift.json"


@dataclass(frozen=True)
class YearNormalizationResult:
    schema_version: str
    year: int
    member_name: str
    archive_sha256: str
    archive_bytes: int
    source_row_count: int
    embedded_header_count: int
    output_row_count: int
    output_bytes: int
    output_sha256: str
    output_path: str
    status: str


def parse_year_members(
    names: list[str], *, start_year: int = 1985, end_year: int = 2025
) -> dict[int, str]:
    members: dict[int, str] = {}
    for name in names:
        match = YEAR_MEMBER_PATTERN.fullmatch(name)
        if match is None:
            continue
        year = int(match.group(1))
        if not start_year <= year <= end_year:
            continue
        if year in members:
            raise ValueError(f"duplicate CSV member for year {year}")
        members[year] = name
    expected = set(range(start_year, end_year + 1))
    if set(members) != expected:
        missing = sorted(expected - set(members))
        extra = sorted(set(members) - expected)
        raise ValueError(f"year member inventory mismatch: missing={missing} extra={extra}")
    return dict(sorted(members.items()))


def list_archive_members(archive: Path, archive_tool: Path) -> dict[int, str]:
    archive = Path(archive).resolve(strict=True)
    archive_tool = Path(archive_tool).resolve(strict=True)
    result = subprocess.run(
        [str(archive_tool), "-tf", str(archive)],
        check=True,
        capture_output=True,
        text=True,
    )
    return parse_year_members(result.stdout.splitlines())


def archive_tool_version(archive_tool: Path) -> str:
    archive_tool = Path(archive_tool).resolve(strict=True)
    return subprocess.run(
        [str(archive_tool), "--version"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()[0]


def sha256_file(path: Path, *, block_size: int = 8 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(block_size), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_source_file_identity(
    archive: Path, manifest: dict[str, object]
) -> None:
    archive = Path(archive).resolve(strict=True)
    stat = archive.stat()
    if manifest.get("archive_path") != str(archive):
        raise ValueError("source archive path drift")
    if manifest.get("archive_bytes") != stat.st_size:
        raise ValueError("source archive size drift")
    if manifest.get("archive_mtime_ns") != stat.st_mtime_ns:
        raise ValueError("source archive mtime drift")
    if manifest.get("archive_sha256") != sha256_file(archive):
        raise ValueError("source archive SHA-256 drift")


def validate_archive_snapshot(
    archive: Path,
    archive_tool: Path,
    manifest: dict[str, object],
) -> dict[int, str]:
    """Revalidate source bytes, member inventory, and reader identity."""

    archive = Path(archive).resolve(strict=True)
    archive_tool = Path(archive_tool).resolve(strict=True)
    validate_source_file_identity(archive, manifest)
    members = list_archive_members(archive, archive_tool)
    expected_members = {
        int(year): member
        for year, member in dict(manifest.get("year_members", {})).items()
    }
    if expected_members != members:
        raise ValueError("source archive member inventory drift")
    if manifest.get("archive_tool") != str(archive_tool):
        raise ValueError("archive tool path drift")
    if manifest.get("archive_tool_version") != archive_tool_version(archive_tool):
        raise ValueError("archive tool version drift")
    return members


def require_unpoisoned_runtime(runtime_root: Path) -> None:
    drift_marker = Path(runtime_root).resolve() / SOURCE_DRIFT_MARKER
    if drift_marker.exists():
        raise RuntimeError(
            "normalization runtime is poisoned by a prior source drift; "
            "preserve it for audit and use a new runtime root"
        )


def _json_no_replace(path: Path, payload: object) -> None:
    if path.exists():
        raise FileExistsError(path)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path, follow_symlinks=False)
    finally:
        temporary.unlink(missing_ok=True)


def _normalize_one_year(
    *,
    archive: Path,
    archive_tool: Path,
    runtime_root: Path,
    year: int,
    member_name: str,
    archive_sha256: str,
    archive_bytes: int,
    resume: bool,
) -> YearNormalizationResult:
    output_dir = runtime_root / "normalized" / f"year={year}"
    receipt_dir = runtime_root / "receipts"
    staging_dir = runtime_root / "staging" / f"year={year}"
    output_dir.mkdir(parents=True, exist_ok=True)
    receipt_dir.mkdir(parents=True, exist_ok=True)
    staging_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / "observations.parquet"
    receipt = receipt_dir / f"year-{year}.json"
    if output.exists() or receipt.exists():
        if not resume or not (output.is_file() and receipt.is_file()):
            raise FileExistsError(f"incomplete or non-resumable year output: {year}")
        payload = json.loads(receipt.read_text(encoding="utf-8"))
        if payload.get("schema_version") != "cn-community-single-pair-v0.1/year-1":
            raise ValueError(f"year {year} receipt schema is not current")
        if payload.get("archive_sha256") != archive_sha256:
            raise ValueError(f"year {year} receipt source SHA drift")
        if payload.get("archive_bytes") != archive_bytes:
            raise ValueError(f"year {year} receipt source size drift")
        if payload.get("member_name") != member_name:
            raise ValueError(f"year {year} receipt member drift")
        if payload.get("output_sha256") != sha256_file(output):
            raise ValueError(f"year {year} output hash no longer matches receipt")
        return YearNormalizationResult(**payload)

    staged = staging_dir / f"observations-{uuid4().hex}.parquet"
    process = subprocess.Popen(
        [str(archive_tool), "-xOf", str(archive), member_name],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None
    assert process.stderr is not None
    try:
        stream_result = stream_csv_observations(
            process.stdout,
            output_path=staged,
            source_partition=str(year),
        )
        process.stdout.close()
        return_code = process.wait()
        stderr = process.stderr.read().decode("utf-8", errors="replace")
        if return_code != 0:
            raise RuntimeError(
                f"archive reader failed for {year}: rc={return_code} {stderr[-500:]}"
            )
        if not staged.is_file():
            raise RuntimeError(f"year {year} staging Parquet was not created")
        output_sha = sha256_file(staged)
        os.link(staged, output, follow_symlinks=False)
        result = YearNormalizationResult(
            schema_version="cn-community-single-pair-v0.1/year-1",
            year=year,
            member_name=member_name,
            archive_sha256=archive_sha256,
            archive_bytes=archive_bytes,
            source_row_count=stream_result.source_row_count,
            embedded_header_count=stream_result.embedded_header_count,
            output_row_count=stream_result.output_row_count,
            output_bytes=output.stat().st_size,
            output_sha256=output_sha,
            output_path=str(output),
            status="PASS",
        )
        _json_no_replace(receipt, asdict(result))
        return result
    except BaseException:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        output.unlink(missing_ok=True)
        raise
    finally:
        staged.unlink(missing_ok=True)


def normalize_archive_years(
    *,
    archive: Path,
    archive_tool: Path,
    runtime_root: Path,
    workers: int = 2,
    resume: bool = True,
) -> tuple[YearNormalizationResult, ...]:
    archive = Path(archive).resolve(strict=True)
    archive_tool = Path(archive_tool).resolve(strict=True)
    runtime_root = Path(runtime_root).resolve()
    require_unpoisoned_runtime(runtime_root)
    drift_marker = runtime_root / SOURCE_DRIFT_MARKER
    manifest_path = runtime_root / "source-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError("source-manifest.json is required before normalization")
    source_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    members = validate_archive_snapshot(archive, archive_tool, source_manifest)
    archive_sha256 = str(source_manifest["archive_sha256"])
    archive_bytes = int(source_manifest["archive_bytes"])
    results: list[YearNormalizationResult] = []
    worker_error: BaseException | None = None
    try:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            pending = {
                executor.submit(
                    _normalize_one_year,
                    archive=archive,
                    archive_tool=archive_tool,
                    runtime_root=runtime_root,
                    year=year,
                    member_name=member,
                    archive_sha256=archive_sha256,
                    archive_bytes=archive_bytes,
                    resume=resume,
                ): year
                for year, member in members.items()
            }
            for future in as_completed(pending):
                results.append(future.result())
    except BaseException as error:
        worker_error = error
    try:
        validate_archive_snapshot(archive, archive_tool, source_manifest)
    except Exception as error:
        receipt_years = sorted(
            int(path.stem.removeprefix("year-"))
            for path in (runtime_root / "receipts").glob("year-*.json")
            if path.stem.removeprefix("year-").isdigit()
        )
        poison = {
            "schema_version": "cn-community-single-pair-v0.1/source-drift-1",
            "status": "BLOCKED_SOURCE_DRIFT",
            "archive_path": str(archive),
            "expected_archive_sha256": source_manifest.get("archive_sha256"),
            "expected_archive_bytes": source_manifest.get("archive_bytes"),
            "completed_years": receipt_years,
            "detected_after_year_workers": True,
            "error_type": type(error).__name__,
            "error": str(error),
            "worker_error_type": (
                type(worker_error).__name__ if worker_error is not None else None
            ),
            "worker_error": str(worker_error) if worker_error is not None else None,
            "recovery": (
                "Do not resume this runtime. Preserve it for audit and start "
                "normalization in a new runtime root."
            ),
        }
        try:
            _json_no_replace(drift_marker, poison)
        except FileExistsError:
            pass
        if worker_error is not None:
            raise error from worker_error
        raise
    if worker_error is not None:
        raise worker_error
    return tuple(sorted(results, key=lambda row: row.year))
