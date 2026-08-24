"""Reference implementation of IPC-pair history calculations.

The full-data pipeline mirrors these semantics in SQL.  Keeping a small pure
Python implementation makes origin ties, component maturity, and follow-on
counting independently testable.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Iterable

from .ipc import unordered_pairs


@dataclass(frozen=True)
class PatentObservation:
    patent_id: str
    filing_date: date
    ipc_main_groups: tuple[str, ...]


@dataclass(frozen=True)
class PairHistory:
    code_a: str
    code_b: str
    first_observed_date: date
    origin_patent_ids: tuple[str, ...]
    member_patent_ids: tuple[str, ...]
    code_a_first_observed_date: date
    code_b_first_observed_date: date
    code_a_prior_patent_count: int
    code_b_prior_patent_count: int

    @property
    def patent_count(self) -> int:
        return len(self.member_patent_ids)

    @property
    def follow_on_patent_count(self) -> int:
        return self.patent_count - len(self.origin_patent_ids)


def summarize_pair_histories(
    observations: Iterable[PatentObservation],
) -> dict[tuple[str, str], PairHistory]:
    """Summarize every unordered pair across all patent observations."""

    dates_by_patent: dict[str, date] = {}
    codes_by_patent: dict[str, set[str]] = defaultdict(set)

    for observation in observations:
        prior_date = dates_by_patent.get(observation.patent_id)
        if prior_date is not None and prior_date != observation.filing_date:
            raise ValueError(
                f"conflicting filing dates for patent {observation.patent_id!r}"
            )
        dates_by_patent[observation.patent_id] = observation.filing_date
        codes_by_patent[observation.patent_id].update(observation.ipc_main_groups)

    component_patents: dict[str, list[tuple[date, str]]] = defaultdict(list)
    pair_patents: dict[tuple[str, str], list[tuple[date, str]]] = defaultdict(list)

    for patent_id, ipc_codes in codes_by_patent.items():
        filing_date = dates_by_patent[patent_id]
        for code in ipc_codes:
            component_patents[code].append((filing_date, patent_id))
        for pair in unordered_pairs(ipc_codes):
            pair_patents[pair].append((filing_date, patent_id))

    histories: dict[tuple[str, str], PairHistory] = {}
    for (code_a, code_b), members in pair_patents.items():
        first_observed = min(member_date for member_date, _ in members)
        member_ids = tuple(sorted(patent_id for _, patent_id in members))
        origin_ids = tuple(
            sorted(
                patent_id
                for member_date, patent_id in members
                if member_date == first_observed
            )
        )

        code_a_history = component_patents[code_a]
        code_b_history = component_patents[code_b]
        histories[(code_a, code_b)] = PairHistory(
            code_a=code_a,
            code_b=code_b,
            first_observed_date=first_observed,
            origin_patent_ids=origin_ids,
            member_patent_ids=member_ids,
            code_a_first_observed_date=min(value[0] for value in code_a_history),
            code_b_first_observed_date=min(value[0] for value in code_b_history),
            code_a_prior_patent_count=sum(
                member_date < first_observed for member_date, _ in code_a_history
            ),
            code_b_prior_patent_count=sum(
                member_date < first_observed for member_date, _ in code_b_history
            ),
        )

    return histories
