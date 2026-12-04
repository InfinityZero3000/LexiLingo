# Stash recovery, 4 December 2026

This change recovers missing cache/book behavior from stash `88579b7922f01380cedf4d8a583002fff17e4fcb` onto `fc15b6f22792996b28696417ac102b1a6c7cf489`. It does not replay the old checkout. Current transactional XP, account/session guards, floating notices, paginated book reader, server-graded quizzes, UI and theme choices are retained.

## Preservation and comparison

Before editing, both stashes and all archive tags were saved in a private local Git bundle (`.git/recovery-20261204/preserved-work.bundle` in the main repository). `git bundle verify` confirmed a complete, self-contained history. Recovery tags remain local; neither the bundle nor raw backup history is pushed in this PR. The owner's checkout and the two stashes remain unchanged.

The CSV inventories account for all saved paths, including the third parent of each stash:

- [29 November: 56 tracked + 11 untracked paths](stash-recovery-20261129.csv).
- [27 November: 127 tracked + 160 untracked paths](stash-recovery-20261127.csv).

Each row records the base/saved/dev Git blob IDs, baseline comparison, decision and reason. An already-integrated change is not replayed just because squash merging changed commit IDs. For files containing several concerns, the recovered behavior is identified explicitly while current reward, quiz and reader behavior is retained. Conflicts are evidence to inspect, not proof of missing functionality.

Seven of the eight previously absent 29 November files are recovered/adapted. The remaining `leaderboard_layout_test.dart` describes the replaced panel hierarchy and reserved old podium frame; restoring that test would impose the old UI. It is intentionally left in the preserved stash. Old default-light theme and welcome/course/leaderboard layout changes are likewise not reinstated.

The 27 November Groq credential management, admin bootstrap/authorization cleanup and gateway E2E bundles require their own design/security review. They are inventoried and preserved, not silently discarded or partially enabled here. Captured screenshots, package caches and local agent tooling are excluded from product recovery.

## Recovered behavior

- Backend fallback uses LRU/TTL and serialized payload limits: 512 entries, 16 MiB total, 1 MiB per entry. Location state has its own 1,024-entry/1 MiB bucket. A lifecycle-owned minute sweep expires unread entries and is cancelled/awaited at shutdown.
- Redis reads/writes supersede outage copies. A recovery followed by another outage cannot revive an earlier stale account value. Stored objects do not share mutable state with callers.
- Flutter public API RAM cache is limited to 256 entries/8 MiB and encrypted cache to 128 entries/4 MiB. Generation checks prevent an invalidated asynchronous result from repopulating caches; lifecycle resume prunes and memory pressure clears retained data.
- Book text is cached for 30 minutes, up to three books/4 MiB, with concurrent opens coalesced. Client requests time out after 25 seconds; the backend imposes one 15-second deadline across primary and mirror fetches and returns 504 without caching failures. Reader load/reset races and original author capitalization are covered by regression tests.
- Explicit offline-cache clearing also releases book text RAM. The local Compose Redis ceiling is restored to 160 MiB inside its 256 MiB container; production Compose/env are unchanged.

## RQ6 runner

Use the tracked script from `ai-service`; no deleted worktree or machine-specific interpreter path is required:

```sh
python scripts/run_concept_card_eval.py --run-dir /absolute/private/rq6-run
```

The default is a dry-run: validate artifacts and summarize the checkpoint without provider calls or writes. `--cards-file` and `--kg-snapshot` override the paths within the run directory. `--report-only` writes `eval_cards/report.offline.json`, leaving the saved report/checkpoint intact. Generation requires explicit `--write`; existing checkpoints additionally require `--resume`. The benchmark retains seed 42, target at least 200 servable samples and a positive explicit/default token budget (550,000 by default). Neither a failure to meet the threshold nor incomplete sampling is a successful RQ6 result.

Credentials come from process environment; an explicit `--env-file` only fills absent provider settings. Process-configured singular keys take precedence over file-provided plural keys. Within one source, `GROQ_API_KEYS` takes precedence over `GROQ_API_KEY`. Empty/duplicate configured entries fail preflight; key values are not logged or put in reports. Do not copy production keys into the repository or artifacts.

Store isolation must be established before imports initialize settings. Execution uses a temporary KG copy, disabled/loopback stores and an injected local-card fetcher; it does not open MongoDB in snapshot mode. The verified snapshot content version is passed as evaluation context rather than globally monkeypatching KG versions. Card IDs/policy/KG fingerprint and checkpoint/sample identity must agree before any provider request. Interruptions/errors preserve finished rows.

`--start-at` accepts a timezone-aware ISO timestamp. Optional `--keep-awake` monitors the Python PID on macOS; its process cannot replace/mask the evaluator's exit status. Exit codes: 0 successful dry-run/completed evaluation, 1 runtime failure, 2 controlled preflight rejection, 3 incomplete sample count, 130 interrupted.

### Existing checkpoint needs compatible inputs before resuming

The old private artifact set is preserved: 245 checkpoint rows, 109 evaluated samples, wins/losses/ties 32/30/47, minimum 200, `rq6_pass=false`. The copied KG sidecar hashes to `kg_content_v01c3c772a007115b`, while its approved cards declare `kg_content_vdbb6f80286088c69`. The old scratch runner forced the latter version. The new runner correctly rejects the mismatch. Obtain a verified matching snapshot or establish a separate valid run; do not relabel old cards/checkpoints or mix protocols to bypass preflight.

This PR does not run the scheduled benchmark, consume Groq quota, enable concept cards, rotate credentials or change production settings.

## Production key inspection

A read-only inspection of the existing AI container/monitoring endpoint found 34 configured distinct Groq keys, no empty/duplicate entries and 34 slots marked available by the app limiter. Backend/AI were healthy on image `sha-fc15b6f2`. No key value was printed or copied, and no generation request was sent. Available limiter slots do not prove provider acceptance or remaining organization-wide quota. Production key presence does not make the old runner's empty local env a valid credential source.

## Validation and delivery

Local validation:

- Backend cache/proxy/API-cache/TTS: 36 passed; account freshness/reward/book integration on dedicated PostgreSQL: 85 passed.
- Flutter RAM/lifecycle/all books: 230 passed. After independent additions, book repository/provider subset: 24 passed; Chrome account/cache subset: 11 passed. These subsets overlap the larger suite and are not an additive total.
- Flutter analyzer: all 12 changed/recovered files clean, and all three independently edited test files clean. Full `lib test` analysis reports the same 15 diagnostics on untouched files as the owner's baseline; no unrelated lint cleanup is included.
- RQ6 runner/evaluator/card builder: 63 passed offline. Security reviewer independently reran five fresh-process/redaction cases; no blocking findings remain.
- Local Compose validates (only existing obsolete-version/missing optional Gemini warnings). Changed-file secret scans and whitespace checks are clean.
- Actual preserved RQ6 artifacts are rejected with exit 2 for the documented KG/card mismatch. No original artifact was changed.

Tests use isolated settings and a temporary PostgreSQL test database, not deployment env files or production data. Offline runner tests must also exercise a fresh subprocess so import-time settings cannot escape store isolation. Snapshot/card/checkpoint mismatch must fail without changing the original artifacts.

Changes are committed by behavior (backend RAM, Flutter RAM, books, runner, recovery record), pushed to a recovery branch and proposed to `dev`. The PR is not merged here: `dev` merges deploy production. Both stashes/archive refs stay available until the owner accepts the recovery. No unrelated onboarding/admin feature is enabled by this work.
