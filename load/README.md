# Realistic load suite

Replaces `backend-service/tests/load/locustfile_mixed_learning.py` for capacity work: it sends what the web app
really sends, not one or two requests per action.

| Cohort | Weight | What it does |
|---|---|---|
| `BrowseUser` | 45 | cold start (`/devices`, `/users/me`, bootstrap fan-out, Home x2), then Home, roadmap, profile + rewards tabs, library tab + product events, with human think time |
| `LessonUser` | 35 | roadmap → lesson → up to 10 answers (correct at `LOAD_CORRECT_RATE`, default 0.7) → complete → the app's progress refresh fan-out |
| `ChatUser` | 15 | `POST /api/v1/lexi/stream` (SSE); reports time to the first `chunk` as `chat first chunk` |
| voice | – | not generated yet (WS `/voice/stream`); do not read results as covering voice |

`flutter_trace.py` holds the request chains. `LOAD_TRACE=current` (default) is the app since `/users/me/bootstrap`; `LOAD_TRACE=legacy` is
the trace of the runs up to 2026-12-12, with every read sent separately too (weekly x3, level-full x2-3, streak x2-3). Compare a run only with runs of the same trace.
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


## Is it the real app's traffic? (checked 2026-12-11)

Route mix measured from the gateway log (69,595 requests, 164 client IPs, 2026-12-06..11, load runs excluded). Before this
change the suite covered about 61% of that traffic by count and sent nothing to `/recommendations`, the profile/rewards
tabs, the library tab or `/analytics/events`. They are in `flutter_trace.py` now; each path is one the app really sent.

**Left out on purpose, so do not read a run as covering it:**

| Not generated | Why |
|---|---|
| `POST /tts/synthesize`, STT, voice WebSocket | CPU-heavy Piper/Whisper on the same 3 vCPUs; needs its own run |
| `POST /auth/login`, `/auth/google`, `/auth/refresh` | tokens are minted, so bcrypt and Google verification are never exercised |
| `POST /entitlements/sync` | calls RevenueCat, an external service |
| `POST /lexi/suggest-replies`, `/chat/completions` | spend LLM quota; `/lexi/stream` already does |

**Chat spends real LLM quota** (Groq tokens per day, shared with real learners). `LOAD_CHAT_WEIGHT=0` turns it off, a
lower number turns it down; the default 15 matches the real share (about 1.5% of requests).

## Pace and several client IPs

- `LOAD_THINK_SCALE` multiplies every human pause: `1` is the measured pace, `0.5` is twice as busy.
- `LOAD_EGRESS="direct,direct,socks5h://127.0.0.1:40000"` pins learners to those paths in turn. Real users are one IP
  each, so one generator IP makes the gateway's per-IP limits the first thing to break (2026-12-11: 448 refusals by
  `limit_conn conn_per_ip`, all from one address). WARP gives a second address on a Mac without touching the system
  route: `warp-cli mode proxy && warp-cli connect`, and `warp-cli disconnect && warp-cli mode doh` afterwards.
  `pip install -r load/requirements.txt` for the SOCKS support.
- The script prints each path's public IP and aborts if two paths share one. `gateway_by_ip.md` in the run folder is the
  gateway's own count per client IP, with 429s and gateway-refused 503s separated from 5xx the app returned.
- `LOAD_ALLOWLIST=1` exempts the generator's own address from the per-IP limits for the run (see the script header). It
  exempts only the `direct` path, never an address reached through a proxy (a WARP address is shared with strangers).

## A run is invalid when the generator stalled

On 2026-12-11 the Mac went to sleep mid-run (`caffeinate -i` does not stop maintenance sleep): Locust froze for minutes,
the stages overran three times and the wake-up burst showed as 503s. The script now uses `caffeinate -dimsu`, and the
abort guard exits with code 4 when its own 10 s loop is late by more than `LOAD_STALL_TOLERANCE_S` (30).
