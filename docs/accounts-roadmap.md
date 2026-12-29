# Individual accounts: roadmap and progress

Replaced the shared faculty and student keys with individual accounts in five pull requests. Each PR is reviewed and
merged separately; none is merged without the project owner's approval. Security measures and remaining risks are in
[security.md](security.md#individual-accounts).

## Milestones

| # | Milestone | State | Pull request |
| --- | --- | --- | --- |
| 1 | Accounts and sessions: login, logout, password change, database sessions, CSRF, `create-admin` | Merged | #45 |
| 2 | Invitations and sign-up: invitations, registration, password resets, deactivation, case-insensitive roll numbers | Merged | #46 |
| 3 | Per-assessment authorization: owners, graders, permissions on every workflow and older route, audit and review by account | Merged | #47 |
| 4 | Frontend accounts: login, registration, account and admin pages, session-aware requests | Merged | #48 |
| 5 | Switch-over: remove the role keys and connection bars, full security audit | Merged | #49 |

## Milestone 2: what it contains

- Migration `0004` (additive, reversible): `students.roll_key`, `invites.email`, `password_resets`.
- `POST /auth/register`, `/auth/reset-password`, `/auth/invites` (create, list, revoke),
  `/auth/admin/users` (list, deactivate, activate, reset code); `python -m backend.app.cli invite`.
- Roll numbers compared case-insensitively in uploads and student results; control characters refused in roll numbers
  and student names.
- Expired sessions deleted a week after they end.

Tests: 636 backend tests passed on SQLite (83 skipped: PostgreSQL-only tests and the real-OCR test); on PostgreSQL 70 account, invitation and migration tests and 12 concurrency tests;
36 browser tests; migration checked on SQLite and PostgreSQL with every existing value compared, and on a copy of a real
development database.

Found and fixed during the milestone's own review:
- A shared counter for wrong invitation codes would have let ten wrong codes block every registration for 15 minutes.
- Invitation creation checked whether an email had an account before checking permission, so faculty could probe emails.
- Deactivating an account left the invitations and reset codes it had issued usable.

## Milestone 3: what it contains

- `api/access.py`: every workflow route resolves its assessment and checks the caller's membership (owner or grader,
  `can_publish`). Non-members get 404. The role keys keep their unscoped access until milestone 5.
- `GET/POST /assessments/{id}/members`, `DELETE /assessments/{id}/members/{user_id}`. A faculty account that creates
  an assessment becomes its owner; existing assessments get owners only from an admin.
- Students see the record linked to their account; `X-Student-Roll` is ignored for accounts.
- Older routes: with an account, `/handwritten`, `/evaluation` and `/materials` need an assessment the account belongs
  to; traces are scoped to their creator and the assessment's members.
- Migration `0005` (additive, reversible): `audit_logs.actor_user_id`, `human_reviews.reviewer_user_id`, nullable,
  with a foreign key to `users` added without a table rebuild. Existing rows stay NULL with their names unchanged.
- Writes with a session are checked (session, CSRF, Origin) before the request body is read, as writes with the key are.

Decisions taken by the project owner for this milestone: the access rules for the older routes, and nullable account ids
on audit and review rows with names kept as snapshots.

Choices made within those decisions, approved by the project owner:
- Owners may add and remove graders and grant or revoke publishing; only admins assign, change or remove owners. A
  grader publishes only with a right granted by an owner: an admin may revoke it but never grant it.
- Admins are not members of any assessment, so they see titles and members but no answer sheet or mark.
- Graders may process, confirm OCR, evaluate, correct text and review; uploading answer sheets and material is for owners.
- `/handwritten/evaluate`, `/materials/ingest` and `/materials/approve` need ownership: the first and last record the
  request's model answers as approved material of the assessment, which later evaluations retrieve.
- The NO ACTION foreign key is used instead of RESTRICT: both refuse to delete a referenced account, and SQLAlchemy can
  read NO ACTION back from SQLite, so the schema check stays exact.

Found during the milestone's own review: `/handwritten/evaluate` writes the request's model answers into the knowledge
repository as approved material. With the key that stays as it was; with an account it is limited to owners.

## Milestone 4: what it contains

- CORS with credentials for the exact origins in `CORS_ORIGINS` only (default `http://localhost:3000` and
  `http://localhost:8000`); `*`, wildcards, paths and malformed entries are ignored with a warning. CSRF and Origin
  checks on writes, authentication, authorization and rate limits are unchanged.
- Pages: `/login`, `/register` and `/reset-password` (the code is read from the `#code=` fragment and removed from the
  address), `/account` (profile, password change, sign out) and `/admin` (invitations, accounts, reset codes, owners and
  graders of each assessment). Codes are shown once.
- Signed in, the workflow pages use the session and send no key. An assessment page shows its members: owners add
  graders, grant or revoke publishing and invite their students; graders see that uploading and approving are for the
  owner, and the publish button only if they may publish. The older tool pages ask which owned assessment the work is for.
- `GET /assessments/{id}` also returns `my_role`, `can_publish` and `can_manage`, so pages offer only what the server
  would allow; the server still decides every request.
- Without an account the pages work as before with the role keys.

## Milestone 5: what it contains

- The role keys are gone: `api/auth.py` and its throttle are deleted, and every protected route needs an account's
  session. A request with only an `Authorization` header gets 401 with "Shared API keys are no longer accepted"; there
  is no fallback. `FACULTY_API_KEY` and `STUDENT_API_KEY` still set in `.env` open nothing and are named (not shown) in
  a startup warning. `X-Reviewer` and `X-Student-Roll` are not read, and CORS no longer offers them or `Authorization`.
- The frontend has no connection bar and no key storage: a session bar shows who is signed in or links to `/login`,
  and a key left in `localStorage` by an earlier version is deleted on load.
- No migration and no data change: assessments from before accounts get owners from an admin, students are linked by
  their invitation, and older reviews and audit rows keep their names.
- `scripts/demo.sh` and [DEMO.md](DEMO.md): a demonstration on a separate demo database; `demo_seed` refuses any
  database not named as a demo one. [deployment.md](deployment.md): configuration, HTTPS, moving data from before
  accounts, backups and restores, logs, and the production checklist.
- The API's own logs get a time, level and source (`LOG_LEVEL`).
- Tests: every route against no session, an old key, a deactivated account and each role
  (`test_route_policies.py`); keys refused even when still configured (`test_keys_removed.py`); all browser tests sign
  in real accounts.

## Remaining technical debt

- Login and code limits are in memory and per process; a restart clears them. Membership and admin routes need an
  account and are audited, but have no rate limit of their own. Uploads and evaluations are limited per account
  (`usage_limits.py`).
- Evaluation traces and the older knowledge repository are in memory and unbounded; a restart clears them.
- An owner adding a grader learns whether an email belongs to an active faculty account.
- No overall request rate limit; deploy behind a reverse proxy that has one.
- Safari with the default secure cookie on `localhost` is untested; the browser tests use Chromium.
- The older tool pages (`/faculty/assessments`, materials, evaluate) keep their browser-only demo data; only the
  server calls they make are scoped.
- No email service: invitation and reset codes are handed over by the person who creates them.
