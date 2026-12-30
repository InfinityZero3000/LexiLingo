# Capacity

What production can hold today, what is not known, what watches it, and when to grow. Numbers are measured, not
estimated, and say where they come from.

## Host budget

| Resource | Value | Note |
|---|---|---|
| VPS | 4 vCPU, 7.7 GB RAM, 8 GB swap (3.3 GB in use on 2026-12-06) | shared with other projects (`MULTI_PROJECT_VPS.md`) |
| LXD container `lexilingo` | `limits.cpu=3`, `limits.memory=5GB` (4 GB until 2026-12-16; set on the instance, so `lxc config unset lexilingo limits.memory` returns to the profile), root disk quota 40 GiB (btrfs; 30 GiB until 2026-12-06) | `df` shows the storage pool size (44 GiB loop device), **not** the 30 GiB quota |
| Compose memory limits | 7.9 GiB summed (ai 2 G, two backends 1 G each, redis 768 M, postgres/mongo/prometheus/grafana/both workers 512 M, gateway 128 M) | more than the container's 5 GB: the limits only hold while services stay far under them (about 1.6 GB used at idle), and swap absorbs the rest |
| Compose memory reservations | ai 512 M, each backend 256 M, postgres 128 M (2026-12-25) | soft floors below measured use (ai ~640 MiB, each backend 150-200 MiB, postgres ~100 MiB on 2026-12-27): the kernel reclaims from unreserved containers first under host pressure; they never cap anything |
| Container logs | every service `json-file`, 5 x 10 MB (`x-logging` anchor in `docker-compose.yml`) | mongodb, redis, prometheus and grafana had no cap until 2026-12-25, so their logs grew without bound; mongodb's healthcheck runs every 30 s (was 15 s, each one a `mongosh` process) |
| Postgres | `max_connections=100`, `shared_buffers=128MB` | 15 client connections at idle (2026-12-27) |

### Where the memory goes (measured 2026-12-27)

`docker stats` a few minutes after an AI deploy: ai-service 641 MiB, the two backends 195 and 144 MiB (one worker each),
Celery worker and beat 182 MiB, mongodb 161 MiB, postgres 100 MiB, grafana 77 MiB, prometheus 47 MiB, redis 9 MiB.

It is a fixed baseline, not a per-learner cost: in-process caches are size-capped. ai-service grows with the
knowledge graph (18,694 concepts), whose vectors are cached in `ai-service/data/cache/`. A new encoder or edited
concepts re-encode the catalogue once (about 3 minutes).

MiniLM runs on ONNX Runtime since 2026-12-27. Resident memory of the ai-service process, shortly after a start:

| Build | Memory | Peak |
|---|---|---|
| PyTorch | 882-988 MB | 901-1039 MB |
| ONNX, runs of 32 texts, start that encoded the catalogue | 1236 MB | 1259 MB |
| ONNX, at most 1024 tokens per run, catalogue vectors cached | 682 MB | 713 MB |

ONNX Runtime keeps the memory of its largest run for the life of the process, so `MAX_RUN_TOKENS` in
`onnx_encoder.py` sets the ceiling. The last two rows differ in the cache as well as the run size; a start that encodes
the catalogue with the small runs was measured only on a Mac (440 MB for the encoder alone, against 906 MB).
`MALLOC_ARENA_MAX=2` was tried with PyTorch and changed nothing.

### Where the disk goes (measured 2026-12-27)

`df` in the container: 25 of 44 GB used, of which `du` showed 13 GB of live files after the cleanup below (18 GB
before). The rest was the weekly LXD snapshot: it pins every image deleted since it was taken, 14 GB after three days
of deploys. Since 2026-12-30 there is one a day (20:00 UTC, 03:00 in Vietnam), kept one day, so never more than two.
Deleting the old one took `df` in the container from 26 to 16 GB, but gave the VPS only 5 to 7 GB: the pool is a sparse
file, so read the gain from `du` of `disks/default.img` on the VPS. It shrinks by itself within a few minutes; a
`btrfs balance` afterwards made it 2 GB larger, not smaller.
A snapshot undoes a broken container, it is not a backup: the hourly dumps are.

- 19 unused volumes left by backup checks and 5 old VS Code servers were deleted. `verify-backup.sh` no longer leaves
  volumes, and capacity-watch reports unused ones.
- The ai-service image went from 3.4 GB to 1.98 GB without PyTorch. Two versions stay on disk for rollback.
- Learner data is small: Postgres holds about 50 MB.

## Load results at 300 learners (2026-12-28, against prod)

Two 10-minute runs (200, 250, then 300 learners; 5% chat) from one Mac in Vietnam, two backend containers with one worker
each, container limited to 3 CPUs. `legacy` replays the requests of the app of 2026-12-12, `current` those of today's app.

| | 12/12, legacy | 28/12, legacy | 28/12, current |
|---|---|---|---|
| Requests / failed | 47,662 / 15 | 46,991 / 0 | 36,750 / 0 |
| p50 / p95 / p99 ms, whole run, from Vietnam | 530 / 3400 / 8700 | 460 / 3500 / 9200 | 390 / 3000 / 8100 |
| Server time p50 / p95 ms, first 2 min (200 app opens in 10 s) | not kept | 186 / 9154 | 107 / 4791 |
| Server time p50 / p95 ms, steady at 300 | not kept | 128 / 784 | 76 / 449 |
| First `/users/me/bootstrap`, p50 / p95 ms, from Vietnam | 6700 / 16000 | 9300 / 19000 | 6700 / 15000 |
| CPU at 300 (of 300%), CPU ms per request | 254%, 29.3 | 228%, 26.7 | 209%, 30.4 |

- **At a steady 300 learners the server is fast** and has about a third of its CPU left.
- **The limit is many people opening the app at once.** 200 opens in 10 seconds queue for CPU on two workers, and that
  part alone sets the p95 of the whole run. Real opens are spread out; a push sent to everyone at once is the case to avoid.
- Today's app sends fewer, larger requests, so compare CPU at 300 learners, not CPU per request, between the two traces.
- All 370 chat turns of the two runs were stored once, in order. The Mac was busy with other work for part of both
  runs, so client times are upper bounds; server times come from the gateway log.

## Load results (2026-12-04, against prod)

One generator (a Mac in Vietnam to OVH), `load/locustfile.py`. Read from `~/.lexilingo-load/out/*_stats.csv`, row `Aggregated`.

| Run | Requests | Failed | req/s | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|---|---|
| ramp 25 users | 781 | 6.9% | 4.4 | 410 | 1400 | 4100 |
| ramp 50 | 1545 | 6.7% | 8.6 | 410 | 1300 | 2300 |
| ramp 100 | 3045 | 6.2% | 17.0 | 480 | 1400 | 2500 |
| ramp 150 | 4559 | 6.4% | 25.4 | 460 | 1200 | 2100 |
| ramp 200 | 6027 | 15.9% | 33.5 | 480 | 1300 | 2400 |
| hold 200 (10 min) | 20129 | 7.3% | 33.6 | 560 | 1500 | 2400 |
| hold2w (second 200-user hold) | 20429 | 7.4% | 34.3 | 490 | 1100 | 1800 |

How to read them:

- **The steady 6-7% failure is a test artefact.** It is HTTP 409 on `POST /attempt/answer` (`OUT_OF_HEARTS`): these
  runs had no `--answers-file`, so guessed answers ran the lives out. It is not a server limit.
- **15.9% at 200 users is the per-IP limiter.** `ramp200` failures are mostly `429 rate limited` on every route; one
  generator is one IP. Several generators, or staging, are needed to get past it.
- **hold 200 had two real server errors** (2x HTTP 502 in 20129 requests).
- **p95 includes the network.** A client in Vietnam adds the VN to OVH round trip to every request, so about 400 ms
  p50 is mostly the path, not the app. p95 and p99 stayed flat from 25 to 200 users (1.1-1.5 s), which says the
  backend was not the bottleneck at 34 req/s. The SLO in `load/README.md` is read p95 <= 1500 ms, write p95 <= 2500 ms,
  error share <= 1%, chat first chunk p95 <= 4000 ms.

Not known: capacity above 300 concurrent users; voice (STT/TTS) under load; heavy chat (the ai-service and the Groq
quota decide it, see CLAUDE.md).

## Connection pool math

Per backend worker the pool is 15 + 5 overflow (`effective_pool_size`, `effective_max_overflow`), so

    backend containers x UVICORN_WORKERS x 20 <= 100 - (worker pools + admin/psql sessions)

Two containers (`backend-service`, `backend-service-b`) with one worker each use at most 40 of 100; idle on 2026-12-27
there were 15 client connections. It was 25 + 10 (70 of 100) until 2026-12-07: the 250-300 VU runs showed postgres at
445-486 MiB of its 512 MiB limit (capacity-watch warned at 90% and 95%) while only 1-2 queries were ever active, the
rest being idle connections at roughly 5-10 MiB each. At 250 VU the peak was 20 sessions `idle in transaction`
across both workers, which 2 x 20 covers; a worker that runs out waits `pool_timeout` (30 s) rather than failing.
More workers need PgBouncer (transaction pooling) or smaller pools first. The worker pool was not measured
here; read the live count with `scripts/capacity-watch.sh --report`.

### Two workers

| Container | Queue | Runs | Pool |
|---|---|---|---|
| `lexilingo-reminder-worker` | `celery` (default) + beat | every short task | one thread; no time limits |
| `lexilingo-long-worker` | `long` | `LONG_TASKS` in `app/core/celery_app.py`: content agent, ranking agent, campaigns | 2 processes; 50 min soft, 55 min hard limit |

A task that can take minutes goes into `LONG_TASKS`. The 55 minutes stay under Redis' one-hour visibility timeout, after
which an unacknowledged task is delivered a second time. `CELERY_LONG_QUEUE_ENABLED` (set in `docker-compose.yml`, off by
default in code) routes them; without the container, turn it off or those jobs wait forever.

### Which queries are slow

`pg_stat_statements` is preloaded. On a new database run `CREATE EXTENSION IF NOT EXISTS pg_stat_statements;` once (a
restored dump already carries it), then:

    SELECT calls, round(mean_exec_time) AS mean_ms, round(total_exec_time) AS total_ms, left(query, 120)
    FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 20;

## Incident 2026-12-05 (about 07:00-07:35 UTC)

Confirmed from the container journal: from 07:02:15 to 07:04 `dockerd` and `rsyslogd` logged about 11,000
`write ... disk quota exceeded` errors, i.e. the 30 GiB LXD root quota was full (the `pre-staging` snapshot was taken
at 07:06, the staging container was being created on the same VPS at the time). `df` inside the container showed
roughly a quarter of the disk free throughout, because the quota is smaller than the loop device. A postgres data
recovery followed (`/var/lib/lexilingo/pg-data-before-recovery-20261205-072345`, directory name 07:23:45). The
reviewer also saw `[Errno 113] No route to host` in the backend and `Temporary failure in name resolution` in the
worker; those container logs no longer exist (the containers have been recreated since), so the link between the
quota error and the network errors is **not confirmed** here.

Rule: **do not create staging (or any other container or snapshot) on the prod VPS without a fresh backup, a fresh
snapshot and a quiet window**, and look at the quota first (`sudo lxc storage info default`, space used vs the quota).

## capacity-watch

`scripts/capacity-watch.sh`, run every 5 minutes inside the `lexilingo` container by
`deploy/systemd/lexilingo-capacity-watch.{service,timer}`. Read-only. Thresholds are env vars.

| Check | Warn | Crit | Notes |
|---|---|---|---|
| Root fs free | < 20% | < 10% | against `min(df total, DISK_QUOTA_GIB)`; the unit sets 40 |
| VPS disk free | < 15% | < 8% | the LXD disk is a sparse file on the VPS disk, so the VPS can fill while the container looks fine; read from `/var/lib/lexilingo/host-disk`, warns when that is over an hour old, skipped when absent |
| Redis evictions | `evicted_keys` went up | | Celery queues live in the same Redis |
| Host swap-in | > 100 pages/s on 2 runs in a row | | `pswpin` from `/proc/vmstat`; not judged for 15 min after an auto-deploy starts (`SWAPIN_DEPLOY_GRACE_SECONDS`) |
| Container memory | >= 90% of its limit | | one check per container, `docker stats` |
| Restarts, OOM | `RestartCount` up, or `OOMKilled` turned true | | event, reported once; a recreated container is not an alert |
| Container health | | stopped, `unhealthy` or missing on 2 runs in a row | containers with a restart policy (`HEALTH_CONSECUTIVE`), plus every name in `scripts/expected-containers.txt`, which a test compares with `docker-compose.yml`: docker lists nothing for a removed container |
| Newest backup set | over 3 h old, or none | | the manifests in `BACKUP_DIR`; catches a stopped timer. A hung dump is stopped after 20 min by the backup unit |
| Error lines in container logs | >= 20 in 5 min on 2 runs in a row | | per container (`LOG_ERRORS_WARN`); healthy ones write 0. Catches a service that stays healthy while failing in a loop: Grafana wrote 26,000 a day from 5 to 29 December 2026 and nothing said so. The gateway logs to files and is not covered |
| Unused volumes | >= 3 | | `docker volume ls --filter dangling=true`; a leaked backup check leaves three, each time a full copy of the databases (1.7 GB by 2026-12-27). Look inside, then `docker volume rm <name>`; never `docker volume prune` |
| Postgres connections | >= 80% of `max_connections` | >= 90% | client backends only |
| Gateway 5xx share | >= 2% | >= 10% | last 5 min of `gateway/nginx/logs/access.log`, only with >= 50 requests |
| API read p95 | > 1500 ms on 2 runs in a row | | same log and window: `GET /api/v1/...` without admin, AI, chat and voice routes; the read SLO of `load/README.md` |
| Backend CPU | >= 70% of one core on 3 runs in a row | | `docker stats`, each backend container (one API process each) |

What `/proc/vmstat` measures: inside the LXD container it is **the host's** counter (lxcfs virtualises `meminfo`,
`swaps` and `cpuinfo` but not `vmstat`; `pswpin` read inside and on the host matched). So swap-in is for the whole
VPS, other projects included; `free` and `/proc/swaps` inside the container are the container's slice. At idle the rate
is about 0 (1 page in 20 s, measured 2026-12-06).

Delivery, on a state change only (ok to warn/crit, and recovery):

1. `logger -p user.crit -t lexilingo-capacity` (recovery is `user.notice`): `journalctl -t lexilingo-capacity`.
2. Marker `/var/lib/lexilingo/capacity-alert.state` lists what is in breach; removed when everything is ok.
3. `ALERT_WEBHOOK_URL` if set (Slack-style `{"text": ...}`, like `backup-alert.sh`).
4. The ops error pipeline, breaches only: one `POST /api/v1/internal/ops/errors:batch` as `service=capacity-watch`,
   `status=503`, route `/capacity/<check>`. It shows in the admin Errors section and is mailed by the existing digest and
   new-5xx alert (see `ERROR_MONITORING.md`; one mail per group per cooldown, so a warn that turns crit inside the
   cooldown is not mailed twice). The call runs inside the backend container and reads the service token from that
   container's own environment, so the token is never in the script, the unit or the log. Recovery is not sent (the
   pipeline ignores status < 400). `OPS_PUSH=0` turns it off. If backend or redis is the thing that is down, this
   channel is down with it: that is why the journal and the webhook exist.
5. A direct mail (`backend-service/scripts/send_ops_alert.py`) for a container-health breach only, to
   `OPS_ERROR_REPORT_RECIPIENTS`. Channel 4 mails from a beat task, so it cannot report a dead worker or beat. Sent from
   the first of `MAIL_CONTAINERS` that answers; `OPS_MAIL=0` turns it off.

An alert that none of channels 3 to 5 accepts is kept in `/var/lib/lexilingo/capacity-watch.pending` and sent again by
the next run, until one accepts it.

Why a deploy swaps (measured 2026-12-16): the container sits at its 4 GB cap with about 1.4 GB of process
memory and the rest file cache, while the host still has about 4 GB available. A restarting `ai-service`
loads its models into that full cgroup, so idle pages go to swap; backend-only deploys did not do it. A deploy
rolled out by hand (`deploy-one-shot.sh`) does not move the marker and can still warn.

State lives in `/var/lib/lexilingo/capacity-watch.state` (override `STATE_DIR`).

### Install (once, on the VPS)

Wait until auto-deploy has fast-forwarded the checkout past this change (it does so under its own lock; never
`git pull` there by hand): `sudo lxc exec lexilingo -- test -f /opt/lexilingo/scripts/capacity-watch.sh && echo ready`.

```bash
sudo lxc exec lexilingo -- bash -lc '
  cd /opt/lexilingo &&
  cp deploy/systemd/lexilingo-capacity-watch.service deploy/systemd/lexilingo-capacity-watch.timer /etc/systemd/system/ &&
  install -m 644 -o root -g root deploy/logrotate/lexilingo-gateway /etc/logrotate.d/lexilingo-gateway &&
  systemctl daemon-reload &&
  bash scripts/capacity-watch.sh --report &&
  systemctl enable --now lexilingo-capacity-watch.timer'
sudo lxc exec lexilingo -- systemctl list-timers lexilingo-capacity-watch.timer
```

Optional push: `systemctl edit lexilingo-capacity-watch.service` and add `[Service]` /
`Environment=ALERT_WEBHOOK_URL=...`.

VPS disk reading, on the VPS itself (not in the container):

```bash
for unit in service timer; do
  sudo lxc exec lexilingo -- cat /opt/lexilingo/deploy/systemd/lexilingo-host-disk.$unit |
    sudo tee /etc/systemd/system/lexilingo-host-disk.$unit >/dev/null
done
sudo systemctl daemon-reload && sudo systemctl enable --now lexilingo-host-disk.timer
```

Checks from outside the VPS: `.github/workflows/uptime.yml` probes the API and both web apps every 15 minutes; GitHub
mails a failed run. It is the only check that survives losing the VPS.

### Sentinel

`scripts/lexilingo-sentinel.py` (`lexilingo-sentinel.service`) runs all the time: it restarts an expected container that
stays unhealthy or stopped for about 90 seconds, removes unused images over 24 h old when the disk passes 85%, and
blocks scanner IPs with `ufw`. It writes to the journal only; capacity-watch is what alerts. It cannot recreate a missing
container. `restore-prod.sh` pauses it. `server-setup.sh` installs it; on a running server, and after a change to the script:

```bash
sudo lxc exec lexilingo -- bash -lc '
  install -m 644 /opt/lexilingo/deploy/systemd/lexilingo-sentinel.service /etc/systemd/system/ &&
  systemctl daemon-reload && systemctl enable lexilingo-sentinel.service && systemctl restart lexilingo-sentinel.service'
```

### Test an alert

```bash
sudo lxc exec lexilingo -- bash /opt/lexilingo/scripts/capacity-watch.sh --report        # prints every value, sends nothing
sudo lxc exec lexilingo -- bash /opt/lexilingo/scripts/capacity-watch.sh --test-alert    # one synthetic breach through every channel
sudo lxc exec lexilingo -- journalctl -t lexilingo-capacity -n 5 --no-pager
# a real breach, restored after: lower a threshold for one run
sudo lxc exec lexilingo -- env MEM_WARN_PCT=10 bash /opt/lexilingo/scripts/capacity-watch.sh
```

`--test-alert` creates a `/capacity/selftest` error group in the admin Errors section (mute or resolve it there).
Tests: `bash scripts/tests/test_capacity_watch.sh` (runs in the "Deploy Script Tests" CI job).

Gateway logs (`gateway/nginx/logs/*.log`, bind-mounted into nginx) are rotated by `deploy/logrotate/lexilingo-gateway`:
daily or past 50 MB, 14 kept, compressed, `copytruncate` because nginx keeps the file open. Until 2026-12-06 nothing
rotated them (`access.log` had reached 41 MB since 11 Nov). Install it with the timer:
`cp deploy/logrotate/lexilingo-gateway /etc/logrotate.d/ && logrotate -d /etc/logrotate.d/lexilingo-gateway`.

### Disk quota raised to 40 GiB (2026-12-06)

The container's root quota was 30 GiB and was full on 2026-12-05. On 2026-12-06 the loop-backed btrfs pool `default`
went from 34 to 44 GiB (`lxc storage set default size=44GiB`) and the root device from 30 to 40 GiB
(`lxc config device set lexilingo root size=40GiB`), both online. After: 26 GB used, 37% free of the quota.

The pool file `/var/snap/lxd/common/lxd/disks/default.img` is sparse: 22 GB on the host disk at that point, allowed to
grow to 44 GB, while the host root had 17 GB free (72 GB disk). **The host disk can now fill before the quota does.**
capacity-watch reads the container, not the host: check `df -h /` on the VPS host as well, and free space there
(old images, logs) before the pool file grows past it.

## Load tests on prod hold the deploy lock

On 2026-12-06 13:13-13:19 UTC a 10k-request load run from one IP overlapped the auto-deploy of `244cc94d`: the new
backend started under full load, failed its healthcheck, restarted 12 times (18% 502s for about five minutes), and
auto-deploy reported "deploy failed AND the rollback is not healthy" although the same image was healthy once the load
stopped. Since #980, `load/run_prod_window.sh` holds `/var/lib/lexilingo/auto-deploy/lock` for the run plus 15 minutes
and aborts if a deploy is in progress (`load/README.md`). Any other load run against prod must do the same:
`flock -n /var/lib/lexilingo/auto-deploy/lock …` inside the `lexilingo` container for its whole duration.

After such a false failure `auto-deploy` keeps `failed_sha` = the commit and an old `last_deployed`; it skips that commit
and recovers by itself on the next green commit (it rewrites `last_deployed` and removes `failed_sha`). Check
`/var/lib/lexilingo/auto-deploy/` after that deploy rather than editing the files by hand.

## When to move to phase 2

Any one of these, sustained, on prod:

- p95 over the SLO in `load/README.md` on real traffic (capacity-watch `p95`) or a fresh multi-generator run;
- backend CPU above 70% for more than 10 minutes (capacity-watch `cpu.*`);
- postgres connections above 70% of `max_connections`;
- swap-in under load (capacity-watch swap warning during a load run, or `pswpin` rising on the dashboard);
- root disk free under 20% of the quota.

**Phase 2: one bigger box.** A larger VPS (more RAM than the 7.7 GB shared today, dedicated to LexiLingo), backend
workers = cores, PgBouncer in front of postgres so workers stop being limited by 35 connections each, ai-service on its
own box (it needs model memory and decides chat/voice latency). Run the load suite from several IPs first.

**Phase 3: scale out.** Object storage for media instead of `backend-service/data/media` on the checkout; several
backend replicas behind nginx (needs the media move and no per-process state); managed or replicated Postgres, Mongo
and Redis; a CDN in front of static and media.
