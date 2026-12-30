"""Did a CI run fail only because GitHub had no macOS machine for the iOS job?

Reads the run's jobs (the GitHub API's JSON) on stdin; exit 0 means a rerun of the failed jobs is due.
"""

import json
import sys

IOS_JOB = "Flutter iOS Boot Test"


def never_started(jobs: list[dict]) -> bool:
    bad = [job for job in jobs if job["conclusion"] not in ("success", "skipped", "neutral")]
    return bool(bad) and all(
        job["name"] == IOS_JOB
        and job["conclusion"] in ("cancelled", "failure")
        and not job.get("runner_id")
        and not job.get("steps")
        for job in bad
    )


if __name__ == "__main__":
    sys.exit(0 if never_started(json.load(sys.stdin)["jobs"]) else 1)
