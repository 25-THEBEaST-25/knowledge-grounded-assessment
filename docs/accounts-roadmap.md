# Individual accounts: roadmap and progress

Replaces the shared faculty and student keys with individual accounts in five pull requests. Each PR is reviewed and
merged separately; none is merged without the project owner's approval. Security measures and remaining risks are in
[security.md](security.md#individual-accounts).

## Milestones

| # | Milestone | State | Pull request |
| --- | --- | --- | --- |
| 1 | Accounts and sessions: login, logout, password change, database sessions, CSRF, `create-admin` | Merged | #45 |
| 2 | Invitations and sign-up: invitations, registration, password resets, deactivation, case-insensitive roll numbers | Ready for review | #46 |
| 3 | Per-assessment authorization: owners, graders, permissions on every workflow and older route, audit and review by account | Ready to merge after #46 | #47 |
| 4 | Frontend accounts: login, registration, account and admin pages, session-aware requests | Not started | — |
| 5 | Switch-over: remove the role keys and connection bars, full security audit | Not started | — |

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

Depends on milestone 2: the branch is built on #46, so its diff includes #46 until that is merged. Merge #46 first.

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

## Remaining technical debt

- Login and code limits are in memory and per process; a restart clears them. Membership and admin routes need an
  account and are audited, but have no rate limit of their own.
- Evaluation traces and the older knowledge repository are in memory and unbounded; a restart clears them.
- An owner adding a grader learns whether an email belongs to an active faculty account.
- No overall request rate limit; deploy behind a reverse proxy that has one.
- Safari with the default secure cookie on `localhost` is untested.
- No email service: invitation and reset codes are handed over by the person who creates them.
