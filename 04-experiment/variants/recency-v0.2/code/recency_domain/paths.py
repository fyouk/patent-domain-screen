"""Write-path guard that makes pilot-v0.1 unreachable to v0.2 commands."""

from __future__ import annotations

from pathlib import Path


def assert_allowed_write_path(project_root: Path, target: Path) -> Path:
    root = Path(project_root).resolve()
    resolved = Path(target).resolve()
    allowed_directories = (
        root / "04-experiment/variants/recency-v0.2",
        root / "04-experiment/output/recency-v0.2",
        root / "06-runtime/recency-v0.2",
    )
    allowed_files = (
        root / "config/screening-recency-v0.2.toml",
        root / "config/screening-recency-v0.2.lock.json",
        root / "04-experiment/sql/export-selected-target-recency-v0.2.sql",
        root / "05-writing/目标专利域识别报告-recency-v0.2.md",
    )
    if resolved in allowed_files or any(
        resolved.is_relative_to(directory) for directory in allowed_directories
    ):
        return resolved
    raise ValueError(f"v0.2 write path is outside isolated roots: {resolved}")
