# Running SNAPTIX independently

How to run SNAPTIX for real users: configuration, first start, moving data from before accounts, backups and
restores, logging, and the checklist that must be complete first.

> **Status: not production-ready.** Nothing on this page has been tried on a server yet. HTTPS, backups and restores,
> the delivery of invitation and reset codes, and a security review of the deployed system must each be verified (see
> the [checklist](#production-readiness-checklist)) before real student data is used.

## What runs

| Part | How | Notes |
| --- | --- | --- |
| API | `uvicorn backend.app.main:app --port 8000`, **one worker** | Login limits, background evaluation and the OCR cache are per process |
| Frontend | `cd frontend && npm ci && npm run build && npm run start` | `NEXT_PUBLIC_API_URL` is fixed at build time |
| Database | PostgreSQL 16 | SQLite is for development and demonstrations only |
| Files | `STORAGE_DIR` on local disk | Uploaded materials and answer sheets |
| Vectors | Qdrant (optional) | Rebuilt from approved material by approving again |
| AI | Google Gemini (`GEMINI_API_KEY`) | Answer text is sent to Google: check this against institutional policy |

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

Untested example for nginx (API host only):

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
are shown once: hand them over in person or through a private channel, since there is no email delivery yet.

## Moving data from before accounts

Data created with the shared keys keeps working, but nobody can open it until it has an owner. **Back up first**
([below](#backups)). Then, with the backend stopped (`scripts/stop.sh`):

1. Rehearse on a copy first: `cp` the backup to a scratch file, run
   `DATABASE_URL=sqlite:////absolute/path/copy.db alembic -c backend/alembic.ini upgrade head` on it, and compare row
   counts with the original. Then `alembic -c backend/alembic.ini upgrade head` on the real one
   (`scripts/start.sh` refuses to start until this is done, and never runs it itself). The account migrations (`0003` to `0005`) only add tables and
   columns; nothing existing is changed or deleted. Check with `alembic ... current`: `0007 (head)`.
   `0006` only lets the AI-mark columns be empty (a failed evaluation proposes no marks); no value changes.
   `0007` adds student settings (all off for existing assessments), the roster table and the uploader column.
2. Create the admin (`scripts/create-admin.sh`) and start the backend (`scripts/start.sh`).
3. Invite each faculty member. On `/admin` → **Assessments and members**, make the right person **owner** of each
   existing assessment. Owners then add graders.
4. Invite each student for their roll number: the owner of an assessment with their answer sheet, from the assessment
   page, or an admin. Registration links the existing student record, so published results appear in their account.
5. Remove `FACULTY_API_KEY` and `STUDENT_API_KEY` from `.env`.

Older reviews and audit rows keep the reviewer names they were recorded with; they are not linked to any account.
Answers whose final 0 came from accepting a failed AI evaluation (allowed before `0006`) are flagged on the review
page: have their owner decide those marks with Modify and a comment.

## Backups

Back up three things together, and keep `.env` (it has the Gemini key and the database password) separately and
encrypted. Qdrant needs no backup: approving an assessment again rebuilds its vectors.

**PostgreSQL** (with the Docker Compose service; `pg_dump` works the same against any server):

```bash
docker compose exec -T postgres pg_dump -U snaptix -Fc snaptix > snaptix-$(date +%F).dump
```

**SQLite** (development or demonstrations; safe while the API runs). Keep backups outside the repository:

```bash
mkdir -p ~/snaptix-backups && chmod 700 ~/snaptix-backups
sqlite3 snaptix_dev.db ".backup '$HOME/snaptix-backups/snaptix-$(date +%F_%H%M%S).db'"
sqlite3 ~/snaptix-backups/snaptix-<time>.db "pragma integrity_check; select version_num from alembic_version;"
```

The check must print `ok` and the revision. A plain `cp` is also fine while the API is stopped.

**Uploaded files:**

```bash
tar -czf storage-$(date +%F).tar.gz -C "$(dirname "$STORAGE_DIR")" "$(basename "$STORAGE_DIR")"
```

Backups contain names, answers and marks: restrict them (`chmod 600`), encrypt them when they leave the server, and
decide how long to keep them.

## Restoring

Always try a restore on a **scratch** database first, never over the live one.

```bash
# PostgreSQL: into a new, empty database
docker compose exec -T postgres createdb -U snaptix snaptix_restore
docker compose exec -T postgres pg_restore -U snaptix -d snaptix_restore --no-owner < snaptix-2026-12-23.dump

# SQLite: a copy, opened only by a backend pointed at it
cp snaptix-2026-12-23.db restored.db

# Files: into an empty folder, then point STORAGE_DIR at it
mkdir restored-storage && tar -xzf storage-2026-12-23.tar.gz -C restored-storage
```

Check the restored copy (`alembic ... current`, sign in, open an assessment and an answer sheet), and only then switch
`DATABASE_URL` and `STORAGE_DIR` to it. A restored database still has the sessions it had at backup time; they
end by themselves within 12 hours. To end one account's sessions at once, an admin deactivates and reactivates it (this
also revokes the open invitations and reset codes that account issued).

## Health checks

- `GET /health` returns `{"status": "healthy"}` when the API process is up (it does not query the database).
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

- [ ] Served over HTTPS, HTTP redirected, HSTS on; the API reachable only through the proxy.
- [ ] `CORS_ORIGINS` is exactly the frontend origin; `SESSION_COOKIE_SECURE=true`; no role keys left in `.env`.
- [ ] PostgreSQL with a new password, not on a public network; Qdrant with an API key and a fixed version.
- [ ] One Uvicorn worker, run as an unprivileged user with a memory limit; `--forwarded-allow-ips` set to the proxy.
- [ ] Proxy limits: body size, per-address rate limits, `/docs` and `/openapi.json` blocked.
- [ ] Backups run on a schedule, are encrypted, and a restore to a scratch database has been **tested**.
- [ ] Invitation and reset codes have a private delivery channel (email is not built).
- [ ] At least two admin accounts, so losing one password does not lock everyone out.
- [ ] Gemini use approved for student data; retention periods set for answer sheets, backups and logs.
- [ ] `.env`, `STORAGE_DIR` and backups readable by the service account only.
- [ ] A security review of the deployed system (not only the code), including the proxy and server.
- [ ] `npm audit` and `pip-audit` clean on the deployed versions.

See also [security.md](security.md) for the measures in place and the remaining risks.
