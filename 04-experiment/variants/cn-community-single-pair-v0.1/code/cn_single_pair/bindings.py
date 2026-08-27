from __future__ import annotations

import hashlib
import json


def canonical_digest(payload: object) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    ).hexdigest()


def require_input_digest(summary: dict[str, object], expected: str) -> None:
    if summary.get("input_digest") != expected:
        raise ValueError("resume input binding drift")
