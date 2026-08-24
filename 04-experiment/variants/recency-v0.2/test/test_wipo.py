import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

import recency_test_bootstrap  # noqa: F401
from recency_domain.wipo import (
    classify_main_group_version,
    main_group_to_wipo_symbol,
    parse_scheme_zip,
    parse_validity_zip,
    parse_warning_symbols_zip,
    summarize_validity,
)

SCHEME = """<?xml version='1.0' encoding='UTF-8'?>
<IPCScheme xmlns="http://www.wipo.int/classifications/ipc/masterfiles" edition="20240101" lang="EN">
  <ipcEntry kind="m" symbol="A01B0001000000" edition="19680901,20060101" entryType="K"><textBody><title><titlePart><text>Stable tools</text></titlePart></title></textBody></ipcEntry>
  <ipcEntry kind="m" symbol="B01C0003000000" edition="20140101" entryType="I"><textBody><title><titlePart><text>Index only</text></titlePart></title></textBody></ipcEntry>
</IPCScheme>
"""

VALIDITY = """<?xml version='1.0' encoding='UTF-8'?>
<ipcr-validity-list>
 <subclass-list>
  <subclass-description><section>A</section><class>01</class><subclass>B</subclass></subclass-description>
  <ipcr-symbol classification-level="P" entry-type="K" validity-date-from="19680901" validity-date-to="20051231"><main-group>1</main-group><subgroup>00</subgroup></ipcr-symbol>
  <ipcr-symbol classification-level="C" entry-type="K" validity-date-from="20060101"><main-group>1</main-group><subgroup>00</subgroup></ipcr-symbol>
 </subclass-list>
 <subclass-list>
  <subclass-description><section>B</section><class>01</class><subclass>C</subclass></subclass-description>
  <ipcr-symbol classification-level="A" entry-type="I" validity-date-from="20140101"><main-group>3</main-group><subgroup>00</subgroup></ipcr-symbol>
 </subclass-list>
</ipcr-validity-list>
"""

WARNINGS = """<?xml version='1.0' encoding='UTF-8'?>
<ipcWarnings><ipcWarning symbol="A01B0001000000" type="manual"/></ipcWarnings>
"""


class WipoVersionEvidenceTests(unittest.TestCase):
    def test_converts_internal_main_group_to_fourteen_character_symbol(self):
        self.assertEqual(main_group_to_wipo_symbol("A01B1"), "A01B0001000000")
        self.assertEqual(main_group_to_wipo_symbol("H04N23"), "H04N0023000000")
        with self.assertRaises(ValueError):
            main_group_to_wipo_symbol("A00B1")

    def test_parses_scheme_and_validity_and_merges_reform_adjacent_k_intervals(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            scheme_zip = root / "scheme.zip"
            validity_zip = root / "validity.zip"
            with zipfile.ZipFile(scheme_zip, "w") as archive:
                archive.writestr("scheme.xml", SCHEME)
            with zipfile.ZipFile(validity_zip, "w") as archive:
                archive.writestr("validity.xml", VALIDITY)
            warnings_zip = root / "warnings.zip"
            with zipfile.ZipFile(warnings_zip, "w") as archive:
                archive.writestr("warnings.xml", WARNINGS)

            scheme = parse_scheme_zip(scheme_zip, "scheme.xml")
            validity = parse_validity_zip(validity_zip, "validity.xml")
            self.assertEqual(
                parse_warning_symbols_zip(warnings_zip, "warnings.xml"),
                {"A01B0001000000"},
            )
            self.assertEqual(scheme["A01B0001000000"].entry_type, "K")
            self.assertEqual(scheme["B01C0003000000"].entry_type, "I")
            summary = summarize_validity(validity["A01B0001000000"], date(2021, 1, 1))
            self.assertEqual(summary.first_classifying_date, date(1968, 9, 1))
            self.assertEqual(
                summary.current_contiguous_classifying_start, date(1968, 9, 1)
            )
            self.assertEqual(summary.specific_scope_episode_start, date(2006, 1, 1))

            stable = classify_main_group_version(
                code="A01B1",
                origin_date=date(2021, 1, 1),
                snapshot_date=date(2024, 12, 31),
                scheme_entries=scheme,
                validity_records=validity,
                warning_symbols=set(),
                min_code_age_years=5,
            )
            self.assertEqual(stable.disposition, "CONCORDANCE_REQUIRED")
            self.assertEqual(
                stable.reason_codes,
                ("HISTORICAL_RCL_NOT_AUDITED",),
            )

            indexing = classify_main_group_version(
                code="B01C3",
                origin_date=date(2021, 1, 1),
                snapshot_date=date(2024, 12, 31),
                scheme_entries=scheme,
                validity_records=validity,
                warning_symbols=set(),
                min_code_age_years=5,
            )
            self.assertEqual(indexing.disposition, "FAIL")
            self.assertIn("PURE_INDEXING", indexing.reason_codes)


if __name__ == "__main__":
    unittest.main()
