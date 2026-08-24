#!/usr/bin/env python3
"""Publish or validate the selected target-domain evidence package."""

import argparse
import json
from pathlib import Path

from patent_domain.selection import (
    validate_selection_artifacts,
    write_selection_manifest,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "04-experiment/output/pilot-v0.1"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--write-manifest",
        action="store_true",
        help="atomically publish a fresh selection manifest before validation",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace an existing manifest; only valid with --write-manifest",
    )
    args = parser.parse_args()
    if args.overwrite and not args.write_manifest:
        parser.error("--overwrite requires --write-manifest")

    manifest_path = None
    if args.write_manifest:
        manifest_path = write_selection_manifest(
            project_root=args.project_root,
            output_dir=args.output_dir,
            overwrite=args.overwrite,
        )
    issues = validate_selection_artifacts(
        project_root=args.project_root,
        output_dir=args.output_dir,
    )
    payload = {
        "status": "PASS" if not issues else "FAIL",
        "selection_manifest": str(manifest_path) if manifest_path else None,
        "issues": issues,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(0 if not issues else 1)


if __name__ == "__main__":
    main()
