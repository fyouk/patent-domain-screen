from __future__ import annotations

from datetime import date
import importlib
import inspect
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


VARIANT_ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = VARIANT_ROOT / "code"
SCREEN_MODULE = CODE_ROOT / "cn_ipc4/screen.py"
sys.path.insert(0, str(CODE_ROOT))


def _load_modules():
    if not SCREEN_MODULE.is_file():
        raise AssertionError("application-level IPC4 screen is missing")
    screen = importlib.import_module("cn_ipc4.screen")
    gates = importlib.import_module("cn_ipc4.gates")
    return screen, gates


def _grant(
    patent_id: str,
    application_id: str,
    filing_date: date,
    patent_date: date,
    title: str,
) -> dict[str, object]:
    return {
        "patent_id": patent_id,
        "application_id": application_id,
        "filing_date": filing_date,
        "patent_date": patent_date,
        "patent_title": title,
        "wipo_kind": patent_id[-1],
        "forward_citation_count": None,
        "source_row_count": 1,
        "best_stage_priority": 0,
    }


def _ipc(patent_id: str, ipc_main_group: str) -> dict[str, object]:
    return {
        "patent_id": patent_id,
        "ipc_main_group": ipc_main_group,
        "has_inventive": None,
        "has_additional": None,
    }


class IPC4ApplicationScreenTests(unittest.TestCase):
    def test_builds_deduplicated_trajectories_support_audit_and_review_sample(self):
        screen, gates = _load_modules()
        grants = [
            _grant(
                "CN500000001B",
                "CN201510000001.0",
                date(2015, 1, 1),
                date(2017, 1, 1),
                "Neural computation precursor",
            ),
            _grant(
                "CN500000002B",
                "CN201510000002.0",
                date(2015, 1, 1),
                date(2017, 1, 2),
                "Vision precursor",
            ),
            _grant(
                "CN500000010B",
                "CN202010000010.0",
                date(2020, 1, 1),
                date(2022, 1, 1),
                "Origin neural vision application",
            ),
            _grant(
                "CN500000020B",
                "CN202010000020.0",
                date(2020, 2, 1),
                date(2022, 2, 1),
                "Union support neural document",
            ),
            _grant(
                "CN500000021C",
                "CN202010000020.0",
                date(2020, 2, 1),
                date(2023, 2, 1),
                "Union support vision document",
            ),
            _grant(
                "CN500000030B",
                "CN202110000030.0",
                date(2021, 1, 1),
                date(2023, 1, 1),
                "Follow-on neural vision application",
            ),
            _grant(
                "CN500000040B",
                "CN202010000040.0",
                date(2020, 3, 1),
                date(2022, 3, 1),
                "Conflicting application one",
            ),
            _grant(
                "CN500000041C",
                "CN202010000040.0",
                date(2020, 4, 1),
                date(2023, 3, 1),
                "Conflicting application two",
            ),
            _grant(
                "CN500000050B",
                "CN202010000050.0",
                date(2020, 5, 1),
                date(2022, 5, 1),
                "Invalid IPC fixture",
            ),
        ]
        ipc_rows = [
            _ipc("CN500000001B", "G06N3"),
            _ipc("CN500000002B", "G06V10"),
            _ipc("CN500000010B", "G06N3"),
            _ipc("CN500000010B", "G06V10"),
            _ipc("CN500000020B", "G06N3"),
            _ipc("CN500000021C", "G06V10"),
            _ipc("CN500000030B", "G06N3"),
            _ipc("CN500000030B", "G06V10"),
            _ipc("CN500000040B", "G06N3"),
            _ipc("CN500000040B", "G06V10"),
            _ipc("CN500000041C", "G06N3"),
            _ipc("CN500000041C", "G06V10"),
            _ipc("CN500000050B", "G06N0"),
        ]

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "canonical-grants.parquet"
            ipc_path = root / "patent-ipc.parquet"
            output = root / "results"
            pq.write_table(pa.Table.from_pylist(grants), grants_path)
            pq.write_table(pa.Table.from_pylist(ipc_rows), ipc_path)
            thresholds = gates.IPC4Thresholds(
                min_component_prior_applications=1,
                tier_a_total=3,
                tier_a_follow_on=2,
                tier_a_recent=3,
                tier_b_total=2,
                tier_b_follow_on=1,
                tier_b_recent=2,
                watchlist_total=1,
                watchlist_follow_on=1,
                watchlist_recent=1,
            )

            result = screen.run_ipc4_screen(
                canonical_grants_path=grants_path,
                patent_ipc_path=ipc_path,
                output_root=output,
                thresholds=thresholds,
                semantic_sample_per_stratum=2,
            )

            self.assertEqual(result.run_status, "IPC4_TARGET_POOLS_FOUND")
            self.assertEqual(result.pair_count, 1)
            self.assertEqual(result.pair_membership_count, 3)
            self.assertEqual(result.candidate_a_count, 1)
            self.assertEqual(result.candidate_b_count, 0)
            self.assertEqual(result.watchlist_count, 0)
            self.assertEqual(result.held_application_count, 1)
            if not hasattr(result, "no_pair_application_count"):
                self.fail("no-pair application disposition count is missing")
            self.assertEqual(result.no_pair_application_count, 3)
            self.assertEqual(result.invalid_main_group_count, 1)
            self.assertEqual(result.cross_grant_union_only_membership_count, 1)
            self.assertEqual(result.selected_member_count, 3)
            self.assertEqual(result.selected_unique_application_count, 3)
            if not hasattr(result, "estimated_pair_membership_count"):
                self.fail("pair-capacity estimate is missing from the run summary")
            self.assertEqual(result.estimated_pair_membership_count, 3)
            if not hasattr(result, "estimated_grant_pair_membership_count"):
                self.fail("grant-pair capacity estimate is missing")
            self.assertEqual(result.estimated_grant_pair_membership_count, 2)
            self.assertEqual(result.max_subclasses_per_application, 2)
            self.assertEqual(result.capacity_status, "PASS")
            self.assertEqual(
                {path.name for path in output.iterdir() if path.is_file()},
                set(screen.OUTPUT_FILES),
            )

            stats = pq.read_table(output / "pair-stats.parquet").to_pylist()
            self.assertEqual(len(stats), 1)
            self.assertEqual(stats[0]["code_a"], "G06N")
            self.assertEqual(stats[0]["code_b"], "G06V")
            self.assertEqual(stats[0]["origin_date"], date(2020, 1, 1))
            self.assertEqual(stats[0]["application_count"], 3)
            self.assertEqual(stats[0]["origin_application_count"], 1)
            self.assertEqual(stats[0]["follow_on_application_count"], 2)
            self.assertEqual(stats[0]["recent_application_count"], 3)
            self.assertEqual(stats[0]["code_a_prior_application_count"], 1)
            self.assertEqual(stats[0]["code_b_prior_application_count"], 1)

            ledger = pq.read_table(output / "pair-gate-ledger.parquet").to_pylist()
            self.assertEqual(ledger[0]["pair_status"], "IPC4_TRAJECTORY_CANDIDATE_A")
            self.assertEqual(ledger[0]["support_audit_status"], "CROSS_GRANT_UNION_ONLY_PRESENT")

            annual = pq.read_table(output / "annual-trajectory.parquet").to_pylist()
            self.assertEqual(
                [(row["filing_year"], row["application_count"]) for row in annual],
                [(2020, 2), (2021, 1)],
            )

            members = pq.read_table(output / "application-members.parquet").to_pylist()
            self.assertEqual(len(members), 3)
            self.assertEqual(
                {row["support_mode"] for row in members},
                {"SAME_GRANT", "CROSS_GRANT_UNION_ONLY"},
            )
            self.assertEqual(
                len({row["application_id"] for row in members}),
                len(members),
            )

            support = pq.read_table(output / "pair-support-audit.parquet").to_pylist()
            self.assertEqual(support[0]["same_grant_support_application_count"], 2)
            self.assertEqual(support[0]["cross_grant_union_only_application_count"], 1)

            sample = pq.read_table(output / "semantic-review-sample.parquet").to_pylist()
            self.assertGreaterEqual(len(sample), 1)
            self.assertEqual(
                len({row["application_id"] for row in sample}),
                len(sample),
            )
            self.assertIn("ORIGIN", {row["sample_stratum"] for row in sample})
            sample_stratum_by_application = {
                row["application_id"]: row["sample_stratum"] for row in sample
            }
            self.assertEqual(
                sample_stratum_by_application["CN202010000020.0"],
                "PEAK_FOLLOW_ON_YEAR",
            )
            self.assertEqual(
                sample_stratum_by_application["CN202110000030.0"],
                "RECENT",
            )

            holds = pq.read_table(output / "application-holds.parquet").to_pylist()
            holds_by_id = {row["application_id"]: row for row in holds}
            self.assertEqual(len(holds_by_id), 4)
            self.assertEqual(
                holds_by_id["CN202010000040.0"]["disposition"],
                "APPLICATION_HOLD",
            )
            self.assertIn(
                "FILING_DATE_CONFLICT",
                holds_by_id["CN202010000040.0"]["hold_reasons"],
            )
            self.assertEqual(
                holds_by_id["CN201510000001.0"]["disposition"],
                "NO_PAIR_AFTER_IPC4_DEDUP",
            )
            self.assertIn(
                "FEWER_THAN_TWO_VALID_IPC_SUBCLASSES",
                holds_by_id["CN201510000001.0"]["hold_reasons"],
            )
            self.assertIn(
                "NO_VALID_IPC_SUBCLASS",
                holds_by_id["CN202010000050.0"]["hold_reasons"],
            )

            parse_holds = pq.read_table(output / "ipc-parse-holds.parquet").to_pylist()
            self.assertEqual(parse_holds[0]["ipc_main_group"], "G06N0")
            self.assertEqual(
                parse_holds[0]["hold_reason"],
                "INVALID_CANONICAL_MAIN_GROUP",
            )
            capacity = pq.read_table(
                output / "capacity-preflight.parquet"
            ).to_pylist()
            self.assertEqual(len(capacity), 1)
            self.assertEqual(capacity[0]["estimated_pair_membership_count"], 3)
            self.assertEqual(
                capacity[0]["estimated_grant_pair_membership_count"], 2
            )
            self.assertEqual(capacity[0]["max_subclasses_per_application"], 2)
            self.assertEqual(capacity[0]["capacity_status"], "PASS")

    def test_refuses_to_overwrite_any_existing_output(self):
        screen, gates = _load_modules()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            ipc_path = root / "ipc.parquet"
            output = root / "results"
            output.mkdir()
            (output / "pair-stats.parquet").write_bytes(b"occupied")
            pq.write_table(pa.table({"patent_id": []}), grants_path)
            pq.write_table(pa.table({"patent_id": [], "ipc_main_group": []}), ipc_path)

            with self.assertRaisesRegex(FileExistsError, "overwrite"):
                screen.run_ipc4_screen(
                    canonical_grants_path=grants_path,
                    patent_ipc_path=ipc_path,
                    output_root=output,
                    thresholds=gates.IPC4Thresholds(),
                )

    def test_retains_numbered_b_and_c_grant_kinds_from_the_bound_universe(self):
        screen, gates = _load_modules()
        grants = [
            {
                **_grant(
                    "CN700000001B1",
                    "CN202010000001.0",
                    date(2020, 1, 1),
                    date(2022, 1, 1),
                    "Numbered B origin",
                ),
                "wipo_kind": "B1",
            },
            {
                **_grant(
                    "CN700000002B2",
                    "CN202110000002.0",
                    date(2021, 1, 1),
                    date(2023, 1, 1),
                    "Numbered B follow on",
                ),
                "wipo_kind": "B2",
            },
        ]
        ipc_rows = [
            _ipc(str(row["patent_id"]), ipc)
            for row in grants
            for ipc in ("G06N3", "G06V10")
        ]
        thresholds = gates.IPC4Thresholds(
            min_component_prior_years=0,
            min_component_prior_applications=0,
            tier_a_total=2,
            tier_a_follow_on=1,
            tier_a_recent=2,
            tier_b_total=2,
            tier_b_follow_on=1,
            tier_b_recent=2,
            watchlist_total=1,
            watchlist_follow_on=1,
            watchlist_recent=1,
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            ipc_path = root / "ipc.parquet"
            output = root / "results"
            pq.write_table(pa.Table.from_pylist(grants), grants_path)
            pq.write_table(pa.Table.from_pylist(ipc_rows), ipc_path)

            result = screen.run_ipc4_screen(
                canonical_grants_path=grants_path,
                patent_ipc_path=ipc_path,
                output_root=output,
                thresholds=thresholds,
            )

            self.assertEqual(result.pair_count, 1)
            self.assertEqual(result.pair_membership_count, 2)
            self.assertEqual(result.candidate_a_count, 1)
            stats = pq.read_table(output / "pair-stats.parquet").to_pylist()
            self.assertEqual(stats[0]["code_a_prior_application_count"], 0)
            self.assertEqual(stats[0]["code_b_prior_application_count"], 0)

    def test_missing_full_ipc_role_columns_fail_closed(self):
        screen, gates = _load_modules()
        grant = _grant(
            "CN800000001B",
            "CN202010000001.0",
            date(2020, 1, 1),
            date(2022, 1, 1),
            "Missing role contract",
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            ipc_path = root / "ipc.parquet"
            pq.write_table(pa.Table.from_pylist([grant]), grants_path)
            pq.write_table(
                pa.Table.from_pylist(
                    [{"patent_id": grant["patent_id"], "ipc_main_group": "G06N3"}]
                ),
                ipc_path,
            )

            with self.assertRaisesRegex(ValueError, "has_additional|role"):
                screen.run_ipc4_screen(
                    canonical_grants_path=grants_path,
                    patent_ipc_path=ipc_path,
                    output_root=root / "results",
                    thresholds=gates.IPC4Thresholds(),
                )

    def test_non_null_full_ipc_role_evidence_fails_closed(self):
        screen, gates = _load_modules()
        grant = _grant(
            "CN810000001B",
            "CN202010000001.0",
            date(2020, 1, 1),
            date(2022, 1, 1),
            "Unexpected role evidence",
        )
        ipc_row = _ipc(str(grant["patent_id"]), "G06N3")
        ipc_row["has_inventive"] = True
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            ipc_path = root / "ipc.parquet"
            pq.write_table(pa.Table.from_pylist([grant]), grants_path)
            pq.write_table(pa.Table.from_pylist([ipc_row]), ipc_path)

            with self.assertRaisesRegex(ValueError, "non-null values"):
                screen.run_ipc4_screen(
                    canonical_grants_path=grants_path,
                    patent_ipc_path=ipc_path,
                    output_root=root / "results",
                    thresholds=gates.IPC4Thresholds(),
                )

    def test_reports_missing_grant_ipc_coverage_without_dropping_the_pair(self):
        screen, gates = _load_modules()
        grants = [
            _grant(
                "CN900000001B",
                "CN202010000001.0",
                date(2020, 1, 1),
                date(2022, 1, 1),
                "Pair-supporting grant",
            ),
            _grant(
                "CN900000002C",
                "CN202010000001.0",
                date(2020, 1, 1),
                date(2023, 1, 1),
                "Grant with missing IPC coverage",
            ),
        ]
        ipc_rows = [
            _ipc("CN900000001B", "G06N3"),
            _ipc("CN900000001B", "G06V10"),
        ]
        thresholds = gates.IPC4Thresholds(
            min_component_prior_years=0,
            min_component_prior_applications=0,
            tier_a_total=1,
            tier_a_follow_on=0,
            tier_a_recent=1,
            tier_b_total=1,
            tier_b_follow_on=0,
            tier_b_recent=1,
            watchlist_total=1,
            watchlist_follow_on=0,
            watchlist_recent=1,
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            ipc_path = root / "ipc.parquet"
            output = root / "results"
            pq.write_table(pa.Table.from_pylist(grants), grants_path)
            pq.write_table(pa.Table.from_pylist(ipc_rows), ipc_path)

            result = screen.run_ipc4_screen(
                canonical_grants_path=grants_path,
                patent_ipc_path=ipc_path,
                output_root=output,
                thresholds=thresholds,
            )

            self.assertEqual(result.pair_count, 1)
            self.assertEqual(result.pair_membership_count, 1)
            if not hasattr(result, "coverage_limit_application_count"):
                self.fail("grant-level IPC coverage limitation count is missing")
            self.assertEqual(result.coverage_limit_application_count, 1)
            rows = pq.read_table(output / "application-holds.parquet").to_pylist()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["disposition"], "IPC_COVERAGE_LIMIT")
            self.assertIn(
                "RETAINED_GRANT_WITHOUT_VALID_IPC_SUBCLASS",
                rows[0]["hold_reasons"],
            )

    def test_capacity_preflight_blocks_high_cardinality_before_pair_materialization(self):
        screen, gates = _load_modules()
        signature = inspect.signature(screen.run_ipc4_screen)
        for parameter in (
            "max_subclasses_per_application",
            "max_estimated_pair_memberships",
        ):
            if parameter not in signature.parameters:
                self.fail(f"capacity parameter is missing: {parameter}")
        grant = _grant(
            "CN910000001B",
            "CN202010000001.0",
            date(2020, 1, 1),
            date(2022, 1, 1),
            "High-cardinality capacity fixture",
        )
        ipc_rows = [
            _ipc(grant["patent_id"], value)
            for value in (
                "A01B1",
                "B01C1",
                "C01D1",
                "D01E1",
                "E01F1",
                "F01G1",
            )
        ]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            ipc_path = root / "ipc.parquet"
            output = root / "results"
            pq.write_table(pa.Table.from_pylist([grant]), grants_path)
            pq.write_table(pa.Table.from_pylist(ipc_rows), ipc_path)

            with self.assertRaisesRegex(ValueError, "capacity preflight"):
                screen.run_ipc4_screen(
                    canonical_grants_path=grants_path,
                    patent_ipc_path=ipc_path,
                    output_root=output,
                    thresholds=gates.IPC4Thresholds(),
                    max_subclasses_per_application=5,
                    max_estimated_pair_memberships=10,
                )

            self.assertFalse(
                any((output / name).exists() for name in screen.OUTPUT_FILES)
            )

    def test_capacity_preflight_bounds_repeated_grant_level_pairs(self):
        screen, gates = _load_modules()
        signature = inspect.signature(screen.run_ipc4_screen)
        parameter = "max_estimated_grant_pair_memberships"
        if parameter not in signature.parameters:
            self.fail(f"capacity parameter is missing: {parameter}")
        grants = [
            _grant(
                f"CN92000000{index}B",
                "CN202010000001.0",
                date(2020, 1, 1),
                date(2022, index, 1),
                f"Repeated grant pair {index}",
            )
            for index in (1, 2, 3)
        ]
        ipc_rows = [
            _ipc(str(grant["patent_id"]), ipc)
            for grant in grants
            for ipc in ("G06N3", "G06V10")
        ]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            grants_path = root / "grants.parquet"
            ipc_path = root / "ipc.parquet"
            output = root / "results"
            pq.write_table(pa.Table.from_pylist(grants), grants_path)
            pq.write_table(pa.Table.from_pylist(ipc_rows), ipc_path)

            with self.assertRaisesRegex(ValueError, "capacity preflight"):
                screen.run_ipc4_screen(
                    canonical_grants_path=grants_path,
                    patent_ipc_path=ipc_path,
                    output_root=output,
                    thresholds=gates.IPC4Thresholds(),
                    max_subclasses_per_application=64,
                    max_estimated_pair_memberships=10,
                    max_estimated_grant_pair_memberships=2,
                )

            self.assertFalse(
                any((output / name).exists() for name in screen.OUTPUT_FILES)
            )


if __name__ == "__main__":
    unittest.main()
