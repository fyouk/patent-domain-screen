from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
import re
from typing import Iterable, Mapping


GRANT_ID_PATTERN = re.compile(r"^CN[0-9]+[BC][0-9]?$")


@dataclass(frozen=True)
class CanonicalGrant:
    grant_publication_id: str
    application_id: str
    filing_date: date
    grant_publication_date: date
    forward_citation_count: int | None
    source_row_count: int


@dataclass(frozen=True)
class GrantFoldResult:
    grants: tuple[CanonicalGrant, ...]
    excluded_non_invention_rows: int
    held_conflict_grants: int


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _identifier(value: object) -> str:
    return re.sub(r"\s+", "", _text(value).upper())


def _date(value: object) -> date | None:
    try:
        return date.fromisoformat(_text(value))
    except ValueError:
        return None


def _nonnegative_int(value: object) -> int | None:
    text = _text(value)
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    if number < 0 or not number.is_integer():
        return None
    return int(number)


def canonicalize_grants(
    rows: Iterable[Mapping[str, object]],
) -> GrantFoldResult:
    """Fold duplicate A/B observations into distinct invention grants.

    A valid B/C grant identifier is authoritative over the provider's conflicting
    ``patent_type`` label. Identity conflicts remain held and do not enter the
    returned research universe. Duplicate cumulative citation observations use
    the maximum non-null value so deduplication cannot bias attention downward.
    """

    grouped: dict[str, list[Mapping[str, object]]] = defaultdict(list)
    excluded_non_invention_rows = 0
    for row in rows:
        grant_id = _identifier(row.get("grant_publication_id"))
        if not GRANT_ID_PATTERN.fullmatch(grant_id):
            excluded_non_invention_rows += 1
            continue
        grouped[grant_id].append(row)

    grants: list[CanonicalGrant] = []
    held_conflict_grants = 0
    for grant_id, observations in grouped.items():
        application_ids = {
            _identifier(row.get("application_id"))
            for row in observations
            if _identifier(row.get("application_id"))
        }
        filing_dates = {
            parsed
            for row in observations
            if (parsed := _date(row.get("filing_date"))) is not None
        }
        grant_dates = {
            parsed
            for row in observations
            if (parsed := _date(row.get("grant_publication_date"))) is not None
        }
        if (
            len(application_ids) != 1
            or len(filing_dates) != 1
            or len(grant_dates) != 1
        ):
            held_conflict_grants += 1
            continue
        citation_values = [
            parsed
            for row in observations
            if (
                parsed := _nonnegative_int(row.get("forward_citation_count"))
            )
            is not None
        ]
        grants.append(
            CanonicalGrant(
                grant_publication_id=grant_id,
                application_id=next(iter(application_ids)),
                filing_date=min(filing_dates),
                grant_publication_date=next(iter(grant_dates)),
                forward_citation_count=(
                    max(citation_values) if citation_values else None
                ),
                source_row_count=len(observations),
            )
        )

    return GrantFoldResult(
        grants=tuple(sorted(grants, key=lambda row: row.grant_publication_id)),
        excluded_non_invention_rows=excluded_non_invention_rows,
        held_conflict_grants=held_conflict_grants,
    )
