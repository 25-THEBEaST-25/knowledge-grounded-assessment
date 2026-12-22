# Individual accounts: roadmap and progress

Replaces the shared faculty and student keys with individual accounts in five pull requests. Each PR is reviewed and
merged separately; none is merged without the project owner's approval. Security measures and remaining risks are in
[security.md](security.md#individual-accounts).

## Milestones

| # | Milestone | State | Pull request |
| --- | --- | --- | --- |
| 1 | Accounts and sessions: login, logout, password change, database sessions, CSRF, `create-admin` | Merged | #45 |
| 2 | Invitations and sign-up: invitations, registration, password resets, deactivation, case-insensitive roll numbers | Ready for review | #46 |
| 3 | Per-assessment authorization: owners, graders, permissions on every workflow route, audit and review by account | Waiting for decisions below | — |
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

## Decisions needed before milestone 3

1. **Older routes** (`/materials/*`, `/evaluation/*`, `/handwritten/*`). Their `assessment_id` is free text, not an
   assessment in the database, and evaluation traces are kept in one shared store. Proposed: routes that touch no
   assessment (`/materials/types`, `/handwritten/ocr`, `/handwritten/segment`) allowed for any active faculty account;
   routes that name an assessment require it to be a real assessment the caller belongs to; traces remember who created
   them and are shown only to that account.
2. **Recording accounts in audit and review rows.** SQLite cannot add a column with a foreign key to an existing table
   without rebuilding the table. Proposed: add nullable `actor_user_id` and `reviewer_user_id` columns with an index but
   no database-level foreign key (accounts are never deleted, so nothing can point at a missing account), keeping the
   name text as it is for existing rows.

## Remaining technical debt

- Login and code limits are in memory and per process; a restart clears them.
- No overall request rate limit; deploy behind a reverse proxy that has one.
- Safari with the default secure cookie on `localhost` is untested.
- No email service: invitation and reset codes are handed over by the person who creates them.
