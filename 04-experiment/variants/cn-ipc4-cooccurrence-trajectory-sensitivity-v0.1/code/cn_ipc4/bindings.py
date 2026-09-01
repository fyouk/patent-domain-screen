from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq


GLOBAL_OUTPUT_NAMES = {
    "canonical-grants.parquet",
    "global-audit-metrics.parquet",
    "identity-conflicts.parquet",
    "patent-clock.parquet",
    "patent-ipc.parquet",
    "patent-primary-ipc.parquet",
    "primary-ipc-conflicts.parquet",
}


def canonical_digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_descriptor(
    path: Path, *, published_path: Path | None = None
) -> dict[str, object]:
    path = Path(path).resolve(strict=True)
    return {
        "path": str(Path(published_path or path).resolve()),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def artifact_descriptor(
    path: Path, *, published_path: Path | None = None
) -> dict[str, object]:
    descriptor = file_descriptor(path, published_path=published_path)
    parquet = pq.ParquetFile(path)
    descriptor["rows"] = parquet.metadata.num_rows
    descriptor["schema"] = str(parquet.schema_arrow)
    return descriptor


def current_upstream_code_binding(project_root: Path) -> list[dict[str, object]]:
    project_root = Path(project_root).resolve(strict=True)
    upstream = project_root / (
        "04-experiment/variants/cn-community-single-pair-v0.1/code"
    )
    paths = [
        upstream / "main.py",
        *sorted((upstream / "cn_single_pair").glob("*.py")),
        project_root / "pyproject.toml",
        project_root / "uv.lock",
    ]
    rows: list[dict[str, object]] = []
    for path in paths:
        resolved = path.resolve(strict=True)
        rows.append(
            {
                "path": resolved.relative_to(project_root).as_posix(),
                "bytes": resolved.stat().st_size,
                "sha256": sha256_file(resolved),
            }
        )
    return rows


def _logical_recorded_path(path_text: object) -> str:
    if not isinstance(path_text, str) or not path_text:
        raise ValueError("upstream code binding path is invalid")
    path = Path(path_text)
    parts = path.parts
    try:
        marker = parts.index("04-experiment")
    except ValueError:
        if path.name in {"pyproject.toml", "uv.lock"}:
            return path.name
        raise ValueError("upstream code binding path is not recognisable") from None
    return Path(*parts[marker:]).as_posix()


def _logical_code_map(
    descriptors: object,
) -> dict[str, dict[str, object]]:
    if not isinstance(descriptors, list) or not descriptors:
        raise ValueError("upstream code binding is missing")
    rows: dict[str, dict[str, object]] = {}
    for descriptor in descriptors:
        if not isinstance(descriptor, dict):
            raise ValueError("upstream code binding descriptor is invalid")
        logical_path = _logical_recorded_path(descriptor.get("path"))
        if logical_path in rows:
            raise ValueError("upstream code binding path is duplicated")
        rows[logical_path] = {
            "path": logical_path,
            "bytes": descriptor.get("bytes"),
            "sha256": descriptor.get("sha256"),
        }
    return rows


def validate_global_contract(
    *,
    runtime: Path,
    global_root: Path,
    global_name: str,
    project_root: Path,
) -> dict[str, object]:
    """Validate a code-bound global runtime while allowing checkout relocation."""

    runtime = Path(runtime).resolve(strict=True)
    global_root = Path(global_root).resolve(strict=True)
    summary_path = global_root / "global-build-summary.json"
    receipt_path = runtime / f"{global_name}.receipt.json"
    if not summary_path.is_file() or not receipt_path.is_file():
        raise ValueError("code-bound global summary or receipt is missing")
    payload = json.loads(summary_path.read_text(encoding="utf-8"))
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != (
        "cn-community-single-pair-v0.1/global-summary-4"
    ):
        raise ValueError("global summary schema drift")
    if payload.get("global_name") != global_name:
        raise ValueError("global summary name drift")
    input_binding = payload.get("input_binding")
    if not isinstance(input_binding, dict):
        raise ValueError("global input binding is missing")
    if payload.get("input_digest") != canonical_digest(input_binding):
        raise ValueError("global input digest drift")
    recorded_code = _logical_code_map(input_binding.get("code"))
    current_code = _logical_code_map(
        current_upstream_code_binding(Path(project_root))
    )
    if recorded_code != current_code:
        raise ValueError("upstream code binding drift")

    if (
        receipt.get("schema_version")
        != "cn-community-single-pair-v0.1/global-receipt-1"
        or receipt.get("global_name") != global_name
        or receipt.get("input_digest") != payload.get("input_digest")
        or receipt.get("global_summary") != file_descriptor(summary_path)
    ):
        raise ValueError("global receipt drift")

    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list) or len(artifacts) != len(
        GLOBAL_OUTPUT_NAMES
    ):
        raise ValueError("global artifact set drift")
    by_name: dict[str, dict[str, object]] = {}
    for descriptor in artifacts:
        if not isinstance(descriptor, dict) or "path" not in descriptor:
            raise ValueError("global artifact descriptor drift")
        name = Path(str(descriptor["path"])).name
        if name in by_name:
            raise ValueError("global artifact descriptor duplicate")
        by_name[name] = descriptor
    if set(by_name) != GLOBAL_OUTPUT_NAMES:
        raise ValueError("global artifact set drift")
    for name in sorted(GLOBAL_OUTPUT_NAMES):
        expected = (global_root / name).resolve(strict=True)
        descriptor = by_name[name]
        if Path(str(descriptor["path"])).resolve() != expected:
            raise ValueError("global artifact path drift")
        if descriptor != artifact_descriptor(expected):
            raise ValueError("global artifact metadata drift")
    if receipt.get("artifacts_digest") != canonical_digest(artifacts):
        raise ValueError("global artifact receipt drift")

    audit_rows = pq.read_table(
        global_root / "global-audit-metrics.parquet"
    ).to_pylist()
    if len(audit_rows) != 1:
        raise ValueError("global audit metrics drift")
    for key, value in audit_rows[0].items():
        if payload.get(key) != value:
            raise ValueError("global summary count drift")
    return payload
