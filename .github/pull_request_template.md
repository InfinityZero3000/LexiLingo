<!-- Title: type(scope): subject, e.g. fix(auth): stop the login spinner. It becomes the commit subject and a release-notes line. -->

## Why
<!-- The problem or need. Link the issue if there is one. -->

## What
<!-- The change, in a few lines. -->

## Checked
<!-- Tests run and their result. For UI: screenshots at 390, 768 and 1440 px. -->

## Deploy impact
<!-- Merging into dev deploys. Tick what applies. -->
- [ ] `backend-service` / `ai-service`: auto-deploy restarts the service (ai-service rebuilds its embedding index)
- [ ] `docker-compose*.yml`, `gateway/` or `.env.production`: images do not carry these; roll out with `scripts/deploy-one-shot.sh`
- [ ] Database migration (expand first, contract in a later PR)
- [ ] None: docs, tests, or app UI only (Vercel redeploys the web app and admin)

## Debt and rules
<!-- Tick what applies. See `.claude/skills/lexilingo-change/SKILL.md`. -->
- [ ] New table or growing column → entry in `backend-service/app/core/table_growth.py`
- [ ] Debt register rows added or closed (`docs/audits/DEBT_REGISTER.md`)
- [ ] CLAUDE.md rule added/changed (rules only; story in PR body/doc)
