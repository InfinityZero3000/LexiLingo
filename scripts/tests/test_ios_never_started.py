"""Only a missing macOS machine earns an automatic rerun, never a real failure."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))

from ios_never_started import IOS_JOB, never_started  # noqa: E402

PASSED = {"name": "Backend Tests", "conclusion": "success", "runner_id": 7, "steps": [{}]}
# As GitHub reported it for "The job was not acquired by Runner of type hosted".
NO_MACHINE = {"name": IOS_JOB, "conclusion": "cancelled", "runner_id": 0, "runner_name": "", "steps": []}


class NeverStartedTests(unittest.TestCase):
    def test_no_machine_is_retried(self) -> None:
        self.assertTrue(never_started([PASSED, NO_MACHINE]))

    def test_a_job_that_ran_is_not_retried(self) -> None:
        self.assertFalse(never_started([PASSED, {**NO_MACHINE, "conclusion": "failure", "runner_id": 9, "steps": [{}]}]))

    def test_another_failure_is_not_retried(self) -> None:
        self.assertFalse(never_started([{**PASSED, "conclusion": "failure"}, NO_MACHINE]))

    def test_a_green_run_is_not_retried(self) -> None:
        self.assertFalse(never_started([PASSED]))

    def test_the_job_name_is_the_one_in_ci(self) -> None:
        self.assertIn(f"name: {IOS_JOB}\n", (ROOT / ".github" / "workflows" / "ci.yml").read_text())


if __name__ == "__main__":
    unittest.main()
