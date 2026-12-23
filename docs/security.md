# Security notes

Result of the security hardening and dependency audit of December 2026. SNAPTIX is a prototype: a clean dependency
audit and the measures below do **not** make it production-secure. See [Remaining risks](#remaining-risks).

## Dependency versions

| Package | Before | After | Why |
| --- | --- | --- | --- |
| `next`, `eslint-config-next` | 16.2.12 | 16.4.6 | 16 advisories, 5 critical. 16.4.5 is the first version with all fixes; 16.4.6 is the last patch of that line |
| `sharp` (via Next.js) | 0.34.5 | 0.35.6 | Vulnerable bundled image libraries |
| `postcss` (nested in Next.js) | 8.4.31 | 8.5.23 | File disclosure, XSS |
| `nanoid`, `source-map-js` | 3.3.17, 1.2.1 | 3.3.20, 1.3.0 | Transitive advisories |
| `cross-spawn`, `brace-expansion`, `minimatch`, `js-yaml`, `semver`, `zod`, `typescript-eslint` | see lockfile | see lockfile | Development tools only; never shipped to users |
| `pillow` | 12.3.0 (`<13`) | 13.0.0 (`>=13,<14`) | Decodes uploaded images. 13.x needs Python 3.11 |
| `pypdf` | 6.18.0 | 6.21.4 | Parses uploaded PDFs; first version with all fixes, without the 7.x major upgrade |
| `pyasn1` | 0.6.4 (unpinned) | 0.6.5 (pinned) | Transitive, through `google-genai` |
| `bcrypt`, `mlx`, `openvino`, `openvino-telemetry`, `packaging`, `wheel` | pinned | pins removed | Not imported by the application. Packages that need `packaging` still install it |

React (19.2.4), FastAPI (0.141.1) and Starlette (1.3.1) had no reported advisories and were not changed.

Repeat the audit:

```bash
cd frontend && npm audit                                 # all packages; add --omit=dev for shipped ones
pip install pip-audit && pip-audit                       # inside the backend virtual environment
```

## Application measures

| Risk | Measure | Where |
| --- | --- | --- |
| Students holding or guessing the faculty key; published example keys in use | 503 while the role keys are unset, shorter than 32 characters, guessable, repetitive, or equal or similar to each other. Reason logged at startup, without the key | `api/auth.py` |
| Unlimited key guessing | 20 wrong keys per minute and network address, then 429. Keys that already worked there keep working | `api/auth_throttle.py` |
| Stray space in a configured key refused every request | Surrounding spaces ignored on both sides | `api/auth.py` |
| Tests ran with the developer's real keys, because a service loaded `.env` again | One loader that respects `SNAPTIX_SKIP_DOTENV` | `project_env.py` |
| Non-ASCII key caused HTTP 500 | Compared as bytes; HTTP 401 | `api/auth.py` |
| Request bodies were read completely before the key was checked | Every writing request is refused with 401 before its body is read; HTTP 413 above twice `MAX_UPLOAD_MB` (at least 2 MB) | `http_limits.py` |
| Small PDF declaring a huge page (a 188-byte file used about 2 GB) | Render scale reduced to stay within the OCR image limits | `services/document_worker.py` |
| Rare image formats, where most Pillow advisories are | Only JPEG, PNG and WebP are decoded | `services/ocr_service.py` |
| DOCX that unpacks to a huge size | Refused above 100 MB unpacked | `services/ingestion_service.py` |
| PDF or DOCX built to keep a parser busy (a 64 KB DOCX froze the API for 15 s, a 2 KB PDF rendered for over 2 minutes) | Parsed in a child process without server secrets: 30 s to read text, 120 s to render (30 s for the page view), 2 GB memory on Linux and macOS, two at a time | `services/document_sandbox.py` |
| One slow upload blocked every other request | Uploads run in worker threads | `api/assessments.py`, `api/materials.py` |
| `Infinity` as marks made an assessment unreadable | Refused with 422; validation errors no longer echo submitted values | `api/assessments.py`, `main.py` |
| Overlong names caused HTTP 500 | 422, or the stored file name is shortened | `submission_service.py`, `materials_service.py`, `storage.py` |
| Internal OCR errors shown to the client | Logged; generic message | `services/ingestion_service.py` |
| Marks cached on shared computers; content sniffing | `Cache-Control: no-store` and `X-Content-Type-Options: nosniff` on API responses | `http_limits.py` |
| Clickjacking; unused image optimizer (target of several Next.js advisories) | `frame-ancestors 'none'` and other headers; optimizer disabled | `frontend/next.config.ts` |
| Development database and Qdrant reachable from the network | Published on `127.0.0.1` only | `docker-compose.yml` |

Regression tests: `backend/tests/test_security_hardening.py` and `frontend/e2e/security.spec.ts`.

Reviewed without finding a defect: role checks on every route, hiding of unpublished results, path traversal in
stored file names, generic responses for unhandled errors, CORS (no credentials at the time; credentials are now allowed
for the exact origins in `CORS_ORIGINS` only, see [Individual accounts](#individual-accounts)), and secrets in the
repository.

## Individual accounts

Being added in five pull requests, replacing the role keys (progress: [accounts-roadmap.md](accounts-roadmap.md)). Login,
invitations, registration, administration and per-assessment access exist. Every workflow route accepts a session or
a role key; **the role keys keep their full, unscoped access until they are removed in the fifth step**, so everything
above about them still applies to anyone who holds one.

| Risk | Measure | Where |
| --- | --- | --- |
| Stolen database or backup | Passwords hashed with Argon2id (64 MiB, 3 passes, 4 lanes); session tokens stored as SHA-256 only | `services/passwords.py`, `services/sessions.py` |
| Password guessing | 20 wrong passwords per minute and address, 10 per account in 15 minutes, then 429; no permanent lockout. Each attempt is counted before its password is checked, so simultaneous requests cannot get past the limit. An address where the account logged in during the last 12 hours may still log in; that exemption does not cover the current password at a password change | `api/login_throttle.py` |
| Memory exhaustion by simultaneous logins (40 at once used 2.5 GB) | At most 4 Argon2id checks at a time (about 256 MiB); a request that gets no slot within 0.25 s is answered 503 with `Retry-After: 2` and not counted as a wrong password. 40 simultaneous logins now peak at about 375 MiB for the whole process | `services/passwords.py` |
| Finding out which emails have accounts | One answer for every failed login; an unknown email costs one full Argon2id check against a dummy hash | `api/accounts.py` |
| Session theft by a script | Cookie `HttpOnly`, `SameSite=Lax`, `Path=/`; `Secure` and `__Host-` unless `SESSION_COOKIE_SECURE=false` | `api/accounts.py` |
| Cross-site requests | `X-CSRF-Token` (an HMAC of the session token) on every write with a session, logout and password change included; an `Origin` outside `CORS_ORIGINS` or `Sec-Fetch-Site: cross-site` refused | `api/accounts.py`, `api/access.py` |
| Another site reading responses with the user's cookie | CORS sends `Access-Control-Allow-Credentials` only with an origin that is exactly one of `CORS_ORIGINS` (scheme, host and port; lower case; no path, no wildcard). `*`, wildcard hosts, paths and other malformed entries are ignored with a warning at startup, never widened. Default: `http://localhost:3000,http://localhost:8000` | `origins.py`, `main.py`, `tests/test_cors.py` |
| A script in the page reading the session or codes | The frontend never sees the cookie (HttpOnly) and keeps the CSRF token in memory only. Invitation and reset links carry the code in the `#code=` fragment, which is not sent to any server, and the page removes it from the address bar and history as soon as it is read. Codes are shown once and never stored in the browser | `frontend/app/lib/session.ts` |
| Session fixation, sessions that never end | New token at every login, the earlier one revoked; 2 hours idle, 12 hours at most; logout revokes on the server; a password change ends every session, the one used included, and issues a new cookie; a deactivated account's sessions stop at once | `services/sessions.py` |
| Requests read before any check | `/auth/*` bodies limited to 8 KiB; every other writing request needs the faculty key, or a faculty or admin session with its CSRF token and an allowed Origin, before its body is read | `http_limits.py` |
| A route with no access rule | Every route is listed with its rule, and each rule is tested by calling the route | `tests/test_route_policies.py` |
| Self-registration, chosen roles or roll numbers | Registration needs a single-use invitation; role and roll number come from it, never from the request | `services/invitations.py` |
| One code used twice, one roll number claimed twice | Codes consumed and roll numbers linked by compare-and-set updates, backed by unique indexes; tested with simultaneous requests | `services/invitations.py` |
| Leaked or guessed codes | 256-bit codes stored as SHA-256; expiry; revocation; optional binding to one email; wrong codes limited like wrong passwords, per address and per code (never one shared counter) | `services/invitations.py`, `api/accounts.py` |
| Faculty claiming any student's roll number | A faculty member may invite only for a roll number with a submission in an assessment they own; admins for any | `services/invitations.py` |
| Deactivated or compromised accounts | Deactivation ends every session at once, revokes the open invitations and reset codes the account issued, and does not bring sessions back on reactivation; the last active admin cannot be deactivated | `services/invitations.py` |
| `r001` and `R001` treated as two students | Roll numbers compared by `roll_key` (NFKC, trimmed, case-folded); the first form entered is kept for display | `db/models.py`, migration `0004` |
| One faculty member reading or changing another's assessment (IDOR) | Every route that takes an assessment, submission, response or subquestion id resolves it to its assessment and checks the caller's membership there; non-members get 404, as for an id that does not exist. Ids in the URL, form or body grant nothing | `api/access.py`, `tests/test_assessment_access.py` |
| Graders exceeding their role | Graders view, process, evaluate and review; publishing needs `can_publish`, which only an owner of the assessment grants (an admin may revoke it, never grant it); materials, answer-sheet uploads and members need ownership. Every membership and permission change is audited with the value before and after | `api/access.py`, `api/assessments.py` |
| Admins reading student work | Admins manage accounts and members but are not members, so they get 404 on answer sheets and marks. An admin who adds themselves as a member is in the audit log | `api/access.py`, `api/assessments.py` |
| Guessing ownership for existing data | Nothing is assigned automatically: an assessment created before accounts, or with the faculty key, has no owner until an admin assigns one (audited) | `api/assessments.py` |
| Shared key handing out access | Membership changes need an admin or owner account; the faculty key is refused | `api/access.py` |
| A student reading another student's results | A student account sees only the student record linked to it at registration; `X-Student-Roll` is ignored | `api/assessments.py` |
| Free-text assessment ids on the older routes | With an account, `/handwritten`, `/evaluation` and `/materials` need the id of a real assessment the caller belongs to; `/handwritten/evaluate` and material approval need ownership, because they write approved material that later evaluations retrieve; every question sent must belong to the checked assessment | `api/handwritten.py`, `api/materials.py`, `api/evaluation.py` |
| Evaluation traces shared between faculty | Each trace records its creator and assessment; it is shown only to its creator and the assessment's members. The key sees only key traces, accounts never see them | `services/orchestrator_service.py`, `api/evaluation.py` |
| Claimed reviewer names | For accounts, the reviewer and audit actor are the account (id and name); `X-Reviewer` is ignored. Names stay as historical snapshots | `services/audit.py`, `services/review_service.py` |

Weak passwords are refused: fewer than 15 characters, more than 128, common or repetitive, or containing the user's name
or email. The first admin is created with `python -m backend.app.cli create-admin` (see `backend/README.md`), which
refuses a database not yet migrated to the latest revision.

Admins are trusted: an admin can invite a student for any roll number and could register that account themselves. Every
invitation, registration, link, deactivation, reset code and user listing is in the audit log. An invitation without an
email binding can be used by whoever holds the code: bind faculty invitations to an address where possible.

Audit rows and reviews record the account in `actor_user_id` and `reviewer_user_id` (migration `0005`). These are
nullable: rows from before accounts, and rows made with a role key or the command line, identify nobody, and no
existing row is matched to an account by its name, because a name is no proof of identity. The names stay as they were,
as snapshots of who acted then. Both columns have a foreign key to `users`, so an account they name cannot be deleted;
accounts are deactivated, never deleted (no route deletes one), and ids are random UUIDs, so an id is never reused.
Audit rows and reviews are never deleted or updated by the application.

Not yet done: the frontend login, and removal of the role keys.

## Remaining risks

- **Shared role keys.** Anyone with the student key can read any roll number's published results, and reviewer names
  are self-declared. One leaked key exposes the whole role, and keys can only be changed by editing the environment.
- **Keys in `localStorage`.** Any script injected into the frontend could read them. The Content Security Policy does
  not restrict scripts.
- **Rate limiting covers wrong keys only.** Uploads and paid Gemini calls are not throttled. The counters are per process and
  in memory. Everyone behind one address shares the limit, so one person there can block *new*
  sign-ins for as long as they keep trying wrong keys.
  Uvicorn trusts `X-Forwarded-For` from 127.0.0.1, so programs on the server itself can avoid the limit; behind a proxy on
  another host, set `--forwarded-allow-ips`, or all users count as one address.
- Accepted uploads are held in memory.
- **Pillow and PaddleOCR run inside the API process**, so a bug in them would affect the whole server. PDF and DOCX parsers run
  in a child process, but with the same user rights: it limits time and memory, not file or network access. On Windows only
  the time limit applies.
- **The key check is a set of simple rules**, not proof of randomness: generate keys, do not invent them.
- **Git history is public and permanent.** A file that is cleaned or deleted later stays readable in earlier commits and clones.
- Text containing a NUL character in an assessment title or file name is answered with HTTP 500 on PostgreSQL (generic
  message, nothing is stored).
- **Uploaded answer sheets are stored unencrypted** and have no retention period.
- **Answer text and reference material are sent to Google Gemini.** Check this against institutional policy before
  using real student data.
- `/docs` and `/openapi.json` are public and describe the API.
- `docker-compose.yml` uses `qdrant/qdrant:latest`, a public development password, and Qdrant without an API key.
- Only direct Python dependencies (and `pyasn1`) are pinned, so transitive versions can differ between installations.
- The audits cover known advisories on the day they were run. CI does not repeat them.

## Local file permissions

Files are created readable by every account on the computer. On a shared or multi-user computer, restrict them (macOS and
Linux, from the repository root):

```bash
chmod 600 .env                    # keys
chmod 600 snaptix_dev.db          # names, answers and marks
chmod -R go-rwx storage           # uploaded answer sheets
ls -l .env snaptix_dev.db         # expected: -rw-------
```

These commands change access only, not contents. `.env`, `*.db`, `*.sqlite*`, `storage/`, `*.pem` and `*.key` are git-ignored,
but an ignored file can still be added with `git add -f`. Photos contain the place and time they were taken: remove that
(EXIF) before committing a sample.

## Before any deployment

1. Serve frontend and API over HTTPS behind a reverse proxy with rate limits and a request size limit.
2. Use long random keys and set `CORS_ORIGINS` to the exact frontend origin (never `*`).
3. Set a new PostgreSQL password, a Qdrant API key and a fixed Qdrant version; keep both off public networks.
4. Run the API as an unprivileged user with a memory limit, and only one Uvicorn worker.
5. Restrict access to `STORAGE_DIR`, backups and `.env` (`chmod 600 .env`).
6. Block `/docs` and `/openapi.json` at the proxy.

## Larger changes, proposed separately

- Per-user accounts or institutional single sign-on, with each student bound to their own roll number. This is needed
  before real results are published.
- Server-side sessions in `HttpOnly` cookies instead of keys in `localStorage`, and a nonce-based script policy.
- A worker service without file and network access for parsing files and OCR.
- A hashed Python lockfile and scheduled dependency audits in CI.
