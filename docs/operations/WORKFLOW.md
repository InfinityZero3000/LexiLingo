# Working agreement: branches, PRs, releases

`dev` is the trunk. A merge into `dev` is a deploy, so every change arrives by pull request and CI decides.

## What a merge into dev does

| Changed | Goes live how | Needs a human |
|---|---|---|
| `backend-service`, `ai-service` | CI builds `sha-<sha>` images; the VPS pulls them once CI is green (`docs/operations/AUTO_DEPLOY.md`). Only the changed service restarts. | no |
| `flutter-app` (web), `admin-service` | CD deploys both to Vercel production on every push to `dev` | no |
| `docker-compose*.yml`, `gateway/`, `.env.production*` | not carried by images | yes: `scripts/deploy-one-shot.sh` |
| mobile app binaries | not deployed by CI | yes: store release |

`main` only trails the latest release (the release workflow merges into it). Do not branch from it or open PRs against it.

## Test shards in CI

`Backend Tests` (3 shards) and `Flutter Analyze & Test` (2 shards) are result jobs: green only when the once-only
checks and every shard are. `scripts/ci/split_tests.py` lists each shard's files from disk, so a new test file is
always run; `scripts/ci/test_weights.json` only balances the time (an unlisted file counts as the median).

To rebalance, save the shard logs of a few green runs (`gh api repos/<owner>/<repo>/actions/jobs/<id>/logs`), then:

```bash
python3 scripts/ci/split_tests.py backend --record be-shard-*.log
python3 scripts/ci/split_tests.py flutter --record fl-shard-*.log
```

To change the number of shards, edit the job's `matrix.shard` list in `ci.yml`.

## Day to day

1. Branch from the newest `dev` in your own worktree, not in the main checkout (that one is the owner's; see
   `CLAUDE.md` → *One flow for every change*):
   `git fetch origin && git worktree add ../LexiLingo-wt/<slug> -b <type>/<slug> origin/dev`
   After the merge: `git worktree remove ../LexiLingo-wt/<slug> && git branch -D <type>/<slug>`.
2. Branch names: `feat/`, `fix/`, `perf/`, `refactor/`, `docs/`, `test/`, `chore/`, `ci/`.
3. Open a PR into `dev` and fill the template, including **Deploy impact**. Keep it small: one reason to merge.
4. The PR title is what counts, because squash-merge turns it into the commit subject:
   `type(scope): subject`, for example `fix(auth): stop the login spinner`. Types: `feat fix perf refactor docs test chore ci build style revert`; add `!` after the type for a breaking change. The `PR title` check enforces it.
5. Merge when the required checks are green. Squash only; the branch is deleted for you.

No hotfix branches and no cherry-picks: `dev` is production, so a hotfix is a small PR into `dev`. If something bad is live, revert it (`revert: ...`) and let the deploy roll forward, or roll back by hand (below).

## Versions and releases

One product version, declared in five places (`scripts/check-versions.sh` fails CI if they differ): `flutter-app/pubspec.yaml`, `admin-service/package.json`, `backend-service/app/core/config.py`, `ai-service/api/__init__.py`, `mcp-server/server.py`.

- **patch** (`1.14.0` → `1.14.1`): fixes only. **minor**: new features. **major**: a breaking change or a coordinated migration.
- Cut a release when something worth naming has shipped, at a quiet time: the release commit changes `backend-service` and `ai-service`, so both restart once (ai-service rebuilds its embedding index).

```bash
scripts/release.sh minor --dry-run    # the next version and the notes, nothing changed
scripts/release.sh minor              # opens the PR "chore(release): v1.14.0"
```

Merge that PR. When CI is green on the merge commit, `.github/workflows/tag-release.yml`:

1. tags the commit `vX.Y.Z` and publishes the GitHub Release with notes grouped by type;
2. gives the already-built images the tag too: `ghcr.io/infinityzero3000/lexilingo/{backend,ai-service}:vX.Y.Z`;
3. merges the release into `main`.

If it did not run or failed halfway: Actions → Release → Run workflow with the `sha` of the release commit (leave `dry_run` on first). It is safe to repeat; an existing tag stops it.

## Rolling back

- To the previous deploy: `docs/operations/AUTO_DEPLOY.md` (`image-tags.env.prev`).
- To a release: stop `lexilingo-auto-deploy.timer` (the next green commit would roll forward again), set `BACKEND_TAG=v1.13.0` and `AI_TAG=v1.13.0` in an env file, and run the same `docker compose … up -d --no-deps --no-build` as in `AUTO_DEPLOY.md`, passing that file as the last `--env-file`. Tags are free-form, so a release tag works like a `sha-…` one.
- The web app and admin: redeploy the older commit from the Vercel dashboard.

## Branch rules on GitHub

Kept here so they can be recreated.

- `dev`: PR required (no approvals needed, a single maintainer), the CI jobs and `PR title` must pass, no force-push, no deletion, linear history. Admins can bypass in an emergency.
- `main`: no force-push, no deletion. Pushes are allowed because the release workflow merges into it.
- Dependabot PRs are merged by hand: a merge into `dev` is a production deploy, and nobody would be watching it.

## Claude session workflow (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[868-901]

### Workflow — branches, PRs, releases

Full text in `docs/operations/WORKFLOW.md`. `dev` is the trunk **and production**: a merge deploys (VPS images via auto-deploy, web and admin to Vercel).

- **One flow for every change**, a one-line UI fix included (agreed with the owner 2026-12-02):
  1. **The main checkout (`LexiLingo/`) belongs to the owner.** The owner and the IDE edit there; uncommitted
     files in it are the owner's work, never "stale" leftovers. A Claude session only reads it, and runs
     `git merge --ff-only origin/dev` when `git status` is clean. It never edits, formats, checks out,
     restores, stashes, resets or `read-tree`s files there.
  2. **Every Claude change gets one worktree and one branch**, both named after the request:
     `git fetch origin && git worktree add ../LexiLingo-wt/<slug> -b <type>/<slug> origin/dev`
     (`<type>` = the PR title type: `fix`, `feat`, `docs`…). Always under `../LexiLingo-wt/`.
  3. **One request = one PR.** Several small UI fixes asked for in the same message may share it;
     unrelated work does not. Check what you touched (analyze, the tests of that area); the full suite runs in CI.
  4. **Push, PR, wait for CI, merge (rule below), follow the deploy, report.** If the owner says
     "commit only" / "chưa PR", commit in the worktree, do not push, and give the worktree path.
  5. **After the merge** remove the worktree and the local branch (`git worktree remove ../LexiLingo-wt/<slug>`,
     `git branch -D <type>/<slug>`); GitHub deletes the remote branch.
  6. **Shipping the owner's own edits** from the main checkout: copy exactly those files into a worktree,
     list them in the PR, never mix in other files. If a local file looks like a regression or a leftover,
     ask; on 2026-12-02 four wallet files the owner had changed on purpose were overwritten that way.
  7. **Never rebuild a branch from a whole-tree checkout of an older commit** (`git checkout <old> -- .` on a
     newer base): #932 silently reverted #929 that way. Rebase, or apply `git diff <base>..<tip>`. Force-push is denied, so a
     branch whose history gitleaks flags is replaced by a fresh one-commit branch + new PR.
- No direct pushes to `dev` or `main`, no hotfix branches: a hotfix is the same flow, just small.
- The PR title is the squash commit and a release-notes line: `type(scope): subject` (`feat fix perf refactor docs test chore ci build style revert`). The `PR title` check fails otherwise.
- Fill the PR template's **Deploy impact**. Compose, `gateway/` and `.env.production*` are not carried by images; they need `scripts/deploy-one-shot.sh`.
- **Claude may merge its own PRs without asking** (granted by the owner, 2026-11-29): squash-merge
  into `dev` once every check has finished green (no failure, nothing pending; `skipping` is fine)
  and GitHub reports the PR mergeable. Never bypass a failing or pending check, never use admin
  override, never merge someone else's PR. A merge deploys, so afterwards follow the CD run and
  auto-deploy and check prod health; report the result. Anything the merge does not roll out
  (compose, `gateway/`, env, `deploy-one-shot.sh`, prod data changes) still needs confirmation first.
- Releases: `scripts/release.sh patch|minor|major` opens `chore(release): vX.Y.Z`; merging it tags, publishes the GitHub Release and tags the images. One version, five files, `scripts/check-versions.sh`. Do not bump versions by hand.

## Forcing an app update

The app asks `GET /api/v1/public/app-version` at start and shows only an update screen when its version is below
`min_version` for its platform. Web, offline and any error let the learner in. Builds released before this check ignore it.

1. Wait until the new version is live in the store for everyone (a staged rollout at 100%).
2. Set `APP_MIN_VERSION_ANDROID` / `APP_MIN_VERSION_IOS` (`backend-service`, `MAJOR.MINOR.PATCH`), and `APP_STORE_URL_IOS`
   once the App Store page exists; without a store URL the screen has no button.
3. To undo, empty the value. A mistyped version stops the backend from starting, so the old container keeps serving.
