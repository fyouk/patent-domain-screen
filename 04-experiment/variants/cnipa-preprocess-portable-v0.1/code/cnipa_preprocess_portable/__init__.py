"""Portable source and archive contracts for the CNIPA preprocess pipeline."""

from .archive import ArchiveError, ArchiveManifest, inspect_archive
from .multipart import CompanionLayout, MultipartError, resolve_companion_layout
from .source import SourceGateError, SourceIdentity, freeze_identity

__all__ = [
    "ArchiveError",
    "ArchiveManifest",
    "CompanionLayout",
    "MultipartError",
    "SourceGateError",
    "SourceIdentity",
    "freeze_identity",
    "inspect_archive",
    "resolve_companion_layout",
]
