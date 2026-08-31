from __future__ import annotations

from datetime import date
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


CODE_ROOT = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE_ROOT))


class MainGroupScreenTests(unittest.TestCase):
    def test_counts_unique_applications_in_primary_main_group_only(self):
        try:
            from cn_main_group.gates import MainGroupThresholds
            from cn_main_group.screen import run_main_group_screen
            from cn_main_group.vintage import CodeVintageEvidence
        except (ImportError, ModuleNotFoundError) as error:
            self.fail(f"main-group screen feature is missing: {error}")

        grants = [
            {
                "patent_id": "CN100000001B",
                "application_id": "CN202010000001.0",
                "filing_date": date(2020, 2, 1),
                "patent_date": date(2021, 2, 1),
                "patent_title": "one B",
                "wipo_kind": "B",
            },
            {
                "patent_id": "CN100000001C",
                "application_id": "CN202010000001.0",
                "filing_date": date(2020, 2, 1),
                "patent_date": date(2022, 2, 1),
                "patent_title": "one C",
                "wipo_kind": "C",
            },
            {
                "patent_id": "CN100000002B",
                "application_id": "CN202010000002.0",
                "filing_date": date(2021, 2, 1),
                "patent_date": date(2022, 2, 1),
                "patent_title": "two",
                "wipo_kind": "B",
            },
            {
                "patent_id": "CN100000003B",
                "application_id": "CN202010000003.0",
                "filing_date": date(2022, 2, 1),
                "patent_date": date(2023, 2, 1),
                "patent_title": "three",
                "wipo_kind": "B",
            },
            {
                "patent_id": "CN100000004B",
                "application_id": "CN202010000004.0",
                "filing_date": date(2023, 2, 1),
                "patent_date": date(2024, 2, 1),
                "patent_title": "four",
                "wipo_kind": "B",
            },
        ]
        primary = [
            {
                "patent_id": row["patent_id"],
                "primary_ipc_main_group": "G06N20",
            }
            for row in grants
        ]
        vintage = (
            CodeVintageEvidence(
                ipc_main_group="G06N20",
                wipo_symbol="G06N0020000000",
                scheme_entry_type="K",
                scheme_title="Machine learning",
                symbol_first_appearance_date=date(2020, 1, 1),
                first_classifying_date=date(2020, 1, 1),
                current_contiguous_classifying_start=date(2020, 1, 1),
                entry_type_at_snapshot="K",
                warning_applies=False,
                concordance_status="HISTORICAL_RCL_NOT_AUDITED",
            ),
        )
        thresholds = MainGroupThresholds(
            recent_member_start=date(2022, 1, 1),
            tier_a_total=4,
            tier_a_recent=2,
            tier_b_total=3,
            tier_b_recent=2,
            watchlist_total=2,
            watchlist_recent=1,
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            primary_path = root / "primary.parquet"
            output = root / "results"
            pq.write_table(pa.Table.from_pylist(grants), grants_path)
            pq.write_table(pa.Table.from_pylist(primary), primary_path)

            summary = run_main_group_screen(
                canonical_grants_path=grants_path,
                patent_primary_ipc_path=primary_path,
                output_root=output,
                code_vintage_evidence=vintage,
                thresholds=thresholds,
            )

            stats = pq.read_table(output / "main-group-stats.parquet").to_pylist()
            self.assertEqual(stats[0]["ipc_main_group"], "G06N20")
            self.assertEqual(stats[0]["application_count"], 4)
            candidates = pq.read_table(
                output / "target-pool-candidates-a.parquet"
            ).to_pylist()
            self.assertEqual(len(candidates), 1)
            self.assertEqual(
                candidates[0]["pool_status"],
                "IPC_MAIN_GROUP_TARGET_POOL_CANDIDATE_A",
            )
            members = pq.read_table(
                output / "target-pool-members.parquet"
            ).to_pylist()
            self.assertEqual(len(members), 4)
            self.assertEqual(
                {row["application_id"] for row in members},
                {
                    "CN202010000001.0",
                    "CN202010000002.0",
                    "CN202010000003.0",
                    "CN202010000004.0",
                },
            )
            buckets = {
                row["application_id"]: row["member_recency_bucket"]
                for row in members
            }
            self.assertEqual(
                buckets["CN202010000001.0"], "OUTSIDE_RECENT_COHORT"
            )
            self.assertEqual(
                buckets["CN202010000002.0"], "OUTSIDE_RECENT_COHORT"
            )
            self.assertEqual(
                buckets["CN202010000003.0"], "RECENT_2022_2024"
            )
            self.assertEqual(
                buckets["CN202010000004.0"], "RECENT_2022_2024"
            )
            self.assertEqual(summary.candidate_a_count, 1)
            self.assertEqual(summary.candidate_b_count, 0)
            self.assertEqual(summary.lineage_hold_count, 1)

    def test_holds_application_with_conflicting_primary_main_groups(self):
        from cn_main_group.gates import MainGroupThresholds
        from cn_main_group.screen import run_main_group_screen
        from cn_main_group.vintage import CodeVintageEvidence

        grants = [
            {
                "patent_id": "CN200000001B",
                "application_id": "CN202010000099.0",
                "filing_date": date(2021, 1, 1),
                "patent_date": date(2022, 1, 1),
                "patent_title": "B",
                "wipo_kind": "B",
            },
            {
                "patent_id": "CN200000001C",
                "application_id": "CN202010000099.0",
                "filing_date": date(2021, 1, 1),
                "patent_date": date(2023, 1, 1),
                "patent_title": "C",
                "wipo_kind": "C",
            },
            {
                "patent_id": "CN200000002B",
                "application_id": "CN202010000100.0",
                "filing_date": date(2021, 2, 1),
                "patent_date": date(2022, 2, 1),
                "patent_title": "B with primary",
                "wipo_kind": "B",
            },
            {
                "patent_id": "CN200000002C",
                "application_id": "CN202010000100.0",
                "filing_date": date(2021, 2, 1),
                "patent_date": date(2023, 2, 1),
                "patent_title": "C missing primary",
                "wipo_kind": "C",
            },
        ]
        primary = [
            {
                "patent_id": "CN200000001B",
                "primary_ipc_main_group": "G06N20",
            },
            {
                "patent_id": "CN200000001C",
                "primary_ipc_main_group": "H10W10",
            },
            {
                "patent_id": "CN200000002B",
                "primary_ipc_main_group": "G06N20",
            },
        ]
        vintage = tuple(
            CodeVintageEvidence(
                ipc_main_group=code,
                wipo_symbol=symbol,
                scheme_entry_type="K",
                scheme_title=code,
                symbol_first_appearance_date=date(2020, 1, 1),
                first_classifying_date=date(2020, 1, 1),
                current_contiguous_classifying_start=date(2020, 1, 1),
                entry_type_at_snapshot="K",
                warning_applies=False,
                concordance_status="HISTORICAL_RCL_NOT_AUDITED",
            )
            for code, symbol in (
                ("G06N20", "G06N0020000000"),
                ("H10W10", "H10W0010000000"),
            )
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            primary_path = root / "primary.parquet"
            output = root / "results"
            pq.write_table(pa.Table.from_pylist(grants), grants_path)
            pq.write_table(pa.Table.from_pylist(primary), primary_path)

            summary = run_main_group_screen(
                canonical_grants_path=grants_path,
                patent_primary_ipc_path=primary_path,
                output_root=output,
                code_vintage_evidence=vintage,
                thresholds=MainGroupThresholds(
                    tier_a_total=1,
                    tier_a_recent=1,
                    tier_b_total=1,
                    tier_b_recent=1,
                    watchlist_total=1,
                    watchlist_recent=1,
                ),
            )

            holds = pq.read_table(
                output / "application-primary-ipc-holds.parquet"
            ).to_pylist()
            self.assertEqual(len(holds), 2)
            hold_reasons = {
                row["application_id"]: row["hold_reasons"] for row in holds
            }
            self.assertEqual(
                hold_reasons["CN202010000099.0"],
                ["PRIMARY_MAIN_GROUP_CONFLICT"],
            )
            self.assertEqual(
                hold_reasons["CN202010000100.0"],
                ["PRIMARY_MAIN_GROUP_MISSING_ON_GRANT"],
            )
            self.assertEqual(summary.held_application_count, 2)
            self.assertEqual(
                pq.read_table(output / "target-pool-members.parquet").num_rows,
                0,
            )

    def test_summary_counts_independent_gates_even_when_final_status_is_code_hold(self):
        from cn_main_group.gates import MainGroupThresholds
        from cn_main_group.screen import run_main_group_screen
        from cn_main_group.vintage import CodeVintageEvidence

        grants = [{
            "patent_id": "CN300000001B",
            "application_id": "CN198510000001.0",
            "filing_date": date(1985, 1, 1),
            "patent_date": date(1986, 1, 1),
            "patent_title": "old",
            "wipo_kind": "B",
        }]
        primary = [{
            "patent_id": "CN300000001B",
            "primary_ipc_main_group": "A01B1",
        }]
        vintage = (CodeVintageEvidence(
            ipc_main_group="A01B1",
            wipo_symbol="A01B0001000000",
            scheme_entry_type="K",
            scheme_title="old code",
            symbol_first_appearance_date=date(1968, 9, 1),
            first_classifying_date=date(1968, 9, 1),
            current_contiguous_classifying_start=date(1968, 9, 1),
            entry_type_at_snapshot="K",
            warning_applies=False,
            concordance_status="HISTORICAL_RCL_NOT_AUDITED",
        ),)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            primary_path = root / "primary.parquet"
            output = root / "results"
            pq.write_table(pa.Table.from_pylist(grants), grants_path)
            pq.write_table(pa.Table.from_pylist(primary), primary_path)

            summary = run_main_group_screen(
                canonical_grants_path=grants_path,
                patent_primary_ipc_path=primary_path,
                output_root=output,
                code_vintage_evidence=vintage,
                thresholds=MainGroupThresholds(
                    tier_a_total=2,
                    tier_a_recent=2,
                    tier_b_total=2,
                    tier_b_recent=2,
                    watchlist_total=2,
                    watchlist_recent=2,
                ),
            )

            self.assertEqual(summary.code_vintage_hold_count, 1)
            self.assertEqual(summary.member_recency_fail_count, 1)
            self.assertEqual(summary.scale_insufficient_count, 1)

    def test_watchlist_only_run_has_explicit_nonempty_status(self):
        from cn_main_group.gates import MainGroupThresholds
        from cn_main_group.screen import run_main_group_screen
        from cn_main_group.vintage import CodeVintageEvidence

        grants = [
            {
                "patent_id": f"CN40000000{index}B",
                "application_id": f"CN20201000020{index}.0",
                "filing_date": date(2021 + index, 1, 1),
                "patent_date": date(2022 + index, 1, 1),
                "patent_title": f"watch {index}",
                "wipo_kind": "B",
            }
            for index in range(2)
        ]
        primary = [
            {
                "patent_id": row["patent_id"],
                "primary_ipc_main_group": "G16H70",
            }
            for row in grants
        ]
        vintage = (CodeVintageEvidence(
            ipc_main_group="G16H70",
            wipo_symbol="G16H0070000000",
            scheme_entry_type="K",
            scheme_title="Medical references",
            symbol_first_appearance_date=date(2018, 1, 1),
            first_classifying_date=date(2018, 1, 1),
            current_contiguous_classifying_start=date(2018, 1, 1),
            entry_type_at_snapshot="K",
            warning_applies=True,
            concordance_status="HISTORICAL_RCL_NOT_AUDITED",
        ),)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            primary_path = root / "primary.parquet"
            output = root / "results"
            pq.write_table(pa.Table.from_pylist(grants), grants_path)
            pq.write_table(pa.Table.from_pylist(primary), primary_path)

            summary = run_main_group_screen(
                canonical_grants_path=grants_path,
                patent_primary_ipc_path=primary_path,
                output_root=output,
                code_vintage_evidence=vintage,
                thresholds=MainGroupThresholds(
                    tier_a_total=5,
                    tier_a_recent=5,
                    tier_b_total=3,
                    tier_b_recent=3,
                    watchlist_total=2,
                    watchlist_recent=2,
                ),
            )

            self.assertEqual(summary.candidate_a_count, 0)
            self.assertEqual(summary.candidate_b_count, 0)
            self.assertEqual(summary.watchlist_count, 1)
            self.assertEqual(
                summary.run_status, "WATCHLIST_ONLY_TARGET_POOLS_FOUND"
            )


if __name__ == "__main__":
    unittest.main()
