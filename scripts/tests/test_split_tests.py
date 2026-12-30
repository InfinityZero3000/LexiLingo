"""CI test sharding: every file in exactly one shard, the same way every time."""

import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))

import split_tests  # noqa: E402

WEIGHTS = json.loads(split_tests.WEIGHTS.read_text())


def on_disk(suite: str) -> list[str]:
    service, tests, pattern = split_tests.SUITES[suite]
    found = []
    for folder, _, names in os.walk(ROOT / service / tests):
        for name in fnmatch.filter(names, pattern):
            found.append(os.path.relpath(os.path.join(folder, name), ROOT / service))
    return sorted(set(found) - split_tests.EXCLUDED[suite])


class ImagesJobTests(unittest.TestCase):
    def test_a_skipped_optional_build_does_not_skip_the_images(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
        job = re.search(r"^  images:\n(.*?)^    runs-on:", workflow, re.M | re.S)
        self.assertIsNotNone(job)
        needs, condition = job.group(1).split("    if:", 1)
        self.assertIn("!cancelled()", condition)
        self.assertNotIn("needs.*", condition)
        for name in re.search(r"needs: \[(.*?)\]", needs).group(1).split(", "):
            self.assertIn(f"needs.{name}.result == 'success'", condition)


class SplitTests(unittest.TestCase):
    def test_every_file_runs_exactly_once(self) -> None:
        for suite in split_tests.SUITES:
            expected = on_disk(suite)
            self.assertTrue(expected)
            for total in range(1, 6):
                with self.subTest(suite=suite, total=total):
                    shards = split_tests.split(split_tests.test_files(suite), WEIGHTS[suite], total)
                    self.assertEqual(sorted(sum(shards, [])), expected)
                    self.assertTrue(all(shards))

    def test_same_files_give_the_same_shards(self) -> None:
        for suite in split_tests.SUITES:
            files = split_tests.test_files(suite)
            for total in range(1, 6):
                self.assertEqual(
                    split_tests.split(files, WEIGHTS[suite], total),
                    split_tests.split(files[::-1], WEIGHTS[suite], total),
                )

    def test_the_command_ci_runs_covers_the_suite_across_processes(self) -> None:
        for suite, total in (("backend", 3), ("flutter", 2)):
            printed = []
            for shard in range(1, total + 1):
                command = [sys.executable, split_tests.__file__, suite]
                command += ["--shard", str(shard), "--total", str(total)]
                printed += subprocess.check_output(command, text=True).split()
            self.assertEqual(sorted(printed), on_disk(suite))

    def test_a_new_file_is_picked_up(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            nested = Path(temp) / "backend-service" / "tests" / "new_area"
            nested.mkdir(parents=True)
            (nested / "test_brand_new.py").touch()
            (nested / "helpers.py").touch()
            files = split_tests.test_files("backend", Path(temp))
            self.assertEqual(files, ["tests/new_area/test_brand_new.py"])
            self.assertEqual(sum(split_tests.split(files, WEIGHTS["backend"], 1), []), files)

    def test_an_empty_shard_fails(self) -> None:
        command = [sys.executable, split_tests.__file__, "backend", "--shard", "5000", "--total", "5000"]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_files_left_out_of_the_shards_run_elsewhere_in_ci(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
        for suite, excluded in split_tests.EXCLUDED.items():
            for name in excluded:
                self.assertTrue((ROOT / split_tests.SUITES[suite][0] / name).is_file())
                self.assertRegex(workflow, rf"pytest {re.escape(name)}")


if __name__ == "__main__":
    unittest.main()
