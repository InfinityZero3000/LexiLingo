# Realistic load suite

Replaces `backend-service/tests/load/locustfile_mixed_learning.py` for capacity work: it sends what the web app
really sends, not one or two requests per action.

| Cohort | Weight | What it does |
|---|---|---|
| `BrowseUser` | 45 | cold start (`/devices`, `/users/me`, bootstrap fan-out, Home x2), then Home, roadmap, profile with human think time |
| `LessonUser` | 35 | roadmap → lesson → up to 10 answers (correct at `LOAD_CORRECT_RATE`, default 0.7) → complete → the app's progress refresh fan-out |
| `ChatUser` | 15 | `POST /api/v1/lexi/stream` (SSE); reports time to the first `chunk` as `chat first chunk` |
| voice | – | not generated yet (WS `/voice/stream`); do not read results as covering voice |

`flutter_trace.py` holds the request chains with the app's own duplicates (weekly x3, level-full x2-3, streak x2-3).
Refresh it from a browser HAR when the app's fan-out changes.

## Run

```bash
python -m scripts.generate_perf_identities --count 100 --output <secure>/tokens.jsonl   # in the backend container
PSQL='docker exec -i lexilingo-postgres psql -U lexilingo -d lexilingo' load/export_answers.sh > <secure>/answers.json
LOAD_RUN_ID=run1 locust -f load/locustfile.py --headless -u 100 -r 2 -t 30m --host https://<target> \
  --tokens-file <secure>/tokens.jsonl --answers-file <secure>/answers.json --csv out/run1
python load/report.py out/run1_stats.csv --markdown out/run1.md        # exit 1 on any SLO breach
```

Token and answer files are secrets (the answers are an answer key): mode 600, never in the repo.
`X-Request-ID` is `perf-<run>-<user>-<n>`; join it with the gateway log's `trace_id` and backend logs.

## Safety and honesty

- **Abort guard**: the run quits (exit code 3) when more than 5% of requests fail for two minutes
  (`LOAD_ABORT_ERROR_SHARE`, `LOAD_ABORT_WINDOW_S`). 429s are reported as failures under their own names, never hidden.
- **Integrity checks** run inside the flows: `/users/me` must return the token's own id, `total_xp` never goes down
  across a lesson, and a replayed `complete` must not change `total_xp`. Any violation fails the report outright.
- **Not a prod sizing tool by itself**: one generator machine has one IP and shares the limiter and the network path
  with its own bandwidth. Several generators, or staging, are needed for numbers to mean capacity.
- Without `--answers-file` answers are guesses (~25% correct), which exhausts lives and shortens lessons.

SLOs (`report.py`): error share ≤ 1%, read p95 ≤ 1500 ms, write p95 ≤ 2500 ms, chat first chunk p95 ≤ 4000 ms.
They are proposals until the owner agrees different ones.

Tests: `pytest load/tests`.

## Production runs hold the auto-deploy lock

`run_prod_window.sh` holds `/var/lib/lexilingo/auto-deploy/lock` for the length of the run plus 15 minutes
(it expires on its own and is released at the end). `auto-deploy.sh` takes that lock with `flock -n` and
skips while it is held, so no deploy recreates containers mid-run. On 2026-12-06 one did: the 502s of a
200-VU run were that deploy, not capacity. The script aborts (exit 15) if a deploy already holds the lock.
It also streams server CPU, memory, swap and DB connections to `<out>/server.txt` (`sample_prod.sh`) and
stops the load if available memory drops below 200 MiB.
