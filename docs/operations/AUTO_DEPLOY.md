# Auto-deploy: CI builds images, the VPS pulls them

Nothing is compiled on the VPS any more. Backend and ai-service images are built once, by CI, after
every test job has passed; the VPS only pulls those exact images.

```
MacBook ── git push ──► GitHub (dev)
                          └─ ci.yml: 7 test jobs ──► images job (only if all 7 are green)
                                                       ├─ ghcr.io/infinityzero3000/lexilingo/backend:sha-<sha>
                                                       └─ ghcr.io/infinityzero3000/lexilingo/ai-service:sha-<sha>
VPS (container lexilingo)
  lexilingo-auto-deploy.timer, every 2 min after the previous run ends
    └─ scripts/auto-deploy.sh
         newest CI run on dev green?  no / running ─► wait
         diff last_deployed..sha ─► backend-service/ → backend, worker, beat (one image)
                                    ai-service/      → ai-service
                                    anything else    → checkout updated, nothing restarted
         preflight: free disk (3 GB, 8 GB if ai-service), no exited container
         git merge --ff-only  (config + data mounts only, see below)
         compose pull  ─► fails? nothing was touched, retry next tick
         compose up -d --no-deps --no-build <services>
         verify: 8 containers healthy and networked, backend reaches postgres/mongodb/redis, smoke test
         look again 150 s later: every container still healthy, last probe passed
           ok   ─► image-tags.env updated, older images pruned (current + previous kept)
           fail ─► previous tags (or, on the first switch, the images built on the box) back up, alert
```

Flutter web and the admin dashboard keep deploying to Vercel from `cd.yml`.

## Where the data is, and why this cannot touch it

| Data | Where | Touched by a deploy? |
|---|---|---|
| Postgres, MongoDB, Redis | named volumes `lexilingo_*_data` | No. Database services are never restarted (`--no-deps`) |
| Uploaded media (~300 MB) | bind mount `backend-service/data/media` in the checkout | No. Same mount, new image |
| ai-service data, runtime graph | bind mount `ai-service/data` in the checkout | Tracked files follow the commit, runtime files are untouched |

`docker-compose.images.yml` changes **only the `image:` of the three application services**; volumes,
networks and mounts come from `docker-compose.yml` unchanged. `scripts/tests/test_auto_deploy.sh` fails
if the deploy script ever contains `down`, `-v`, `volume rm`, `system prune`, `--force-recreate`,
`--remove-orphans` or `rm -rf`.

**Why the checkout stays on the VPS.** It no longer provides code, but it still holds the gateway
templates, the compose files, the scripts and — through the two bind mounts above — real user data.
Deleting it would delete uploads. Making the VPS truly source-free means first moving those mounts
out of the checkout (a data move, done separately with a fresh backup), then a sparse checkout of
`docker-compose*.yml gateway/ scripts/ deploy/ monitoring/`.

## Rules and why each exists

- **Images only after green tests.** The old `cd.yml` job pushed `backend:dev` on every push, tests or not.
  It is gone; `images` in `ci.yml` needs all seven test jobs (incl. the deploy-script tests), so a green CI run for a SHA means its images exist.
- **Only the newest CI run counts.** An older green commit never ships while a newer one is running or red.
- **A service an older commit does not define is skipped.** `LATER_SERVICES` lists the ones added since; going back past one stops
  its container instead of leaving it on the bad image. Add new application services there.
- **Per-service tags.** A backend-only commit keeps ai-service on its old tag, so ai-service is not
  restarted (its cold start rebuilds the embedding index).
- **Backup before a migration.** Putting the old image back does not undo a schema change, so a diff that touches
  `backend-service/alembic/versions/` runs `backup-prod.sh` first; if that fails, nothing is deployed.
- **Two backend containers change one at a time.** When the compose file defines `backend-service-b`, a deploy runs the
  migration once in a throwaway container (`MIGRATE_MODE=only`), replaces `-b`, waits until it is healthy, and only
  then replaces the first. A failed migration or a sick `-b` stops there, with the first container still on the old
  image. With one container in the compose file the swap is a plain `up`, as before. `deploy-one-shot.sh` rolls the same way.
- **An older image starts on a newer schema.** `entrypoint.sh` skips `alembic upgrade` when the database is at a
  revision the image does not know. Before 2026-12-25 it exited 255 there, so every rollback past a migration would
  have crash-looped; images built before that date still do. This only works because migrations are expand-only
  (`tests/test_migrations_expand_only.py`): a contracting step must name, in `CONTRACT_AFTER`, the release whose code
  stopped using what it removes.
- **Migrations give up a lock after 5 s** (`alembic/env.py`), so a blocked `ALTER` cannot queue the whole app behind it.
  An index on a live table is built with `create_index_concurrently` / `drop_index_concurrently`
  (`app/core/migration_ops.py`): for the build only they raise that limit to 15 min (statement 60 min), because
  CONCURRENTLY waits for every older transaction and 5 s aborted it half-built. Bounded, not 0: an idle-in-transaction
  session then fails the migration and auto-deploy rolls back instead of hanging. The next run replaces the INVALID leftover.
  Each revision commits by itself (`transaction_per_migration`), and one that builds an index concurrently does nothing
  else: the build commits what came before it unstamped, so a second run would trip over it
  (`test_a_concurrent_index_has_a_revision_of_its_own`).
- **Healthy once is not enough.** On 2026-12-22 beat died right after a deploy had passed its checks, and the health
  check read the heartbeat the previous container had left. Now beat writes its own key per container
  (`HeartbeatScheduler`, `healthcheck_beat`), which expires about a minute after it stops, and a deploy looks at every
  container again after `SETTLE_SEC` (150 s): one that is not healthy, or whose last probe failed for 90 s more, rolls back.
- **Pull before swap.** A failed download leaves the running containers as they were.
- **Free disk is checked first.** The LXD pool is btrfs; at ~97% even `docker rmi` failed (2026-11-13).
- **A failed SHA is not retried** (`failed_sha`) until a newer green commit arrives.
- **An old list of CI runs is waited out.** GitHub sometimes answers with runs from days ago (seven times on 28-29
  December 2026). If `origin/dev` still contains the deployed commit it is a stale answer, not a force-push: no alert.
- **Never restarts the docker daemon.** If rollback is not healthy either, the alert says so and a human takes over
  (`systemctl restart docker`, then `docker rm -f <svc>` + `compose up -d --no-deps <svc>` for any container left without a network).
- `docker-compose*.yml`, `gateway/` and `.env.production*` changes are not carried by images; the log notes them,
  roll them out with `scripts/deploy-one-shot.sh`. Do it soon after the merge: the checkout already has the new
  `gateway/nginx/snippets/`, which are mounted live, while the template is rendered only when the gateway starts. Until
  then a reload can fail (2026-12-27: `unknown "api_csp" variable`); the running gateway keeps its old config.
  The script restarts the gateway (about a second) when the template is newer than the rendered file.
- **deploy-one-shot.sh never builds.** It uses the same compose files and `image-tags.env` as this script
  (`-f docker-compose.yml -f docker-compose.images.yml --env-file image-tags.env`), runs `up -d --no-build`,
  waits on the same `lock` file so it cannot race the timer, prints an `up --dry-run` plan first, and
  refuses if `image-tags.env` is missing. `--bootstrap-local-build` (fresh host only, refused once
  `image-tags.env` exists) is the one path that builds. `scripts/tests/test_deploy_one_shot.sh` enforces this in CI.

## First switch (once)

With no `image-tags.env` yet, the script moves all four services to the registry in one go. If that
fails verification it brings back the images that were built on the box (`lexilingo-*:latest`), which
is why those local images are kept until a few registry deploys have succeeded.

```bash
# inside the container, as root
cd /opt/lexilingo && git pull --ff-only origin dev
cp deploy/systemd/lexilingo-auto-deploy.{service,timer} /etc/systemd/system/
systemctl daemon-reload
DRY_RUN=true bash scripts/auto-deploy.sh            # prints the plan, changes nothing
systemctl start lexilingo-auto-deploy.service        # first switch, watched
journalctl -u lexilingo-auto-deploy -f
systemctl enable --now lexilingo-auto-deploy.timer   # from now on, automatic
```

## Operate

```bash
systemctl list-timers lexilingo-auto-deploy.timer
journalctl -u lexilingo-auto-deploy -n 50 --no-pager
cat /var/lib/lexilingo/auto-deploy/image-tags.env    # what is running
systemctl disable --now lexilingo-auto-deploy.timer  # pause
```

Roll back by hand to the previous images. Before going back past #1309, cancel the scheduled campaigns and let the
sending ones finish: the older code fails `scheduled` jobs after an hour, and its Retry pushes to everyone again.

```bash
cd /opt/lexilingo
docker compose -f docker-compose.yml -f docker-compose.images.yml --env-file .env.production \
  --env-file .env.production.secrets --env-file /var/lib/lexilingo/auto-deploy/image-tags.env.prev \
  up -d --no-deps --no-build backend-service backend-reminder-worker backend-long-worker ai-service
```

State in `/var/lib/lexilingo/auto-deploy/`: `image-tags.env` (+ `.prev`), `last_deployed`, `failed_sha`,
`LAST_ALERT`. Delete `failed_sha` to retry a SHA. Alerts go to the webhook in
`/etc/lexilingo-alerts/capacity-watch.env`, read by the drop-ins in `deploy/systemd/*.d/webhook.conf` (deploy, backup
and capacity alerts share it).

## Backups on the Mac

`scripts/pull-backups-to-mac.sh --install` sets up a LaunchAgent that copies every server backup set
(checksum-verified against its manifest), plus uploaded media and `ai-service/data`, to `~/Backups/lexilingo`
20 minutes after each server backup. See `BACKUP_RESTORE_POLICY.md`.

## Deploy hard rules and the legacy local-build path (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[907-975]

### Production Deploy — hard rules

Prod is the LXD container `lexilingo` on the shared OVH VPS (`ovh-vps`), at
`/opt/lexilingo`, branch `dev`, docker-compose with
`--env-file .env.production --env-file .env.production.secrets`.

**Backend and ai-service deploy themselves; nothing is built on the VPS.**
The `images` job in `ci.yml` builds `ghcr.io/infinityzero3000/lexilingo/{backend,ai-service}:sha-<sha>`
only after all seven test jobs pass, and `lexilingo-auto-deploy.timer` on the box
runs `scripts/auto-deploy.sh` every 2 minutes: newest dev CI run green → pull →
`up -d --no-deps --no-build` the changed services → verify the whole stack →
roll back to the previous tags if it fails. `docker-compose.images.yml` swaps
only the `image:` of the four app services; databases, volumes and mounts are
untouched. Design, first switch and manual rollback: `docs/operations/AUTO_DEPLOY.md`.

- The checkout on the VPS is **config and data, not code**: uploaded media
  (`backend-service/data/media`, ~300 MB) and `ai-service/data` are bind-mounted
  from it. Never delete or reset it to "go source-free" — move those mounts first.
- Compose, gateway and env changes are not in an image; roll them out by hand.

**For anything auto-deploy does not cover, use `./scripts/deploy-one-shot.sh`.** It runs the
same compose invocation as `auto-deploy.sh` (`docker-compose.yml` +
`docker-compose.images.yml` + `/var/lib/lexilingo/auto-deploy/image-tags.env`), so
backend and ai-service stay on the GHCR `sha-…` images and **it never builds**
(`up -d --no-build`). Steps: take auto-deploy's `flock` on
`/var/lib/lexilingo/auto-deploy/lock` → `pull` → pre-flight `up --dry-run` (prints what
will be recreated) → `up -d --no-build --remove-orphans` → per-service health wait →
smoke test. Compose recreates only what actually changed and leaves the old container
running until the new one is up. Without `image-tags.env` it refuses rather than
building; `--bootstrap-local-build` is the explicit escape for a fresh host and is itself
refused once `image-tags.env` exists. `scripts/tests/test_deploy_one_shot.sh` (in the
"Deploy Script Tests" CI job) fails if the script ever builds outside that flag.
Rollback is putting the saved `image-tags.env.pre-<ts>` (in `.deploy/`) back.

Capacity (host budget, 2026-12-04 load results, pool math, the 2026-12-05 quota incident, `capacity-watch` install, phase-2 triggers): `docs/operations/CAPACITY.md`. Never create a container or snapshot on the prod VPS without a fresh backup and a quiet window.

These three mistakes took ai-service down on 2026-08-14 and destroyed the
rollback image. Each is banned on its own:

| Never | Why | Instead |
|---|---|---|
| `--force-recreate` | Destroys the running container *before* the replacement is proven. When the new one failed to start, nothing was left serving. | plain `up -d`; compose recreates only on real change |
| `timeout N …` around a build | The `llama-cpp-python` wheel takes 15-30 min on 2 vCPU. `timeout 240` cancelled it mid-layer, leaving the `:latest` tag pointing at nothing — the rollback image was gone. | no timeout; run detached and poll |
| A long build in a foreground SSH command | The pipe broke mid-build and killed the remote process; the image built but the container never swapped. | `setsid nohup … > /tmp/deploy.log 2>&1 < /dev/null &`, then poll the log |

Also: `| tail -N` on a build hides all progress until it ends — log to a file
and tail the file instead.

**The rest of this section is the legacy local-build path** (pre-registry, and
`--bootstrap-local-build`). On a registry host nothing is built on the VPS, and the
rollback is the previous `sha-…` tag in `image-tags.env.prev`.

**Before touching a live service on a locally built host**, keep an escape hatch.
There is no image backup there, so a lost tag is unrecoverable:

```bash
sudo docker tag lexilingo-ai-service:latest lexilingo-ai-service:rollback
```

Build and swap as separate steps, so a failed swap leaves the old container up:

```bash
$COMPOSE build ai-service      # old container keeps serving
$COMPOSE up -d ai-service      # swap only after the image exists
```

ai-service is the slow one to rebuild; backend-service is ~1 min. Losing
ai-service costs chat/translate/STT/TRACE-CAG but **not** courses, lessons,
auth or progress — those are backend-service.
