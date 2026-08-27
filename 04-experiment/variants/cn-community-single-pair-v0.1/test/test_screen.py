from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class SinglePairScreenTests(unittest.TestCase):
    def test_emits_young_pair_and_case_c_without_portfolio_union(self):
        try:
            from cn_single_pair.gates import ScreeningThresholds
            from cn_single_pair.screen import run_single_pair_screen
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"single-pair screen is missing: {error}")

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            clock_path = root / "patent_clock.parquet"
            ipc_path = root / "patent_ipc.parquet"
            output_root = root / "output"
            grants: list[dict[str, object]] = []
            ipc_rows: list[dict[str, object]] = []

            def add_grant(
                patent_id: str,
                filing_date: date,
                codes: tuple[str, ...],
                citation: int | None = None,
            ) -> None:
                grants.append(
                    {
                        "patent_id": patent_id,
                        "filing_date": filing_date,
                        "patent_date": date(2024, 1, 1),
                        "patent_title": patent_id,
                        "wipo_kind": "B",
                        "forward_citation_count": citation,
                    }
                )
                ipc_rows.extend(
                    {
                        "patent_id": patent_id,
                        "ipc_main_group": code,
                        "has_inventive": None,
                        "has_additional": None,
                    }
                    for code in codes
                )

            # Two strictly-prior observations for each young-pair component.
            add_grant("PA1", date(2016, 1, 1), ("A01B1",))
            add_grant("PA2", date(2016, 6, 1), ("A01B1",))
            add_grant("PB1", date(2016, 1, 1), ("A01C1",))
            add_grant("PB2", date(2016, 6, 1), ("A01C1",))
            for index, filing in enumerate(
                (date(2020, 1, 1), date(2021, 1, 1), date(2022, 1, 1)),
                start=1,
            ):
                add_grant(f"Y{index}", filing, ("A01B1", "A01C1"))

            # Situation C: a different single pair with pre-2020 origin.
            for index, filing in enumerate(
                (date(2019, 1, 1), date(2019, 2, 1), date(2019, 3, 1)),
                start=1,
            ):
                add_grant(f"E{index}", filing, ("G06F16", "G06F40"))

            # Two 2-member pairs share one code but must never merge to scale 4.
            for index in range(2):
                add_grant(
                    f"W1{index}",
                    date(2021, 6, index + 1),
                    ("H01M4", "H01M10"),
                )
                add_grant(
                    f"W2{index}",
                    date(2021, 7, index + 1),
                    ("H01M4", "H02J7"),
                )

            pq.write_table(pa.Table.from_pylist(grants), clock_path)
            pq.write_table(pa.Table.from_pylist(ipc_rows), ipc_path)
            thresholds = ScreeningThresholds(
                origin_start=date(2020, 1, 1),
                min_component_prior_years=3,
                min_component_prior_grants=2,
                min_pair_grants=3,
                watchlist_pair_grants=3,
            )

            summary = run_single_pair_screen(
                patent_clock_path=clock_path,
                patent_ipc_path=ipc_path,
                output_root=output_root,
                thresholds=thresholds,
            )

            ledger = pq.read_table(output_root / "pair-gate-ledger.parquet").to_pylist()
            pair_stats = pq.read_table(output_root / "pair-stats.parquet").to_pylist()
            statuses = {(row["code_a"], row["code_b"]): row["pair_status"] for row in ledger}
            pair_counts = {
                (row["code_a"], row["code_b"]): row["pair_grant_count"]
                for row in pair_stats
            }
            self.assertEqual(summary.run_status, "YOUNG_LARGE_SINGLE_PAIR_FOUND")
            self.assertEqual(
                statuses[("A01B1", "A01C1")],
                "YOUNG_LARGE_SINGLE_PAIR_CANDIDATE",
            )
            self.assertEqual(
                statuses[("G06F16", "G06F40")], "EARLY_DOMAIN_NOW_MATURE"
            )
            self.assertEqual(pair_counts[("H01M10", "H01M4")], 2)
            self.assertEqual(pair_counts[("H01M4", "H02J7")], 2)
            self.assertNotIn(("H01M10", "H02J7"), pair_counts)


if __name__ == "__main__":
    unittest.main()
