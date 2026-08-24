"""Calendar-year and fixed-window date semantics for recency-v0.2."""

from __future__ import annotations

from datetime import date


def add_years(value: date, years: int) -> date:
    """Add non-negative calendar years, clamping leap day to February 28."""

    if years < 0:
        raise ValueError("years must be non-negative")
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(month=2, day=28, year=value.year + years)


def window_is_complete(focal_grant: date, snapshot: date, years: int) -> bool:
    return add_years(focal_grant, years) <= snapshot


def citation_is_in_window(focal_grant: date, citing_grant: date, years: int) -> bool:
    return focal_grant < citing_grant <= add_years(focal_grant, years)
