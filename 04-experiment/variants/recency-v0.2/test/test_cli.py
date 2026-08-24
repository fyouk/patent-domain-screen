import json
import subprocess
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]
MAIN = PROJECT_ROOT / "04-experiment/variants/recency-v0.2/code/main.py"


class RecencyCliTests(unittest.TestCase):
    def test_help_exposes_grant_clock_and_citation_stages(self):
        completed = subprocess.run(
            [sys.executable, str(MAIN), "--help"],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
            env={"PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for command in (
            "validate-raw-sources",
            "validate-ipc-detail",
            "build-grant-clock",
            "validate-grant-clock",
            "build-citation",
            "validate-citation",
            "build-assessment",
            "validate-assessment",
            "validate-all",
            "publish-release",
            "validate-release",
        ):
            self.assertIn(command, completed.stdout)

    def test_freeze_check_fails_closed_without_sealed_baseline(self):
        completed = subprocess.run(
            [sys.executable, str(MAIN), "freeze-check"],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
            env={"PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(completed.returncode, 1, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["status"], "FAIL")
        self.assertIn(
            "SEALED_BASELINE_FILE_MISSING:04-experiment/output/pilot-v0.1/run-manifest.json",
            payload["issues"],
        )
        self.assertEqual(payload["spec_version"], "recency-v0.2")
        self.assertEqual(payload["stage"], "freeze-check")


if __name__ == "__main__":
    unittest.main()
