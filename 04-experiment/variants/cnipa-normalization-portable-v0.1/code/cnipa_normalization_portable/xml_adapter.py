from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

import pyarrow as pa
import pyarrow.parquet as pq


class XmlAdapterError(RuntimeError):
    """Raised when a synthetic/public XML normalization contract is invalid."""


@dataclass(frozen=True)
class _SourceIdentity:
    absolute_path: str
    size: int
    sha256: str
    device: int
    inode: int
    mtime_ns: int
    ctime_ns: int
    blocks: int


OUTPUT_FILES = (
    "documents.parquet",
    "ipc_observations.parquet",
    "record_status.parquet",
    "citation_observations.parquet",
    "normalization-receipt.json",
)

DOCUMENT_SCHEMA = pa.schema(
    [
        ("source_record_id", pa.string()),
        ("product", pa.string()),
        ("package_date", pa.string()),
        ("publication_id", pa.string()),
        ("application_id", pa.string()),
        ("publication_date", pa.string()),
        ("filing_date", pa.string()),
        ("legal_type", pa.string()),
        ("title", pa.string()),
        ("xml_name", pa.string()),
    ]
)
IPC_SCHEMA = pa.schema(
    [
        ("source_record_id", pa.string()),
        ("product", pa.string()),
        ("package_date", pa.string()),
        ("ipc_main_group", pa.string()),
        ("ipc_version_date", pa.string()),
        ("ipc_role_status", pa.string()),
        ("xml_name", pa.string()),
    ]
)
STATUS_SCHEMA = pa.schema(
    [
        ("source_record_id", pa.string()),
        ("product", pa.string()),
        ("package_date", pa.string()),
        ("xml_name", pa.string()),
        ("record_status", pa.string()),
        ("parser_status", pa.string()),
        ("error", pa.string()),
    ]
)
CITATION_SCHEMA = pa.schema(
    [
        ("source_record_id", pa.string()),
        ("product", pa.string()),
        ("package_date", pa.string()),
        ("cited_country", pa.string()),
        ("cited_document_number", pa.string()),
        ("cited_kind", pa.string()),
        ("citation_ordinal", pa.int64()),
        ("xml_name", pa.string()),
    ]
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(8 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _freeze_source(path: Path) -> _SourceIdentity:
    source = Path(path).resolve(strict=True)
    if source.is_symlink() or not source.is_file():
        raise XmlAdapterError("source must be a regular non-symlink file")
    value = source.stat()
    if not stat.S_ISREG(value.st_mode):
        raise XmlAdapterError("source must be a regular file")
    identity = _SourceIdentity(
        absolute_path=str(source),
        size=value.st_size,
        sha256=_sha256(source),
        device=value.st_dev,
        inode=value.st_ino,
        mtime_ns=value.st_mtime_ns,
        ctime_ns=value.st_ctime_ns,
        blocks=getattr(value, "st_blocks", 0),
    )
    _verify_source(source, identity)
    return identity


def _verify_source(source: Path, identity: _SourceIdentity) -> None:
    if source.is_symlink() or not source.is_file():
        raise XmlAdapterError("source changed type while being processed")
    value = source.stat()
    observed = (
        value.st_dev,
        value.st_ino,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
        getattr(value, "st_blocks", 0),
    )
    expected = (
        identity.device,
        identity.inode,
        identity.size,
        identity.mtime_ns,
        identity.ctime_ns,
        identity.blocks,
    )
    if observed != expected or _sha256(source) != identity.sha256:
        raise XmlAdapterError("source identity changed while being processed")


def _safe_member(name: str) -> str:
    if not name or "\x00" in name or name.startswith("/"):
        raise XmlAdapterError(f"unsafe archive member: {name!r}")
    path = PurePosixPath(name)
    if ".." in path.parts or "." in path.parts or str(path) != name:
        raise XmlAdapterError(f"unsafe archive member: {name!r}")
    return name


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _iter_xml(source: Path) -> Iterator[tuple[str, bytes]]:
    try:
        with zipfile.ZipFile(source) as outer:
            if outer.testzip() is not None:
                raise XmlAdapterError("outer CRC check failed")
            outer_infos = sorted(
                (info for info in outer.infolist() if not info.is_dir()),
                key=lambda info: info.filename,
            )
            for outer_info in outer_infos:
                outer_name = _safe_member(outer_info.filename)
                if not outer_name.lower().endswith(".zip"):
                    continue
                raw_shard = outer.read(outer_info)
                try:
                    with zipfile.ZipFile(io_bytes := io.BytesIO(raw_shard)) as shard:
                        if shard.testzip() is not None:
                            raise XmlAdapterError(f"nested CRC check failed: {outer_name}")
                        for xml_info in sorted(
                            (item for item in shard.infolist() if not item.is_dir()),
                            key=lambda item: item.filename,
                        ):
                            xml_name = _safe_member(xml_info.filename)
                            if xml_name.lower().endswith(".xml"):
                                yield f"{outer_name}:{xml_name}", shard.read(xml_info)
                finally:
                    io_bytes.close()
    except zipfile.BadZipFile as error:
        raise XmlAdapterError("source or nested member is not a valid ZIP") from error


def _required_attributes(root: ET.Element, xml_name: str) -> dict[str, str]:
    required = (
        "source_record_id",
        "publication_id",
        "application_id",
        "publication_date",
        "filing_date",
        "legal_type",
        "title",
    )
    missing = [name for name in required if not root.attrib.get(name)]
    if missing:
        raise ValueError(f"{xml_name}: missing attributes {','.join(missing)}")
    return {name: root.attrib[name] for name in required}


def _normalize_record(
    raw: bytes,
    *,
    xml_name: str,
    product: str,
    package_date: str,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    try:
        root = ET.fromstring(raw)
        if _local_tag(root.tag) != "document":
            raise ValueError(f"{xml_name}: root is not document")
        fields = _required_attributes(root, xml_name)
    except (ET.ParseError, ValueError) as error:
        record_id = ""
        try:
            record_id = ET.fromstring(raw).attrib.get("source_record_id", "")
        except ET.ParseError:
            pass
        status = {
            "source_record_id": record_id or xml_name,
            "product": product,
            "package_date": package_date,
            "xml_name": xml_name,
            "record_status": "PARSE_HOLD",
            "parser_status": "ERROR",
            "error": str(error),
        }
        return None, [], [], status

    document = {
        **fields,
        "source_record_id": fields["source_record_id"],
        "product": product,
        "package_date": package_date,
        "xml_name": xml_name,
    }
    ipc_rows: list[dict[str, Any]] = []
    citation_rows: list[dict[str, Any]] = []
    citation_ordinal = 0
    for child in root:
        tag = _local_tag(child.tag)
        if tag == "ipc" and child.attrib.get("main_group"):
            ipc_rows.append(
                {
                    "source_record_id": fields["source_record_id"],
                    "product": product,
                    "package_date": package_date,
                    "ipc_main_group": child.attrib["main_group"],
                    "ipc_version_date": child.attrib.get("version_date", ""),
                    "ipc_role_status": child.attrib.get("role", "UNKNOWN"),
                    "xml_name": xml_name,
                }
            )
        elif tag == "citation":
            citation_ordinal += 1
            citation_rows.append(
                {
                    "source_record_id": fields["source_record_id"],
                    "product": product,
                    "package_date": package_date,
                    "cited_country": child.attrib.get("country", ""),
                    "cited_document_number": child.attrib.get("document_number", ""),
                    "cited_kind": child.attrib.get("kind", ""),
                    "citation_ordinal": citation_ordinal,
                    "xml_name": xml_name,
                }
            )
    status = {
        "source_record_id": fields["source_record_id"],
        "product": product,
        "package_date": package_date,
        "xml_name": xml_name,
        "record_status": "PARSE_PASS",
        "parser_status": "PASS",
        "error": "",
    }
    return document, ipc_rows, citation_rows, status


def _write_table_no_replace(table: pa.Table, target: Path, temporary_root: Path) -> None:
    temporary = temporary_root / target.name
    pq.write_table(table, temporary)
    os.link(temporary, target, follow_symlinks=False)


def normalize_nested_archive(
    source: Path | str,
    output_dir: Path | str,
    *,
    product: str,
    package_date: str,
    expected_xml_count: int | None = None,
) -> dict[str, Any]:
    """Normalize synthetic/public nested XML into four no-replace Parquet tables."""

    if product not in {"A", "B"} or re.fullmatch(r"20\d{6}", package_date) is None:
        raise XmlAdapterError("product or package_date is invalid")
    source_path = Path(source).resolve(strict=True)
    output_path = Path(output_dir).resolve()
    if output_path.exists():
        raise FileExistsError(output_path)
    identity = _freeze_source(source_path)
    documents: list[dict[str, Any]] = []
    ipc_rows: list[dict[str, Any]] = []
    citation_rows: list[dict[str, Any]] = []
    status_rows: list[dict[str, Any]] = []
    xml_count = 0
    for xml_name, raw in _iter_xml(source_path):
        xml_count += 1
        document, ipc, citations, status = _normalize_record(
            raw,
            xml_name=xml_name,
            product=product,
            package_date=package_date,
        )
        if document is not None:
            documents.append(document)
            ipc_rows.extend(ipc)
            citation_rows.extend(citations)
        status_rows.append(status)
    if expected_xml_count is not None and xml_count != expected_xml_count:
        raise XmlAdapterError(
            f"XML count {xml_count} does not match expected {expected_xml_count}"
        )
    _verify_source(source_path, identity)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_root = Path(tempfile.mkdtemp(prefix=f".{output_path.name}.", dir=output_path.parent))
    published: list[Path] = []
    created_output = False
    try:
        output_path.mkdir()
        created_output = True
        table_targets = (
            (pa.Table.from_pylist(documents, schema=DOCUMENT_SCHEMA), "documents.parquet"),
            (pa.Table.from_pylist(ipc_rows, schema=IPC_SCHEMA), "ipc_observations.parquet"),
            (pa.Table.from_pylist(status_rows, schema=STATUS_SCHEMA), "record_status.parquet"),
            (pa.Table.from_pylist(citation_rows, schema=CITATION_SCHEMA), "citation_observations.parquet"),
        )
        for table, filename in table_targets:
            target = output_path / filename
            _write_table_no_replace(table, target, temporary_root)
            published.append(target)
        receipt = {
            "schema_version": "cnipa-normalization-portable-v0.1/xml-receipt-1",
            "product": product,
            "package_date": package_date,
            "source_identity": asdict(identity),
            "source_identity_bound": True,
            "planned_xml_count": xml_count,
            "parse_pass_count": sum(row["record_status"] == "PARSE_PASS" for row in status_rows),
            "record_hold_count": sum(row["record_status"] == "PARSE_HOLD" for row in status_rows),
            "explicit_exclusion_count": 0,
            "status": "PASS" if all(row["record_status"] == "PARSE_PASS" for row in status_rows) else "PASS_WITH_HOLDS",
            "release_accepted": False,
            "candidate_domain_claimed": False,
            "flags": {
                "xml_normalization_performed": True,
                "a_b_mapping_performed": False,
                "citation_resolution_complete": False,
                "screening_authorized": False,
                "candidate_domain_claimed": False,
            },
        }
        receipt_path = temporary_root / "normalization-receipt.json"
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        receipt_target = output_path / "normalization-receipt.json"
        os.link(receipt_path, receipt_target, follow_symlinks=False)
        published.append(receipt_target)
        return receipt
    except Exception:
        for target in reversed(published):
            target.unlink(missing_ok=True)
        if created_output:
            try:
                output_path.rmdir()
            except OSError:
                pass
        raise
    finally:
        for temporary in temporary_root.iterdir():
            temporary.unlink(missing_ok=True)
        temporary_root.rmdir()
