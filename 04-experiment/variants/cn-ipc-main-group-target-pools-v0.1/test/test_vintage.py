from __future__ import annotations

from datetime import date
import sys
import unittest
from pathlib import Path


VARIANT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = VARIANT_ROOT.parents[2]
sys.path.insert(0, str(VARIANT_ROOT / "code"))
sys.path.insert(
    0,
    str(
        PROJECT_ROOT
        / "04-experiment/variants/recency-v0.2/code"
    ),
)

from recency_domain.wipo import SchemeEntry, ValidityRecord  # noqa: E402


class CodeVintageTests(unittest.TestCase):
    def test_builds_current_wipo_vintage_evidence_for_compact_main_group(self):
        try:
            from cn_main_group.vintage import build_code_vintage_evidence
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"code-vintage feature is missing: {error}")

        symbol = "G06N0020000000"
        scheme = {
            symbol: SchemeEntry(
                symbol=symbol,
                entry_type="K",
                editions=(date(2020, 1, 1),),
                title="Machine learning",
            )
        }
        validity = {
            symbol: (
                ValidityRecord(
                    symbol=symbol,
                    entry_type="K",
                    classification_level="A",
                    validity_from=date(2020, 1, 1),
                    validity_to=None,
                    core_predecessor=None,
                ),
            )
        }

        rows = build_code_vintage_evidence(
            codes=("G06N20",),
            snapshot_date=date(2025, 1, 1),
            scheme_entries=scheme,
            validity_records=validity,
            warning_symbols=set(),
        )

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.ipc_main_group, "G06N20")
        self.assertEqual(row.wipo_symbol, symbol)
        self.assertEqual(row.scheme_entry_type, "K")
        self.assertEqual(row.entry_type_at_snapshot, "K")
        self.assertEqual(row.first_classifying_date, date(2020, 1, 1))
        self.assertEqual(
            row.current_contiguous_classifying_start, date(2020, 1, 1)
        )
        self.assertFalse(row.warning_applies)
        self.assertEqual(row.scheme_title, "Machine learning")
        self.assertEqual(row.concordance_status, "HISTORICAL_RCL_NOT_AUDITED")


if __name__ == "__main__":
    unittest.main()
