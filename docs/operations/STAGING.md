# Staging for load tests

A copy of the prod stack in its **own LXD container** (`lexilingo-stg`) on the same VPS, so a load test never touches prod
data and prod's containers, ports and network are not reused. It exists to rehearse load and to compare *before vs after*
an optimisation. It shares CPU, RAM and swap with prod, so **its absolute numbers do not say how many users prod holds**.

## Memory plan (container ceiling 2500 MiB, swap allowed, swapped first when the host is short)

| Service | Limit | Swap | Why |
|---|---|---|---|
| ai-service (chat, STT, TTS) | 1536 M, 1024 M reserved | **none** (`memswap_limit` = limit) | models must stay resident; this is where latency is decided |
| backend | 768 M | up to 1536 M | |
| postgres / mongodb / redis | 512 / 384 / 256 M | up to 2× | cold cache and data may page out |
| prometheus / grafana (`--monitoring`) | 384 / 256 M | up to 2× | |
| fake-groq, gateway | 128 M | none | tiny |

Reminder worker and beat are off (profile `reminders`). Watch `pswpin` on the dashboard: sustained swap-in on postgres/redis
during a run means the run measured paging, not the app.

## Steps

```bash
# 1. on the VPS host (once)
sudo scripts/staging-lxd-create.sh              # 2500MiB, 2 CPUs; pass other values as arguments
# 2. from your Mac: copy a ref into the container (no git credentials there)
scripts/staging-sync.sh origin/dev
# 3. inside the container: fresh random secrets, then start
sudo lxc exec lexilingo-stg -- bash -lc 'cd /opt/lexilingo-stg && scripts/staging-gen-env.sh && scripts/staging-up.sh --tag sha-<commit> --monitoring'
# 4. data: load an anonymised copy of a prod dump, then save it as the baseline
scripts/staging-load-dump.sh /path/to/postgres-backup.sql.gz
# 5. before every run
scripts/staging-reset.sh
# done
scripts/staging-down.sh            # keeps data;  --purge deletes volumes and baseline
```

`--tag` is a GHCR `sha-…` tag that CI already built (see `docs/operations/AUTO_DEPLOY.md`); the container must be able to pull it.
Every script refuses to run unless `/etc/lexilingo-stg` exists, because the checkout layout matches prod and `reset` drops the schema.

## What differs from prod, on purpose

- AI answers come from `tools/fake-groq` via `GROQ_BASE_URL`; STT and Piper TTS are real.
- Per-user AI quotas and `TRACECAG_GROQ_RPM` are raised so they do not hide capacity. Prod values are unchanged.
- Own secrets (`scripts/staging-gen-env.sh`, never copied from prod), plain HTTP on :80, dummy Groq keys, no SMTP.
- The gateway config and its per-IP limits are the prod ones, so use several generator IPs.

## Data

Only Postgres is copied. `scripts/staging-anonymize.sql` rewrites every user to `user-<id>@stg.invalid`, one shared bcrypt
password, clears names, avatars, onboarding free text, push tokens, refresh tokens and notifications, then the loader checks
no real email is left. Chat history in Mongo is never copied. Review that list before pointing the loader at a new dump.
Perf accounts: `python -m scripts.generate_perf_identities` inside the staging backend container.
