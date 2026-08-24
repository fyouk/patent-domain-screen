import unittest
from pathlib import Path

import recency_test_bootstrap  # noqa: F401
from recency_domain.config import (
    load_and_validate_config,
    validate_spec_lock,
)

PROJECT_ROOT = Path(__file__).resolve().parents[4]


class FrozenConfigTests(unittest.TestCase):
    def test_spec_lock_binds_config_and_method_before_candidate_queries(self):
        self.assertEqual(
            validate_spec_lock(
                config_path=PROJECT_ROOT / "config/screening-recency-v0.2.toml",
                method_path=PROJECT_ROOT
                / "04-experiment/variants/recency-v0.2/METHOD.md",
                lock_path=PROJECT_ROOT / "config/screening-recency-v0.2.lock.json",
            ),
            [],
        )

    def test_frozen_recency_boundaries_and_non_weighted_order(self):
        config = load_and_validate_config(
            PROJECT_ROOT / "config/screening-recency-v0.2.toml"
        )

        self.assertEqual(config.snapshot_date.isoformat(), "2024-12-31")
        self.assertEqual(config.origin_start.isoformat(), "2020-01-01")
        self.assertEqual(config.origin_end, config.snapshot_date)
        self.assertEqual(config.recent_grant_start.isoformat(), "2023-01-01")
        self.assertEqual(config.primary_scale, 30)
        self.assertEqual(config.retention_scale, 20)
        self.assertEqual(config.min_follow_on, 20)
        self.assertEqual(config.primary_citation_window_years, 1)
        self.assertEqual(config.sensitivity_citation_window_years, (2, 3))
        self.assertEqual(config.primary_order, "origin_date_desc")


if __name__ == "__main__":
    unittest.main()
