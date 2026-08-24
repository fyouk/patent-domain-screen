from __future__ import annotations

import argparse
import json
from pathlib import Path

from cnipa_preprocess_portable.archive import ArchiveError, inspect_archive
from cnipa_preprocess_portable.multipart import (
    MultipartError,
    resolve_companion_layout,
)
from cnipa_preprocess_portable.source import SourceGateError


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only CNIPA archive and multipart contract checks."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    archive = subparsers.add_parser("inspect-archive")
    archive.add_argument("--source", type=Path, required=True)
    companions = subparsers.add_parser("inspect-companions")
    companions.add_argument("--final-volume", type=Path, required=True)
    return parser


def main() -> int:
    args = _parser().parse_args()
    try:
        if args.command == "inspect-archive":
            payload = inspect_archive(args.source).to_dict()
        else:
            layout = resolve_companion_layout(args.final_volume)
            payload = {
                "final_volume": str(layout.final_volume),
                "companions": [str(path) for path in layout.companions],
                "status": layout.status,
            }
    except (ArchiveError, MultipartError, SourceGateError) as error:
        print(
            json.dumps(
                {"status": "FAIL", "error": type(error).__name__, "message": str(error)},
                ensure_ascii=False,
            )
        )
        return 2
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
