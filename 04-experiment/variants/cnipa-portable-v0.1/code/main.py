from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from cnipa_portable.config import PipelineConfig
from cnipa_portable.pipeline import (
    build_citations,
    build_gates,
    build_pairs,
    build_universe,
    run_all,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the portable, data-free CNIPA visible-sequence pipeline."
    )
    parser.add_argument(
        "stage", choices=("universe", "pairs", "citations", "gates", "all")
    )
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--citation-root", type=Path, action="append", default=[])
    parser.add_argument("--start-date", type=date.fromisoformat, default=date(2023, 11, 28))
    parser.add_argument("--end-date", type=date.fromisoformat, default=date(2025, 12, 30))
    parser.add_argument("--min-members", type=int, default=30)
    parser.add_argument("--min-follow-on", type=int, default=20)
    parser.add_argument("--min-prior-patents", type=int, default=50)
    parser.add_argument("--min-origin-date", type=date.fromisoformat, default=date(2024, 7, 1))
    parser.add_argument("--max-median-observed-fc", type=float, default=1.0)
    parser.add_argument("--min-zero-fc-share", type=float, default=0.50)
    parser.add_argument("--allow-same-subclass", action="store_true")
    return parser


def main() -> int:
    args = _parser().parse_args()
    config = PipelineConfig(
        input_root=args.input_root,
        output_root=args.output_root,
        citation_roots=tuple(args.citation_root),
        start_date=args.start_date,
        end_date=args.end_date,
        min_members=args.min_members,
        min_follow_on=args.min_follow_on,
        min_prior_patents=args.min_prior_patents,
        min_origin_date=args.min_origin_date,
        max_median_observed_fc=args.max_median_observed_fc,
        min_zero_fc_share=args.min_zero_fc_share,
        require_different_subclass=not args.allow_same_subclass,
    )
    builders = {
        "universe": build_universe,
        "pairs": build_pairs,
        "citations": build_citations,
        "gates": build_gates,
        "all": run_all,
    }
    print(json.dumps(builders[args.stage](config), ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
