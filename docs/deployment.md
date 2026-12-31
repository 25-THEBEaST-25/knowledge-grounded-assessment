# Running SNAPTIX independently

How to run SNAPTIX for real users (for merging a release, see [release-checklist.md](release-checklist.md)): configuration, first start, moving data from before accounts, backups and
restores, logging, and the checklist that must be complete first.

> **Status: not production-ready.** Nothing on this page has been tried on a server yet. HTTPS, backups and restores,
> the delivery of invitation and reset codes, and a security review of the deployed system must each be verified (see
> the [checklist](#production-readiness-checklist)) before real student data is used.

## What runs

| Part | How | Notes |
| --- | --- | --- |
| API | `uvicorn backend.app.main:app --port 8000`, **one worker** | Login limits, background evaluation and the OCR cache are per process |
| Frontend | `cd frontend && npm ci && npm run build && npm run start` | `NEXT_PUBLIC_API_URL` is fixed at build time |
| Database | PostgreSQL 16 or 17 | SQLite is for development and demonstrations only |
| Files | `STORAGE_DIR` on local disk | Uploaded materials and answer sheets |
| Vectors | Qdrant (optional) | Rebuilt from approved material by approving again |
| Virus scan | ClamAV (optional) | [Off unless configured](#virus-scan) |
| AI | Google Gemini (`GEMINI_API_KEY`) | Answer text is sent to Google: check this against institutional policy |

### With Docker Compose (one server)

`deploy/` has images for the API and the frontend, and `deploy/compose.yml` runs them with PostgreSQL 17, Qdrant
(with an API key), and Caddy for HTTPS. Only Caddy publishes ports (80 and 443).

```bash
cp deploy/production.env.example deploy/production.env && chmod 600 deploy/production.env   # fill it in
docker compose -f deploy/compose.yml --env-file deploy/production.env up -d --build postgres
docker compose -f deploy/compose.yml --env-file deploy/production.env run --rm backend \
  alembic -c backend/alembic.ini upgrade head                   # a new, empty database only; see "First start"
docker compose -f deploy/compose.yml --env-file deploy/production.env run --rm -it backend \
  python -m backend.app.cli create-admin --email you@college.edu --name "Your Name"
docker compose -f deploy/compose.yml --env-file deploy/production.env up -d --build
```

- The API image is `linux/amd64` (PaddlePaddle 3.3.1 has no Linux ARM wheel). On an ARM computer it runs under
  emulation, slowly.
- The API never migrates by itself, and its start runs the preflight check first: it refuses to start on a database
  behind the current revision.
- `.dockerignore` keeps `.env`, databases, uploaded files and backups out of the images.

## Configuration

Copy `backend/.env.example` to `.env` at the repository root and set at least the values below. Keep `.env` readable
by the service account only (`chmod 600 .env`).

| Variable | Production value |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://snaptix:<new password>@<host>:5432/snaptix` |
| `CORS_ORIGINS` | The exact frontend origin, e.g. `https://snaptix.example.edu` (never `*`) |
| `SESSION_COOKIE_SECURE` | `true` (the default) |
| `GEMINI_API_KEY` | The institution's key |
| `QDRANT_URL`, `QDRANT_API_KEY` | A Qdrant with an API key and a fixed version, not on a public network |
| `STORAGE_DIR` | An absolute path on a backed-up disk |
| `CLAMAV_ADDRESS` | Optional: the ClamAV server that scans uploads ([Virus scan](#virus-scan)). Empty: not scanned |
| `LOG_LEVEL` | `INFO` (never `DEBUG` with real data) |

Delete `FACULTY_API_KEY` and `STUDENT_API_KEY` if an old `.env` still has them: they open nothing, and the server logs
a warning (the names only) until they are gone.

Build the frontend with `NEXT_PUBLIC_API_URL=https://api.snaptix.example.edu npm run build`.

## HTTPS and the reverse proxy

The session cookie is `Secure`, so outside `localhost` the app works only over HTTPS. Put both parts behind a reverse
proxy that terminates TLS, on two hosts of **one site** (the same registrable domain), so the `SameSite=Lax` cookie
is sent: for example `snaptix.example.edu` (frontend) and `api.snaptix.example.edu` (API).

The proxy should:

- redirect HTTP to HTTPS and send `Strict-Transport-Security`;
- limit request bodies to a little over `2 × MAX_UPLOAD_MB` (default 30 MB);
- rate-limit requests per address, `/auth/` most strictly;
- block `/docs`, `/redoc` and `/openapi.json`;
- pass the client address, and only then start Uvicorn with `--forwarded-allow-ips=<proxy address>`, so login limits
  count real addresses instead of the proxy's.

`deploy/Caddyfile` (used by `deploy/compose.yml`) does all of this except per-address rate limits, with certificates
from Let's Encrypt (`CADDY_TLS=<your email>`). For nginx instead, an untested example (API host only):

```nginx
server {
    listen 443 ssl;
    server_name api.snaptix.example.edu;
    # ssl_certificate ...; ssl_certificate_key ...;
    add_header Strict-Transport-Security "max-age=31536000" always;
    client_max_body_size 32m;
    location ~ ^/(docs|redoc|openapi\.json) { return 404; }
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
    }
}
```

## First start

```bash
set -a; source .env; set +a
alembic -c backend/alembic.ini upgrade head
scripts/create-admin.sh admin@example.edu "Admin Name"   # asks for the password; repeat for a second admin
```

Then sign in at `/login`, invite faculty from `/admin`, and let each faculty member create their assessments. Codes
are shown once: hand them over in person or through a private channel, or configure
[email delivery](#email-delivery-of-codes).

## Moving data from before accounts

Data created with the shared keys keeps working, but nobody can open it until it has an owner. **Back up first**
([below](#backups)). Then, with the backend stopped (`scripts/stop.sh`):

1. Rehearse on a copy first: `cp` the backup to a scratch file, run
   `DATABASE_URL=sqlite:////absolute/path/copy.db alembic -c backend/alembic.ini upgrade head` on it, and compare row
   counts with the original. Then `alembic -c backend/alembic.ini upgrade head` on the real one
   (`scripts/start.sh` refuses to start until this is done, and never runs it itself). The account migrations (`0003` to `0005`) only add tables and
   columns; nothing existing is changed or deleted. Check with `alembic ... current`: `0017 (head)`.
   `0006` only lets the AI-mark columns be empty (a failed evaluation proposes no marks); no value changes.
   `0007` adds student settings (all off for existing assessments), the roster table and the uploader column.
   `0008` adds the maximum marks a review was given out of (empty for existing reviews); no value changes.
   `0009` adds the notices to students and the list of questions students see, filled where they see them now.
   `0010` adds when student uploads were interrupted (empty). It prints how many owners must check a deadline.
   `0011` adds the task of each new answer sheet (empty for existing ones), `0012` an empty table.
   `0013` fills in, from the audit log, since when uploads were interrupted; it prints how many deadlines remain to check.
   `0014` adds five empty tables for course plans; no value changes.
   `0015` adds programmes, terms and the PO/PSO method, all empty; no value changes.
   `0016` adds three indexes; `0017` adds assessment weights and target levels, all empty; no value changes. If an upgrade is interrupted on SQLite (power cut, full disk), do not run it
   again on that file: restore the backup of this section and start over.
   Then run `check-marks` and `check-results` (`python -m backend.app.cli ...`, both read-only) and settle what they list.
2. Create the admin (`scripts/create-admin.sh`) and start the backend (`scripts/start.sh`).
3. Invite each faculty member. On `/admin` → **Assessments and members**, make the right person **owner** of each
   existing assessment. Owners then add graders.
4. Invite each student for their roll number: the owner of an assessment with their answer sheet, from the assessment
   page, or an admin. Registration links the existing student record, so published results appear in their account.
5. Remove `FACULTY_API_KEY` and `STUDENT_API_KEY` from `.env`.

Older reviews and audit rows keep the reviewer names they were recorded with; they are not linked to any account.
Answers whose final 0 came from accepting a failed AI evaluation (allowed before `0006`) are flagged on the review
page: have their owner decide those marks with Modify and a comment.

## Moving an existing SQLite database to PostgreSQL

If data was collected on the development SQLite database and the server runs on PostgreSQL, move the rows with
`backend/scripts/migrate_sqlite_to_postgres.py`. It copies **table rows only**: it does not create the schema, and it
does not move Qdrant vectors or the uploaded files on disk (those are separate — re-embed materials, and copy the
storage folder as in [Restoring](#restoring)).

**Back up the SQLite database first** ([below](#backups)). Then, with the backend stopped (`scripts/stop.sh`):

1. Create the target PostgreSQL database and bring it to the current schema, with **no data yet**:
   `DATABASE_URL=postgresql+psycopg://user:pw@host:5432/db alembic -c backend/alembic.ini upgrade head`.
2. Dry-run the copy (writes nothing — it only validates and prints the plan and row counts):

   ```bash
   python -m backend.scripts.migrate_sqlite_to_postgres \
       --source sqlite:////absolute/path/to/database.sqlite3 \
       --target postgresql+psycopg://user:pw@host:5432/db \
       --dry-run
   ```
3. If the plan looks right, run it for real by adding `--yes`.

What the tool guarantees:

- The SQLite source is only read; it is never written.
- The PostgreSQL target must already be at the head revision and have **every table empty**. If any table holds a row,
  the tool refuses and writes nothing, so it cannot overwrite or merge into a live database.
- All inserts run in one transaction. On any error — a bad row, a constraint, or the final per-table row-count check —
  the target rolls back to empty. Source and target are left exactly as they were.

**Not yet verified.** The tool is covered by tests that copy a dataset into a disposable PostgreSQL 16 and check every
row and value round-trips (`backend/tests/test_migrate_sqlite_to_postgres.py`). It has **not** been run against a real
production database or at production scale, and moving uploaded files and re-embedding Qdrant are still manual steps.
Rehearse on a copy of the real data and compare row counts before trusting a live move.

## Backups

`scripts/backup.sh` backs up the database and the uploaded files together, then proves the backup restores:

```bash
scripts/backup.sh                          # to ~/snaptix-backups/<UTC time>/ (or BACKUP_DIR), then verified
scripts/backup.sh --dest /srv/backups --keep 14    # keep the newest 14 made by the tool; others are never touched
scripts/backup.sh verify ~/snaptix-backups/2026-12-23_141353   # check an existing backup again
```

Each backup folder (mode 700, files 600) holds:
- `database.sqlite3` (SQLite, through the online backup API, safe while the API runs) or `database.dump`
  (PostgreSQL, `pg_dump --format=custom`);
- `storage.tar.gz` (`STORAGE_DIR`);
- `manifest.json`, which records the schema revision, the row count and a content fingerprint of every table, the
  SHA-256 of every stored file, and the SHA-256 of both backup files. It holds no row values and no password.

`pg_dump` and `pg_restore` must be the server's major version (a newer `pg_dump` writes settings an older server
refuses). The tool looks in `PG_BIN_DIR`, then `/usr/lib/postgresql/<version>/bin` and Homebrew's `postgresql@<version>`,
then `PATH`, and stops with a clear message if none matches. Without client tools on the computer, when PostgreSQL
runs in Docker: `scripts/pg-tools-from-container.sh <container> <folder>` makes wrappers that run the server's own
tools, then `PG_BIN_DIR=<folder> scripts/backup.sh`. For PostgreSQL the dump and the fingerprints are taken in one snapshot, so a busy server still verifies. The password
reaches `pg_dump` through `PGPASSWORD`, never its command line.

**Verify** restores into a scratch place and compares everything with the manifest. It reports a damaged or altered
file, a missing or changed table, and a missing or changed stored file. SQLite is restored to a temporary copy. For
PostgreSQL, set `RESTORE_CHECK_DATABASE_URL` to an **empty** scratch database: it is refused if it holds tables, and
emptied again afterwards. The live database and `STORAGE_DIR` are never opened for writing.

With Docker Compose (the API image has `pg_dump` 17):

```bash
docker compose -f deploy/compose.yml --env-file deploy/production.env exec backend python -m backend.scripts.backup create
```

**On a schedule.** Run it daily, for example from cron: `15 2 * * * cd /srv/snaptix && scripts/backup.sh --keep 14
>> /var/log/snaptix-backup.log 2>&1`. Copy the folders off the server, encrypted. Keep `.env` (it has the Gemini key
and the database password) separately, encrypted. Qdrant needs no backup: approving an assessment again rebuilds its
vectors.

Backups contain names, answers and marks: restrict them, encrypt them when they leave the server, and decide how long
to keep them.

## Restoring

Which case needs a restore, and what to look at afterwards: [DATABASE_RECOVERY.md](DATABASE_RECOVERY.md).

1. Run `scripts/backup.sh verify <folder>` first: it must pass.
2. Restore to a **new** place, never over the live one:

```bash
# SQLite: a copy
cp <folder>/database.sqlite3 /srv/snaptix/restored.db
# PostgreSQL: into a new, empty database
createdb -U snaptix snaptix_restored && pg_restore -U snaptix -d snaptix_restored --no-owner <folder>/database.dump
# Files: into an empty folder
mkdir /srv/snaptix/restored && tar -xzf <folder>/storage.tar.gz -C /srv/snaptix/restored   # gives restored/storage
```

3. Point a backend at the copy (`DATABASE_URL`, `STORAGE_DIR`), sign in, and open an assessment and an answer sheet.
   Only then switch the live configuration to it.

A restored database still has the sessions it had at backup time; they end by themselves within 12 hours. To end one
account's sessions at once, an admin deactivates and reactivates it (this also revokes the open invitations and reset
codes that account issued).

## Email delivery of codes

Without email, the person who creates an invitation or reset code hands it over themselves. Set `SMTP_HOST`,
`SMTP_FROM` and `APP_URL` (the frontend's address) to also send:
- an invitation, when it names an email address;
- a reset code, to the account's address.

The link carries the code in the URL fragment (`/register#code=...`), so it stays out of web server logs.

- `SMTP_SECURITY=starttls` (default, port 587) or `ssl` (465). Certificates are verified. `none` is refused unless the
  server is on the same computer.
- `SMTP_USERNAME`, `SMTP_PASSWORD` if the server needs a login; `SMTP_TIMEOUT_SECONDS` (default 10).
- The creator still sees the code once, with whether it was emailed. A failed email leaves the invitation usable.
- Codes are never logged. The audit log records `invite.email_emailed` or `invite.email_failed`, without the code.

Not tested against a real mail server yet.

## Virus scan

Off by default: uploads are then **not scanned**, and preflight says so at every start. To switch it on, set
`CLAMAV_ADDRESS` to a ClamAV server (`clamd`): `host:3310`, or `unix:/run/clamav/clamd.ctl` on the same computer. With Docker
Compose, put `CLAMAV_ADDRESS=clamav:3310` in `production.env` and add the profile to every command:

```bash
docker compose -f deploy/compose.yml --env-file deploy/production.env --profile clamav up -d --build
docker compose -f deploy/compose.yml --env-file deploy/production.env --profile clamav exec backend python -m backend.scripts.preflight
```

- ClamAV needs up to 4 GB of memory, and some minutes for its first start. Until it answers, **every upload is refused** with 503
  ("Try again in a few minutes"); everything else works. Monitor it: `/health/ready` does not cover it.
- Its `StreamMaxLength` must be at least `MAX_UPLOAD_MB` (ClamAV's default is 100 MB). Preflight sends it a file of that size.
- `clamd` has no password and no encryption. Never publish its port; keep it on the same host or a private network.
- A refused file is in the log with what was found, the address of the request and the account's id. A false alarm: check the
  file with a second scanner, then have ClamAV ignore that signature (its `.ign2` files) rather than switching the scan off.
- `CLAMAV_TIMEOUT_SECONDS` (default 30) limits the scan of one upload, waiting included.

The Compose profile has not been tried on a server. The scan itself is tested with a real ClamAV by `real-services.yml`.

## Health checks

- `GET /health` returns `{"status": "healthy"}` when the API process is up (liveness; no database query).
- `GET /health/ready` returns 200 `{"status": "ready", ...}` only when the database answers at the current schema
  revision and the storage folder is writable; otherwise 503 with which check failed (`database`: `unavailable` or
  `schema_behind`; `storage`: `unavailable`). Details go to the log only. Point uptime monitoring here; the API image's
  `HEALTHCHECK` uses it.
- `python -m backend.scripts.check_services` tries the configured PaddleOCR, Gemini and Qdrant once with made-up answers, on a
  temporary database and Qdrant collection. Run it after setting or changing a key, a model or a version. It uses a little of
  the Gemini quota. Exit code 0: everything works; 1: something failed; 2: something is not configured and was not checked.
- `python -m backend.scripts.preflight` checks the configuration, database, schema revision, storage folder and admin
  accounts without changing anything; exit code 0 means the API can start. Use it after every upgrade.

## Logs

- The API logs to standard output with time, level and source; Uvicorn adds one line per request. Keep them with the
  process manager (for example systemd's journal) for a fixed period.
- Logged: startup problems (with variable names, never values), failed logins with the address, failures in OCR,
  Gemini and background work. Not logged: passwords, codes, session tokens, answer text (except at `DEBUG`).
- Who did what is in the database's audit log (`GET /assessments/{id}/audit`, and account changes), not in these logs.
- Unexpected errors return a generic message to the browser; the details are only in the log.

## Production readiness checklist

None of these is verified yet.

- [ ] Served over HTTPS, HTTP redirected, HSTS on; the API reachable only through the proxy (`deploy/compose.yml`
  with Caddy does this; tried only on one computer with Caddy's internal certificates).
- [ ] `CORS_ORIGINS` is exactly the frontend origin; `SESSION_COOKIE_SECURE=true`; no role keys left in `.env`.
- [ ] `python -m backend.scripts.check_services` passes on the server, with the real key and Qdrant.
- [ ] PostgreSQL with a new password, not on a public network; Qdrant with an API key and a fixed version.
- [ ] One Uvicorn worker, run as an unprivileged user with a memory limit; `--forwarded-allow-ips` set to the proxy.
- [ ] Proxy limits: body size and `/docs` blocked (in `deploy/Caddyfile`); per-address rate limits need a Caddy
  plugin or another proxy (the API limits logins itself).
- [ ] Backups (`scripts/backup.sh`) run on a schedule, are copied off the server encrypted, and `verify` passes on them.
- [ ] Invitation and reset codes have a private delivery channel: SMTP configured and tried, or handed over in person.
- [ ] At least two admin accounts, so losing one password does not lock everyone out.
- [ ] Gemini use approved for student data; retention periods set for answer sheets, backups and logs.
- [ ] `.env`, `STORAGE_DIR` and backups readable by the service account only.
- [ ] A security review of the deployed system (not only the code), including the proxy and server.
- [ ] `npm audit` and `pip-audit` clean on the deployed versions.
- [ ] Virus scan of uploads switched on and seen refusing the [EICAR test file](https://www.eicar.org/download-anti-malware-testfile/), or
  the decision to run without it written down.
- [ ] Uptime monitoring on `GET /health/ready`, and someone who is told when it fails.

See also [security.md](security.md) for the measures in place and the remaining risks.
