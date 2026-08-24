#!/usr/bin/env python3
"""Validate generated patent-domain outputs and emit stable issue codes."""

import argparse
import json
from pathlib import Path

from patent_domain.validation import validate_output_directory


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--stage",
        choices=("pre-citation", "final"),
        default="final",
        help="validation stage; final is fail-closed and is the default",
    )
    args = parser.parse_args()

    issues = validate_output_directory(
        args.output_dir,
        stage=args.stage,
        project_root=PROJECT_ROOT,
    )
    payload = {
        "status": "PASS" if not issues else "FAIL",
        "stage": args.stage,
        "issues": issues,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(0 if not issues else 1)


if __name__ == "__main__":
    main()
