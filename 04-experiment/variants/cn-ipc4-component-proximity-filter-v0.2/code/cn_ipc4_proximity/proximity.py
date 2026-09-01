from __future__ import annotations

from dataclasses import dataclass
import re


_SUBCLASS_PATTERN = re.compile(
    r"^(?P<section>[A-H])"
    r"(?P<class_number>0[1-9]|[1-9][0-9])"
    r"(?P<subclass_letter>[A-Z])$"
)


@dataclass(frozen=True)
class IPCSubclass:
    section: str
    class_number: str
    subclass_letter: str

    @property
    def class_id(self) -> str:
        return f"{self.section}{self.class_number}"


@dataclass(frozen=True)
class PairProximityDecision:
    code_a: str
    code_b: str
    code_a_section: str | None
    code_b_section: str | None
    code_a_class: str | None
    code_b_class: str | None
    proximity_relation: str
    filter_disposition: str
    proximity_excluded: bool
    proximity_semantic_review_flag: bool
    downstream_semantic_audit_required: bool
    citation_qualification_status: str
    reason_codes: tuple[str, ...]


def parse_ipc_subclass(symbol: str) -> IPCSubclass | None:
    if not isinstance(symbol, str):
        return None
    match = _SUBCLASS_PATTERN.fullmatch(symbol)
    if match is None:
        return None
    return IPCSubclass(
        section=match.group("section"),
        class_number=match.group("class_number"),
        subclass_letter=match.group("subclass_letter"),
    )


def classify_pair(code_a: str, code_b: str) -> PairProximityDecision:
    if code_a >= code_b:
        raise ValueError("IPC pair must satisfy code_a < code_b")
    parsed_a = parse_ipc_subclass(code_a)
    parsed_b = parse_ipc_subclass(code_b)
    common = {
        "code_a": code_a,
        "code_b": code_b,
        "code_a_section": parsed_a.section if parsed_a else None,
        "code_b_section": parsed_b.section if parsed_b else None,
        "code_a_class": parsed_a.class_id if parsed_a else None,
        "code_b_class": parsed_b.class_id if parsed_b else None,
        "citation_qualification_status": (
            "NOT_EVALUATED_BY_PROXIMITY_FILTER"
        ),
    }
    if parsed_a is None or parsed_b is None:
        return PairProximityDecision(
            **common,
            proximity_relation="INVALID_STRUCTURED_IPC_SUBCLASS",
            filter_disposition="HOLD_INVALID_STRUCTURED_IPC",
            proximity_excluded=True,
            proximity_semantic_review_flag=False,
            downstream_semantic_audit_required=False,
            reason_codes=("STRUCTURED_PARSE_FAILED",),
        )
    if parsed_a.class_id == parsed_b.class_id:
        return PairProximityDecision(
            **common,
            proximity_relation="SAME_IPC_CLASS",
            filter_disposition="EXCLUDED_SAME_IPC_CLASS",
            proximity_excluded=True,
            proximity_semantic_review_flag=False,
            downstream_semantic_audit_required=True,
            reason_codes=("SAME_SECTION_AND_CLASS",),
        )
    if parsed_a.section == parsed_b.section:
        return PairProximityDecision(
            **common,
            proximity_relation="SAME_IPC_SECTION_DIFFERENT_CLASS",
            filter_disposition="RETAINED_SEMANTIC_REVIEW_REQUIRED",
            proximity_excluded=False,
            proximity_semantic_review_flag=True,
            downstream_semantic_audit_required=True,
            reason_codes=("SAME_SECTION_DIFFERENT_CLASS",),
        )
    return PairProximityDecision(
        **common,
        proximity_relation="CROSS_IPC_SECTION",
        filter_disposition="RETAINED_CROSS_SECTION",
        proximity_excluded=False,
        proximity_semantic_review_flag=False,
        downstream_semantic_audit_required=True,
        reason_codes=("DIFFERENT_SECTION",),
    )
