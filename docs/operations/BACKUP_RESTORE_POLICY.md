# Backup & Restore Policy (Production)

This policy standardizes backup/restore for PostgreSQL and MongoDB in production.

## Scope

- PostgreSQL (`postgres` service)
- MongoDB (`mongodb` service)
- Backup artifacts and retention
- Restore drill procedure

## Backup schedule

- Frequency: hourly at :30 UTC with a short random delay, plus one before every deploy that has a migration
- Status: each run writes `/var/lib/lexilingo/backup-last.json`; the weekly restore test (postgres and mongo, each into a disposable container) writes `verify-last.json`. Both feed the Operations Center page in the admin dashboard.
- Retention: every set for 48 hours, then the first set of each 6-hour slot until 14 days; the newest 28 always stay (`sets_to_prune`, `scripts/tests/test_backup_retention.sh`)
- Location: `/opt/lexilingo/backups`

Systemd assets:
- `deploy/systemd/lexilingo-backup.service`
- `deploy/systemd/lexilingo-backup.timer`

Enable on server:

```bash
sudo cp deploy/systemd/lexilingo-backup.service /etc/systemd/system/
sudo cp deploy/systemd/lexilingo-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lexilingo-backup.timer
sudo systemctl status lexilingo-backup.timer
```

Run backup manually:

```bash
bash ./scripts/backup-prod.sh
```

## Copy on the developer's Mac (off-box)

The server keeps its dumps on the same disk as the databases, so a lost VPS would take both.
`scripts/pull-backups-to-mac.sh` copies them to `~/Backups/lexilingo` on the Mac:

- `db/`: every `postgres_*`, `mongodb_*` and `manifest_*` set, each checked against its sha256 manifest
  (verified sets are listed in `db/.verified`). Kept 60 days locally by the same rule as the server.
- `files/media/`: uploaded media from `backend-service/data/media`. **Not in the server dumps at all.**
- `files/ai-service-data/`: `ai-service/data`, minus live lock/WAL files.
- Never `--delete`: whatever the server loses or prunes stays on the Mac.

Install once with `scripts/pull-backups-to-mac.sh --install` (LaunchAgent `me.lexilingo.backup-pull`,
runs four times a day and on login; macOS runs a missed slot on wake).
Status in `~/Backups/lexilingo/LAST_RUN`, log in `~/Library/Logs/lexilingo-backup-pull.log`;
a failure or a server backup older than 3 hours raises a macOS notification.

Restore from the Mac copy by pushing a set back first, then using the normal restore procedure:

```bash
scp ~/Backups/lexilingo/db/postgres_<stamp>.sql.gz ovh-vps:/tmp/
ssh ovh-vps 'sudo lxc file push /tmp/postgres_<stamp>.sql.gz lexilingo/opt/lexilingo/backups/'
```

## Backup format

- PostgreSQL: `postgres_<timestamp>.sql.gz`
- MongoDB: `mongodb_<timestamp>.archive.gz`
- Checksums: `manifest_<timestamp>.txt`

## Restore procedure

Restore is destructive and requires explicit confirmation.

`restore-prod.sh` waits for a running deploy, pauses the sentinel and the auto-deploy timer, and stops the backend, the
workers and ai-service before the safety snapshot. Run it as root. Afterwards:

- **Good restore:** the backend and ai-service start again. After a postgres restore the two workers, the sentinel and
  the auto-deploy timer stay stopped until you have looked at `notification_campaign_jobs`: a dump taken before a campaign
  went out holds it as `scheduled` or `sending`, and the worker would send it again. Set those rows to `cancelled`, then
  run the two commands the script printed. After a MongoDB-only restore everything starts.
- **Failure before anything was overwritten:** everything that ran is started again.
- **Failure after that:** the application stays stopped, because the backend would run its migrations on partial data. Roll
  back with the printed command, then start the application with the ones printed below it.

```bash
# PostgreSQL only
bash ./scripts/restore-prod.sh --postgres-backup /opt/lexilingo/backups/postgres_<timestamp>.sql.gz

# MongoDB only
bash ./scripts/restore-prod.sh --mongo-backup /opt/lexilingo/backups/mongodb_<timestamp>.archive.gz

# Both
bash ./scripts/restore-prod.sh \
  --postgres-backup /opt/lexilingo/backups/postgres_<timestamp>.sql.gz \
  --mongo-backup /opt/lexilingo/backups/mongodb_<timestamp>.archive.gz
```

## Restore drill policy

- Run restore drill at least monthly on a staging environment.
- Verify:
  - Core auth flows
  - News/category APIs
  - AI TRACECAG health and chat endpoints
- Record drill result and timestamp in ops notes.

## Security notes

- Backup files may contain sensitive data.
- Restrict file permissions and transfer over secure channels only.
- Off-site copy, encrypted with `age` to public keys before it leaves the server: `scripts/setup-offsite-backup.sh`
  (Backblaze B2). Create the bucket with Object Lock, a key limited to that bucket, and two `age` key pairs on your own
  machine; type the values on the server yourself. Copies in the bucket expire by the bucket's lifecycle rule, not by
  `backup-prod.sh`.

## Khi chạy trong container LXD

Nếu LexiLingo chạy trong một container LXD dùng chung VPS (xem `MULTI_PROJECT_VPS.md`), backup và verify chạy bên trong container như bình thường. Snapshot LXD hằng đêm là lớp bảo vệ thứ hai nhưng nằm cùng đĩa với dữ liệu, nên vẫn phải bật bản sao ngoài máy.

## Backup rules and why each exists (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[977-1026]

### Backup & Restore

User data lives in exactly two stores: **postgres** (accounts, progress, XP,
vocab, courses) and **mongodb** (chat, AI artifacts). Redis is a `volatile-lru`
cache and is deliberately not backed up; `ai_models`/`content_etl_data` are
re-downloadable.

| Unit | Schedule | Does |
|---|---|---|
| `lexilingo-backup.timer` | hourly at :30 | dump both stores + sha256 manifest, prune by the retention rule above |
| `lexilingo-backup-verify.timer` | Sun 04:00 | restore newest postgres **and** mongo dump into disposable containers, assert user data |
| `lexilingo-backup-alert@.service` | `OnFailure` | marker in `/var/lib/lexilingo/`, crit log, optional webhook |

```bash
./scripts/backup-prod.sh                                  # manual backup
./scripts/verify-backup.sh [file]                         # prove a backup restores
./scripts/restore-prod.sh --postgres-backup <file>        # restore (verifies + snapshots first)
```

Rules that exist because they were violated:

- **Restore verifies before it destroys.** `restore-prod.sh` checks gzip
  integrity, the manifest checksum and the dump header, then snapshots current
  production to `backups/pre-restore/`, and only then drops the schema. It
  prints the exact rollback command if anything fails. Never pass
  `--skip-safety-dump` unless you are restoring *from* a safety snapshot.
- **A dump is not a backup until it has been restored.** The weekly verify is
  the only thing that makes the daily dumps trustworthy. Until 2026-12-11 it restored
  only postgres, so the mongo archive (chat history) was checked for gzip integrity and
  never opened; it now runs `mongorestore` into a `mongo:7.0` container (512 MB cap) and
  needs `lexi_sessions` and `lexi_messages` non-empty (`VERIFY_MONGO_COLLECTIONS`).
- **Size floors are per-store and relative.** Prod postgres is ~1.9MB gzipped,
  mongo ~79KB. A single absolute floor rejected a valid mongo dump; the real
  check is "under 50% of the previous good backup".
  **After a planned mass deletion this check fails every hourly run until one smaller
  dump is accepted** (2026-12-27: the first deleted-account sweep took the mongo dump from
  2.1 MB to 0.65 MB and two hourly runs were lost). Confirm the remaining row and document
  counts first, then run the script once with the unit's `Environment=` values plus
  `SHRINK_FAIL_RATIO=<lower>`; the next normal run compares with that new set. Never lower
  it in the unit.
- **`OnFailure` goes in `[Unit]`.** In `[Service]` systemd ignores it with only
  a log line, so failures alert nobody. Verify with
  `systemctl show -p OnFailure --value <unit>` — empty means broken.
- **MongoDB runs with `--auth` (2026-11-16).** Root (`MONGO_ROOT_USER/PASSWORD`) is for
  backup/restore and the container's own env; ai-service connects as `MONGO_APP_USER`
  (readWrite on the app database only). All four live in `.env.production.secrets`; compose
  refuses to start without them. On a fresh host `MONGO_INITDB_ROOT_*` creates root, but the
  app user must be created by hand (`db.createUser` in the app DB).
- **The server dumps cover the two databases only.** Uploaded media and
  `ai-service/data` live in the checkout and were never in them.
- **The off-box copy is the developer's Mac.** `scripts/pull-backups-to-mac.sh --install`
  (LaunchAgent `me.lexilingo.backup-pull`) pulls every set 20 min after the server
  backup, verifies each against its manifest, and also copies media and
  `ai-service/data` into `~/Backups/lexilingo`. It never deletes on the Mac what
  the server deleted. A Mac that is off for days means no fresh copy — check
  `~/Backups/lexilingo/LAST_RUN`.
