# Deployment readiness checklist

1 January 2027, commit `b13c774`. A single checklist for putting SNAPTIX on a server, pointing to the detailed steps in [deployment.md](deployment.md). SNAPTIX has **never run on a public server**; the items below are prepared, not performed, except where marked.

## Status of a local rehearsal

| Rehearsal | State |
| --- | --- |
| Fresh install from lock files, whole demo without the AI | **Done** — a new copy of `e4c631d` installed from nothing passed all 11 steps ([test-report.md](test-report.md#with-the-real-services)) |
| Restore drill on a copy | **Done** — [DATABASE_RECOVERY.md](DATABASE_RECOVERY.md) |
| Docker Compose rehearsal on this machine, 1 Jan 2027 | **Blocked** — no Docker daemon available in this environment. Run it where Docker is present: [deployment.md](deployment.md#with-docker-compose-one-server) |
| Public server with HTTPS | **Never done** — needs a server and permission |

## Configuration and environment

- [ ] Set every required environment variable — list and meaning: [deployment.md](deployment.md#configuration).
- [ ] Provide secrets (session key, database URL, AI key) **out of the repository**, via the server's secret store or environment, never committed. gitleaks runs in CI and found none in history.
- [ ] Decide the allowed CORS origins (`origins.allowed()` reads them from configuration; do not use a wildcard in production).
- [ ] Choose SQLite (single box) or PostgreSQL (recommended for a server) — [deployment.md](deployment.md#what-runs).

## Database, migration and rollback

- [ ] Run `alembic upgrade head` on first start — [deployment.md](deployment.md#first-start).
- [ ] If moving from SQLite, use the safe migration tool (refuses a non-empty target, one transaction, row-count check) — [deployment.md](deployment.md#moving-an-existing-sqlite-database-to-postgresql).
- [ ] Rollback path: `alembic downgrade`, verified up/down/up in CI (job `migrations`). Keep a pre-migration backup.

## Backup and recovery

- [ ] Schedule backups of the database and the files folder — [deployment.md](deployment.md#backups).
- [ ] Rehearse a restore into an empty target and compare what users see — [deployment.md](deployment.md#restoring), [DATABASE_RECOVERY.md](DATABASE_RECOVERY.md).
- [ ] Record the people and steps for an incident — [INCIDENT_RESPONSE.md](INCIDENT_RESPONSE.md).

## HTTPS and security headers

- [ ] Terminate TLS at the reverse proxy and forward to the app — [deployment.md](deployment.md#https-and-the-reverse-proxy).
- [ ] Confirm downloads carry `nosniff` and `no-store` (tested); confirm the proxy adds transport-security headers.
- [ ] Apply the pre-deployment security list: encrypted disk and backups, a second factor or the college sign-in, a contract and consent for the AI service, proxy rate limits — [security.md](security.md#before-any-deployment).

## Monitoring, logging and scanning

- [ ] Point monitoring at the health checks — [deployment.md](deployment.md#health-checks).
- [ ] Ship logs somewhere durable; they avoid personal data by design — [deployment.md](deployment.md#logs).
- [ ] Enable the virus scan for uploads (ClamAV) — [deployment.md](deployment.md#virus-scan).
- [ ] Configure email delivery of sign-in codes, or keep the no-email path — [deployment.md](deployment.md#email-delivery-of-codes).

## Smoke test after deploy

- [ ] Sign in, create an assessment, upload a sheet, run one evaluation, publish, view as a student, open the dashboard and a CSV export.
- [ ] Rehearse the talk with two browsers and a clock — [DEMO.md](DEMO.md).
- [ ] Walk the owner's [production readiness checklist](deployment.md#production-readiness-checklist) end to end.

## Not to be done without authorization

Do **not** deploy publicly, incur paid AI usage, change production infrastructure, or expose real student data without the repository owner's and the college's explicit approval. The AI default model is still unverified without a billing key — [gemini-verification.md](gemini-verification.md#steps). Remaining human actions: [FINAL_HANDOVER.md](FINAL_HANDOVER.md#exact-remaining-human-actions).
