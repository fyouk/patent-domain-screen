"""Date parsing and fixed-window helpers with explicit quality bounds."""

from datetime import date


class DateQualityError(ValueError):
    """Raised when a source date is absent, malformed, or out of bounds."""


def parse_source_date(value: object, *, earliest: date, latest: date) -> date:
    """Parse an ISO source date and enforce an explicit observation range."""

    if earliest > latest:
        raise ValueError("earliest date must not be after latest date")

    text = "" if value is None else str(value).strip()
    try:
        parsed = date.fromisoformat(text)
    except (TypeError, ValueError) as exc:
        raise DateQualityError(f"invalid ISO date: {value!r}") from exc

    if parsed < earliest or parsed > latest:
        raise DateQualityError(
            f"date {parsed.isoformat()} outside "
            f"[{earliest.isoformat()}, {latest.isoformat()}]"
        )
    return parsed


def add_years(value: date, years: int) -> date:
    """Return an anniversary, clamping leap day to February 28 when needed."""

    if years < 0:
        raise ValueError("years must be non-negative")
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        if value.month == 2 and value.day == 29:
            return value.replace(year=value.year + years, day=28)
        raise
