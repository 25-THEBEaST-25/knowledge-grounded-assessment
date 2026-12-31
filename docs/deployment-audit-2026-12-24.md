# SNAPTIX architecture and deployment audit, 24 December 2026

> **Status update — 31 December 2026.** This is a point-in-time record of `main` at `713a46e` (24 Dec 2026) and is kept
> unchanged as history. The release line has advanced since. For current, authoritative status see
> [docs/limitations.md](limitations.md) and the completion reports. Of the four BLOCKERs in the executive summary below:
>
> 1. **Published marks can change — RESOLVED.** A published result's answers and marks are now locked
>    (`review_service.refuse_if_published`, `services/content_lock.py`); a correction requires an explicit, audited
>    **unpublish** that tells the student (`POST /submissions/{id}/unpublish`). Verified in code on the release line.
> 2. **No real deployment — still open.** The stack has still run only on development machines; real HTTPS, email,
>    Gemini and in-container OCR remain NOT VERIFIED. Needs a real server.
> 3. **No SQLite → PostgreSQL data-migration tool — still open.** Only Alembic *schema* migrations exist; no tool moves
>    existing row data between engines.
> 4. **No backup schedule or monitoring — partially addressed.** Backups are implemented and verified
>    (`scripts/backup.sh`, `backend/scripts/backup.py`), but scheduling, an off-server copy and failure alerting are
>    still operator tasks, not built in.

Read-only audit of `main` at `713a46e` (merge of PR #55). Nothing was changed, migrated, seeded or deployed. Findings
are classified as:

- **VERIFIED**: confirmed in the source code or by a passing test or command run for this audit (or in CI on this
  commit's code).
- **PARTIALLY VERIFIED**: some evidence exists but validation is incomplete.
- **NOT VERIFIED**: needs an external service, a real deployment or a manual check.
- **BLOCKER**: must be resolved before real faculty and students use it.

Which copy is authoritative: the main checkout is on `main` at `713a46e`, identical to `origin/main`. The second
worktree is on `feat/deployment-prep` at `c7b5bca`, already merged, with identical files. No pull requests are open.

## 1. Executive summary

SNAPTIX is a working, well-tested **single-server** application:
- invite-only accounts with per-assessment ownership;
- faculty material upload and approval;
- student and faculty answer-sheet upload;
- OCR with mandatory faculty confirmation;
- Gemini-proposed marks that are always faculty-reviewed before publishing;
- an audit log, and verified backups.

The access model is enforced on the server for every route, and the tests confirm it.

It is **not yet ready for real users** for four reasons:

1. **BLOCKER: published marks can still change.** After a result is published, faculty can still change a review, and
   the student's visible total changes at once. It is audited, but there is no lock, re-publication step or record of
   what was published (section 9, finding S1). This is a marking-policy decision for the project owner.
2. **BLOCKER: no deployment has run anywhere except one development computer.** The Docker/Caddy stack has run only
   there, with internal certificates. Real Gemini, real email, real HTTPS and OCR inside the container are all NOT
   VERIFIED.
3. **BLOCKER: no tool moves data from SQLite to PostgreSQL.** The existing real data is in SQLite; the production stack
   uses PostgreSQL.
4. **BLOCKER: no backup schedule or monitoring exists yet.** Backups have no scheduler and no off-server copy, and
   nothing alerts anyone when the service fails.

## 2. Actual system architecture

Traced from the code:

```text
Browser ── Next.js 16 app (client components; fetch with credentials: "include" + X-CSRF-Token)
              │  NEXT_PUBLIC_API_URL (fixed at build time)
              ▼
FastAPI (one Uvicorn process)
  middleware (outermost first): CORS → SecurityHeaders → BodySizeLimit → AuthBeforeBody → UnhandledError
  routers: /auth (13 routes) · assessments/submissions/responses (26) · /students/me (3)
           /materials (4) · /evaluation (2) · /handwritten (3, standalone tools) · health, docs
  services: invitations, sessions, passwords (Argon2id) · submission_service, ocr_service (PaddleOCR),
            answer_mapping · orchestrator → text_evaluator → evaluation_service (Gemini)
            rag_service (Qdrant + Gemini embeddings) · review_service · read_models · audit · storage · mailer
  background work: FastAPI BackgroundTasks in the same process; interrupted work is released at startup
              │
              ├── SQLAlchemy 2 → SQLite (development) | PostgreSQL (deployment); Alembic migrations 0001–0007
              ├── STORAGE_DIR (uploaded materials and answer sheets, content-addressed names)
              └── Qdrant (optional; vectors of approved material only)
```

**Assessment lifecycle (VERIFIED in code and tests):**

1. Create the assessment (the creator becomes its owner).
2. Upload the question paper, model answers and rubric. They are parsed, and PDF/DOCX files are parsed in a child
   process with time and memory limits.
3. Approval locks the materials and indexes them in Qdrant if it is configured.
4. A faculty member or the student uploads a sheet. Submissions are refused before approval.
5. OCR moves the sheet to `NEEDS_REVIEW`. Faculty confirm or correct the text.
6. Evaluation: one plan and task per answer, retrieval, then a Gemini rubric decision. An exact-quote check flags
   fabricated evidence. A failed AI evaluation gives no marks.
7. Faculty accept, modify (comment required) or reject each answer.
8. When every answer is reviewed the result is `FINAL`, and publishing makes it visible to the student.

Re-extracting a sheet after any review is refused with 409; probe run for this audit.

**Audit log:**
- VERIFIED: material, plan, evaluation, review, publish, roster, access and account actions are written to `audit_logs`.
- VERIFIED: the payloads carry no codes or passwords (`test_mailer`, `test_backup`).

## 3. Technology stack

| Layer | Stack (from lock and requirements files) |
|---|---|
| Frontend | Next.js 16.4, React, TypeScript, Tailwind; Playwright for browser tests |
| Backend | Python 3.12 (CI 3.13), FastAPI, Uvicorn, SQLAlchemy 2.0, Alembic 1.20, Pydantic 2, argon2-cffi |
| AI / OCR | google-genai (Gemini model `GEMINI_MODEL`, embeddings `EMBEDDING_MODEL`), PaddleOCR 3 / PaddlePaddle 3.3.1, Pillow 13 |
| Retrieval | qdrant-client; Qdrant 1.20.4 |
| Database | SQLite (development), PostgreSQL 16 (CI), 17 (deploy/compose.yml) |
| Proxy | Caddy 2.10 (deploy/Caddyfile) |

## 4. Database architecture and data safety

- **VERIFIED:** 26 tables, Alembic head `0007`.
  - Accounts: `users`, `sessions`, `invites`, `password_resets`.
  - Access: `assessment_members` (owner or grader, `can_publish`) and `assessment_students` (the roster).
  - Structure: subject → assessment → document / question → subquestion → model answer and rubric → criteria.
  - Marking: submission → student response → evaluation plan → task → result, evidence and criterion scores;
    `human_reviews`; `assessment_results`; `audit_logs`.
- **VERIFIED:** migrations upgrade, downgrade to base and upgrade again on PostgreSQL 16. This ran in CI on PR #55 and
  locally on 23 December.
- **VERIFIED, real database (read-only today):** the real development database is SQLite at revision 0007.
  - Integrity check ok, 0 foreign-key violations.
  - Every original column of every table is byte-identical to the backup taken before migration 0007 (row-level hashes).
  - The one published result, its 8 reviews and the 64 audit entries are unchanged since that migration.
- **VERIFIED:** the backup taken before 0007 holds the database, the stored files, a manifest and a private copy of
  the environment file. The tool's own restore check passed.
  - The tool (`scripts/backup.sh`) never writes to the live database or storage.
  - PostgreSQL dumps are taken in the same snapshot as the fingerprints, and the client tools must match the server's
    major version.
- **PARTIALLY VERIFIED: restoring from a backup.** The restore *check* is automated. The manual restore procedure in
  `docs/deployment.md` has not been rehearsed end to end on PostgreSQL.
- **BLOCKER: no SQLite-to-PostgreSQL data migration exists.** The production stack starts empty, and moving the
  existing data needs a reviewed, rehearsed one-off migration (and approval).
- **Risks when switching databases:**
  - The SQLite and PostgreSQL schemas come from the same migrations. The migration tests and CI's PostgreSQL steps check
    the DDL and the access model on PostgreSQL.
  - The **data** move itself (UUIDs, timezone-aware timestamps, JSON columns) is untested.
- **Persistence:** in `deploy/compose.yml` the database, storage, backups and Qdrant are named Docker volumes on the
  same host. There is no off-host copy.

## 5. Authentication and permissions (VERIFIED)

**Accounts and sessions**
- Accounts only, with no shared keys: a request with only an `Authorization` header gets 401.
- Passwords are hashed with Argon2id.
- Registration is by invitation code only. Codes are stored as hashes, single-use and time-limited.
- Sessions are database rows: 2 hours idle, 12 hours at most, and a new token at every sign-in.
- Cookie: `__Host-snaptix_session`, HttpOnly, SameSite=Lax, Secure by default. It becomes non-Secure only if
  `SESSION_COOKIE_SECURE=false`.

**Request checks**
- Every change needs the HMAC-derived `X-CSRF-Token`, and an `Origin` that is in `CORS_ORIGINS`.
- The session and CSRF token are checked **before** the request body is read (`AuthBeforeBodyMiddleware`).

**Who can do what**
- Policies are declared for all 58 routes, and `test_route_policies` fails on any undeclared route: 10 public,
  3 session, 3 staff, 4 admin, 4 student, 15 faculty, 19 assessment-membership.
- Assessment routes resolve the assessment through `access.assessment` or `named_assessment`:
  - non-members get 404;
  - members without the permission get 403;
  - owners manage everything;
  - graders view and grade, and publish only with `can_publish`.
- The legacy `/materials` and `/evaluation` routes also resolve ownership.
- Admins manage accounts and memberships but see no answer sheets or marks.

**Students**
- Students see only their own assessments, approved questions (when the faculty allow it) and published results.
- They upload once while uploads are open.

**Sign-in limits**
- Per address and per account, in memory: 20 wrong passwords per minute per address, 10 per account in 15 minutes.

**Weaknesses**
- **LOW:** the `/handwritten/*` standalone tools are open to any faculty account, with no assessment scope. They can
  call Gemini, so cost is limited only by who holds a faculty account.
- **LOW:** the sign-in throttle lives in memory, per process. It resets on restart and is not shared if more than one
  worker is ever run.

## 6. AI evaluation and knowledge grounding

- **VERIFIED (code and tests, with a fake model):**
  - Each answer is marked against the faculty model answer and the rubric criteria, plus retrieved approved material.
  - The prompt asks for an exact quote of the student's words.
  - `quote_in_answer` flags quotes that are not in the answer (`QUOTE_NOT_IN_ANSWER` forces review).
  - Provenance is stored: model, prompt version and hash, answer hash, retrieval references, OCR confidence.
  - A provider failure gives no marks and requires a person (`test_ai_failures`).
- **VERIFIED:** retrieval returns only approved material of the same assessment, filtered by subquestion scope.
- **DISCREPANCY: "local fallback" (VERIFIED).** The preflight prints "QDRANT_URL not set: retrieval uses the local
  fallback". There is no local fallback: without `QDRANT_URL`, `get_rag()` returns None and every retrieval is
  `UNAVAILABLE`. Marking then uses only the model answer and rubric. The status is stored with the evidence but is not
  a review flag.
  - The local instance runs this way today: `QDRANT_URL` is unset although a Qdrant container is running.
  - `backend/README.md` describes this correctly; only the preflight message is misleading.
- **NOT VERIFIED:**
  - real Gemini responses (earlier attempts returned 503/429);
  - Gemini embeddings;
  - PaddleOCR inside the `linux/amd64` image: its models download on first use and are not kept in a volume;
  - OCR accuracy on real handwriting.

## 7. Deployment architecture (`deploy/`)

**Services**
- `postgres:17`, `qdrant:v1.20.4` (API key required), the API image and the frontend image.
- `caddy:2.10` is the only service that publishes ports (80/443).

**API image**
- `linux/amd64`, because there is no Linux ARM wheel for PaddlePaddle 3.3.1.
- Runs as uid 10001, with `pg_dump` 17 included.
- Runs the preflight before Uvicorn and **never migrates by itself**.
- `HEALTHCHECK` uses `/health/ready`.

**Frontend image**
- `next start`, running as the `node` user.
- `NEXT_PUBLIC_API_URL` is required at build time.

**Caddy**
- Two hosts of one site (app and API), so the SameSite=Lax cookie is sent.
- HSTS on, HTTP redirected, `/docs` and `/openapi.json` return 404, request bodies limited to 32 MB.
- Certificates from Let's Encrypt (`CADDY_TLS=<email>`) or `internal`.

**Container hygiene**
- `.dockerignore` keeps environment files, databases, storage and backups out of images.

**Verification status**

| Status | What |
|---|---|
| PARTIALLY VERIFIED | Local trial on 23 December: built images, ran migrations, readiness 200, HTTPS redirect and HSTS, `__Host-` Secure cookie, CSRF and Origin refusals, CORS limited to the app origin, backup and verify against PostgreSQL 17 inside the image |
| NOT VERIFIED | A real host, public DNS, Let's Encrypt, uploads through the proxy, OCR in the container, memory use under load (`mem_limit: 4g`) |
| BLOCKER | Backups have no scheduler in the stack. Restore checks need a manually created empty scratch database (`RESTORE_CHECK_DATABASE_URL`). Backups sit in a volume on the same host. |
| BLOCKER | Monitoring: logs go to stdout only. Nothing collects them, there are no metrics, and nothing alerts on `/health/ready`. |

**Scaling assumptions:** one worker only. Background tasks, evaluation traces, sign-in limits and the OCR cache all
live in the process; interrupted work is released at startup (`test_process_during_evaluation`).

## 8. Environment variables (names only)

The code reads all of these. In `deploy/compose.yml`, those marked *compose* are set by the stack itself.

| Group | Names |
|---|---|
| Database and storage | `DATABASE_URL` (compose), `STORAGE_DIR` (compose), `BACKUP_DIR` (compose), `RESTORE_CHECK_DATABASE_URL`, `PG_BIN_DIR` |
| Web and sessions | `CORS_ORIGINS` (compose), `APP_URL` (compose), `SESSION_COOKIE_SECURE` (compose), `FORWARDED_ALLOW_IPS` (image command), `NEXT_PUBLIC_API_URL` (frontend build) |
| Gemini | `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_MS`, `GEMINI_MAX_RETRIES`, `EMBEDDING_MODEL`, `MAX_EVALUATION_CONCURRENCY` |
| Retrieval | `QDRANT_URL` (compose), `QDRANT_API_KEY`, `QDRANT_COLLECTION` |
| OCR and review | `OCR_LANG`, `OCR_DEVICE`, `OCR_VERSION`, `OCR_TARGET_LONG_SIDE`, `OCR_CACHE_MAX_ENTRIES`, `OCR_UNCERTAINTY_CONFIDENCE_THRESHOLD`, `OCR_UNCERTAINTY_MIN_ANSWER_CHARS`, `REVIEW_CONFIDENCE_THRESHOLD` |
| Email (optional) | `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TIMEOUT_SECONDS` |
| Limits and logs | `MAX_UPLOAD_MB`, `LOG_LEVEL` |
| Compose only | `APP_HOST`, `API_HOST`, `CADDY_TLS`, `POSTGRES_PASSWORD` |
| Development | `SNAPTIX_SKIP_DOTENV` |

The old `FACULTY_API_KEY` / `STUDENT_API_KEY` are no longer read. The API warns at startup if they are still set
(the local `.env` still has them).

## 9. Security findings

| # | Finding | Class |
|---|---|---|
| S1 | **Published results can change without re-publication.** `review_service.record_review` has no check for publication, and `recompute_submission_result` keeps `published = True`. In a probe on a test database, a MODIFY after publishing changed the student's visible total (6 → 2) at once. Each review is audited (`review.modify`), but there is no lock, no record of the published version and no notice to the student. This conflicts with the project rule "never silently modify published results". The fix is a policy decision: lock after publishing, or require un-publish and re-publish with a reason. | **BLOCKER** (VERIFIED) |
| S2 | No exposed secrets. No environment, database, dump or storage file is tracked or was ever committed. The detect-secrets hits are test fixtures, `.env.example` and README examples, a dev-only placeholder in the local `docker-compose.yml`, and CI's throwaway database password. | VERIFIED |
| S3 | Every route has a declared policy, and ownership is enforced on assessment data (section 5). | VERIFIED |
| S4 | Uploads: allow-list of extensions, content checked against the type, size limits before the body is read, content-addressed names with no path traversal, PDF/DOCX parsed in a child process with limits. Students have no file-download route. | VERIFIED |
| S5 | Sessions and cookies, CSRF, the Origin check and CORS limited to configured origins: tested, and seen over HTTPS in the local trial. | VERIFIED |
| S6 | Dependencies. `npm audit --omit=dev`: 0 vulnerabilities. `pip-audit`: one advisory, GHSA-rr9w-vmjp-9cg9 (Pillow ≤ 13.0.0, `ImageMath`, medium, no fix yet). SNAPTIX does not use `ImageMath`, so it can't be reached; track it until a fix ships. | VERIFIED |
| S7 | `/handwritten/*` lets any faculty account call Gemini without an assessment, which is a cost exposure. | LOW (VERIFIED) |
| S8 | Rate limits cover sign-in and codes only, in memory. There is no general per-address API limit and none at the proxy. | PARTIALLY VERIFIED; BLOCKER for a public host |
| S9 | The evaluation trace store (`orchestrator_service._trace_store`, used by the legacy `/evaluation/evaluate`) has no size limit. It grows until restart. | LOW (VERIFIED) |
| S10 | Pages guard by role in the browser only; there is no Next.js middleware. The API refuses every data request without the right session, which is the intended boundary. | VERIFIED |

## 10. Testing evidence

| Run | Result |
|---|---|
| CI on PR #55 head `c7b5bca` (same files as `main`), run 51340011487 | backend 824 passed / 207 skipped; PostgreSQL concurrency 12 passed; PostgreSQL account, migration and backup step 182 passed (exact gate); frontend, e2e and migrations jobs passed |
| Local, 23 December | Playwright 53 passed, including the full journey (admin invite → faculty → materials → roster → student upload → OCR confirm → AI → review → publish → student view) |
| This audit (SQLite) | `test_route_policies` 60 passed; `test_assessment_access` 91; `test_security_hardening` 52; `test_ai_failures` 24; `test_evidence_provenance` 10; `test_student_portal` 13; `test_backup` 8; `test_readiness` 3; `test_mailer` 6; `test_migrations` 18; `test_process_during_evaluation` 28. Their PostgreSQL variants were skipped, because no test database was running today (they passed in CI). |
| This audit (probes on a temporary test database, not added to the repo) | review after publish changes the visible total (S1); forced re-evaluation after publish keeps faculty marks; forced re-extraction after any review is refused (409) |
| This audit | `npm audit` 0; `pip-audit` 1 (S6); real database read-only check unchanged since migration 0007; running instance `/health/ready` 200 |

**Gaps in the tests**
- No test covers changes after publishing (S1).
- Real Gemini, real SMTP and real OCR inside the container are never exercised (fakes are used by design).

## 11. Production blockers

1. S1: decide and implement the policy for published results.
2. A real host: server, DNS for the app and API hosts, Let's Encrypt certificates, firewall. Needs approval.
3. A reviewed and rehearsed SQLite-to-PostgreSQL data migration for the existing records, with a verified backup first.
   Needs approval.
4. Scheduled backups with an off-host, encrypted copy, plus a provisioned scratch database for restore checks.
5. Monitoring and alerting on `/health/ready`, and collected logs.
6. Per-address rate limiting at the proxy (S8).
7. Real Gemini verified end to end (marks, embeddings and quotas), with a cost limit.
8. OCR verified inside the deployment image on real answer sheets, with the model files kept between restarts.
9. Email (if used): an SMTP account tried end to end. Otherwise a documented way to hand codes over.

## 12. Recommended deployment sequence

1. Decide the S1 policy and implement it with tests (development block).
2. Run the full stack on a staging host with real DNS and TLS. Check readiness, cookies and CORS over the real hosts.
3. Configure Gemini on staging; verify marks, embeddings and quotas on non-student test material.
4. Verify OCR inside the image on sample sheets; add a volume for the model files.
5. Schedule backups (host timer or a sidecar), copy them off the host encrypted, and run a timed restore on staging.
6. Add monitoring and alerting on `/health/ready`, log collection, and proxy rate limits.
7. Write and rehearse the SQLite-to-PostgreSQL migration on a copy. Then, with approval: back up, migrate, and verify
   counts, hashes and published results.
8. Rotate the secrets for production. Remove the old key names from `.env`. Create the first admin through the CLI.
9. A pilot with one assessment and a few students, then general use.

## 13. Already complete (VERIFIED)

**Accounts and access**
- Invite-only accounts for admin, faculty and student, sessions, CSRF, Origin and CORS, Argon2id hashing, sign-in
  limits.
- Per-assessment owners and graders, and 404 for non-members.

**Workflow**
- The assessment lifecycle, from creation to student view, including the student portal (roster, visibility, one
  upload, deadline).
- AI safeguards: no marks on failure, the exact-quote check, provenance and history, mandatory faculty review.
- The audit log.

**Data and operations**
- Migrations 0001 to 0007 on SQLite and PostgreSQL; the real development database at 0007 with existing records
  unchanged.
- The backup and restore-check tool, readiness endpoint, preflight, and start/stop scripts.

**Deployment and tests**
- Docker images and Compose/Caddy files that build and run locally.
- CI with SQLite, PostgreSQL, migrations, frontend and browser jobs.

## 14. Remains unverified

| Status | What |
|---|---|
| NOT VERIFIED | Real Gemini marking and embeddings; real SMTP delivery |
| NOT VERIFIED | OCR inside the image; OCR accuracy on real handwriting |
| NOT VERIFIED | A public HTTPS deployment; Let's Encrypt |
| NOT VERIFIED | Behaviour under concurrent real users and memory limits |
| NOT VERIFIED | Restoring a PostgreSQL production backup by hand; the SQLite-to-PostgreSQL data move |
| PARTIALLY VERIFIED | The local Docker trial (one computer, internal certificates, no OCR or Gemini) |

## 15. Next recommended development task

**Lock published results (S1).** Decide with the project owner whether a published result is frozen, or may be
changed only by un-publishing with a reason and re-publishing. Then enforce it in `review_service` and the API:
- a 409 for reviews on published results;
- an audited un-publish and re-publish;
- tests, including the student view.

It is small, needs no external service, and closes the only finding that could change what students already see.
