from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class PipelineConfig:
    """All filesystem and screening choices for one portable CNIPA run."""

    input_root: Path
    output_root: Path
    citation_roots: tuple[Path, ...] = ()
    start_date: date = date(2023, 11, 28)
    end_date: date = date(2025, 12, 30)
    min_members: int = 30
    min_follow_on: int = 20
    min_prior_patents: int = 50
    min_origin_date: date = date(2024, 7, 1)
    max_median_observed_fc: float = 1.0
    min_zero_fc_share: float = 0.50
    require_different_subclass: bool = True

    def validated(self) -> "PipelineConfig":
        input_root = Path(self.input_root).expanduser().resolve()
        output_root = Path(self.output_root).expanduser().resolve()
        citation_roots = tuple(
            Path(root).expanduser().resolve()
            for root in (self.citation_roots or (input_root,))
        )
        if not input_root.is_dir():
            raise FileNotFoundError(f"input root does not exist: {input_root}")
        if output_root == input_root or output_root.is_relative_to(input_root):
            raise ValueError("output root must be outside the input root")
        missing_citation_roots = [root for root in citation_roots if not root.is_dir()]
        if missing_citation_roots:
            raise FileNotFoundError(
                "citation roots do not exist: "
                + ", ".join(str(root) for root in missing_citation_roots)
            )
        if self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date")
        if self.min_members < 1 or self.min_follow_on < 0:
            raise ValueError("member and follow-on thresholds are invalid")
        if self.min_prior_patents < 0:
            raise ValueError("min_prior_patents must not be negative")
        if not 0 <= self.min_zero_fc_share <= 1:
            raise ValueError("min_zero_fc_share must be between 0 and 1")
        if self.max_median_observed_fc < 0:
            raise ValueError("max_median_observed_fc must not be negative")
        return PipelineConfig(
            input_root=input_root,
            output_root=output_root,
            citation_roots=citation_roots,
            start_date=self.start_date,
            end_date=self.end_date,
            min_members=self.min_members,
            min_follow_on=self.min_follow_on,
            min_prior_patents=self.min_prior_patents,
            min_origin_date=self.min_origin_date,
            max_median_observed_fc=self.max_median_observed_fc,
            min_zero_fc_share=self.min_zero_fc_share,
            require_different_subclass=self.require_different_subclass,
        )
