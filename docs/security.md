# Security notes

Result of the security hardening and dependency audit of December 2026. SNAPTIX is a prototype: a clean dependency
audit and the measures below do **not** make it production-secure. See [Remaining risks](#remaining-risks), the latest
[audit](SECURITY_AUDIT.md), the [threat model](THREAT_MODEL.md) and [what to do when something goes wrong](INCIDENT_RESPONSE.md).

## Dependency versions

| Package | Before | After | Why |
| --- | --- | --- | --- |
| `next`, `eslint-config-next` | 16.2.12 | 16.4.6 | 16 advisories, 5 critical. 16.4.5 is the first version with all fixes; 16.4.6 is the last patch of that line |
| `sharp` (via Next.js) | 0.34.5 | 0.35.6 | Vulnerable bundled image libraries |
| `postcss` (nested in Next.js) | 8.4.31 | 8.5.23 | File disclosure, XSS |
| `nanoid`, `source-map-js` | 3.3.17, 1.2.1 | 3.3.20, 1.3.0 | Transitive advisories |
| `cross-spawn`, `brace-expansion`, `minimatch`, `js-yaml`, `semver`, `zod`, `typescript-eslint` | see lockfile | see lockfile | Development tools only; never shipped to users |
| `pillow` | 12.3.0 (`<13`) | 13.0.0 (`>=13,<14`) | Decodes uploaded images. 13.x needs Python 3.11 |
| `pypdf` | 6.18.0, then 6.21.4 | 7.2.0 | Parses uploaded PDFs. 7.2.0 fixes GHSA-vxwm-8m4v-3m2w (memory use on crafted PDFs); the whole backend suite passes on it |
| `pyasn1` | 0.6.4 (unpinned) | 0.6.5 (pinned) | Transitive, through `google-genai` |
| `bcrypt`, `mlx`, `openvino`, `openvino-telemetry`, `packaging`, `wheel` | pinned | pins removed | Not imported by the application. Packages that need `packaging` still install it |

React (19.2.4), FastAPI (0.141.1) and Starlette (1.3.1) had no reported advisories and were not changed.

Open advisory (December 2026): Pillow 13.0.0 has GHSA-rr9w-vmjp-9cg9 (a crash in `ImageMath` division) with no fixed
version yet. SNAPTIX never calls `ImageMath`, PaddleOCR does not load it, and the crafted TIFF it needs
is refused, so it is not affected. A test fails if that changes. 13.0.0 is the newest release (checked on 29 December 2026);
upgrade when a fix is released.

Repeat the audit:

```bash
cd frontend && npm audit                                 # all packages; add --omit=dev for shipped ones
pip install pip-audit && pip-audit                       # inside the backend virtual environment
```

## Application measures

| Risk | Measure | Where |
| --- | --- | --- |
| Shared faculty and student keys: one leaked key exposed a whole role, and a student key read any roll number's results | Removed: individual accounts only. A request with only an `Authorization` header is refused with 401; `FACULTY_API_KEY` and `STUDENT_API_KEY` still set in `.env` are named in a startup warning (never their values) and open nothing | `api/access.py`, `main.py`, `tests/test_keys_removed.py` |
| Tests ran with the developer's real keys, because a service loaded `.env` again | One loader that respects `SNAPTIX_SKIP_DOTENV` | `project_env.py` |
| Non-ASCII `Authorization` header caused HTTP 500 | HTTP 401 | `api/access.py` |
| Request bodies were read completely before the caller was checked | Every writing request without a staff session and its CSRF token is refused before its body is read; HTTP 413 above twice `MAX_UPLOAD_MB` (at least 2 MB) | `http_limits.py` |
| Text made to slow down a pattern (hundreds of spaces after a "Q", long runs of digits): matching holds up the whole server | A run of spaces counts as one while question numbers are looked for; every step that reads a sheet or a rubric is tested with hostile texts of 200,000 characters | `services/question_numbers.py`, `tests/test_question_numbers.py` |
| Small PDF declaring a huge page (a 188-byte file used about 2 GB) | Render scale reduced to stay within the OCR image limits | `services/document_worker.py` |
| Rare image formats, where most Pillow advisories are | Only JPEG, PNG and WebP are decoded | `services/ocr_service.py` |
| DOCX that unpacks to a huge size | Refused above 100 MB unpacked; its pictures are checked for size before they are decoded, and linked ones are never fetched | `services/docx_utils.py`, `services/document_worker.py` |
| PDF or DOCX built to keep a parser busy (a 64 KB DOCX froze the API for 15 s, a 2 KB PDF rendered for over 2 minutes) | Parsed in a child process without server secrets: 30 s to read text, 120 s to render (30 s for the page view), 2 GB memory on Linux and macOS, two at a time | `services/document_sandbox.py` |
| One slow upload blocked every other request | Uploads run in worker threads. One never waits for an upload to, or an approval of, another assessment, except that scanned material is read one file at a time | `api/assessments.py`, `api/materials.py` |
| A script, a retry loop or a stolen session could upload files or start paid AI calls without end | One account may start 600 uploads, readings and evaluations an hour (students: 30 uploads), then 429; counted before the body is read. `HEAVY_REQUESTS_PER_HOUR`, `STUDENT_UPLOADS_PER_HOUR` | `usage_limits.py`, `tests/test_usage_limits.py` |
| A file with a virus is uploaded, and faculty download and open it | Optional: with `CLAMAV_ADDRESS` set, ClamAV scans every file of every upload before it is parsed or stored. A harmful file is refused (422), and so is one without a clear answer: scanner unreachable, too slow, cut off, or file over its limit (503). Nothing is stored, and a student can still upload. The log gets the finding and the account, never the file name. **Without the setting nothing is scanned**, and preflight says so | `malware_scan.py`, `tests/test_malware_scan.py` |
| Stored answer sheets could be read by other accounts of the computer | New files are created for the server's account only (0600, folders 0700) | `services/storage.py` |
| Photos of answer sheets held where, when and with which device they were taken | Removed before a JPEG, PNG or WebP is stored, also inside Word and PDF files, and again when an older sheet is served; the picture itself is copied unchanged | `services/photo_metadata.py`, `tests/test_photo_metadata.py` |
| A failed database write put names or answers in the log | Values are left out of database errors (PostgreSQL may still name the value that broke a unique rule) | `db/session.py` |
| Looking through a PDF drew all its pages for each one shown | Only the page asked for is drawn | `api/assessments.py` |
| `/docs` and `/openapi.json` describe the API to anyone | Off unless `API_DOCS=true`; also blocked by `deploy/Caddyfile` | `main.py` |
| `Infinity` as marks made an assessment unreadable | Refused with 422; validation errors no longer echo submitted values | `api/assessments.py`, `main.py` |
| Overlong names caused HTTP 500 | 422, or the stored file name is shortened | `submission_service.py`, `materials_service.py`, `storage.py` |
| A NUL or half of an emoji (a lone surrogate) in any text caused HTTP 500, on the public sign-in too | Refused with 422 in every JSON body; other values that PostgreSQL refuses are answered with 422 | `schemas/request_body.py`, `main.py` |
| Internal OCR errors shown to the client | Logged; generic message | `services/ingestion_service.py` |
| Marks cached on shared computers; content sniffing | `Cache-Control: no-store` and `X-Content-Type-Options: nosniff` on API responses | `http_limits.py` |
| A script that gets into a page through an answer, a name or a fault acts as the person signed in | Every page has a Content Security Policy of its own: only scripts with its random nonce or from the site's own files run, and a page may connect only to itself and the API | `frontend/proxy.ts`, `frontend/e2e/security.spec.ts` |
| Clickjacking; unused image optimizer (target of several Next.js advisories) | `frame-ancestors 'none'` and other headers; optimizer disabled | `frontend/proxy.ts`, `frontend/next.config.ts` |
| Development database and Qdrant reachable from the network | Published on `127.0.0.1` only | `docker-compose.yml` |

Regression tests: `backend/tests/test_security_hardening.py` and `frontend/e2e/security.spec.ts`.

Reviewed without finding a defect: role checks on every route, hiding of unpublished results, path traversal in
stored file names, generic responses for unhandled errors, CORS (no credentials at the time; credentials are now allowed
for the exact origins in `CORS_ORIGINS` only, see [Individual accounts](#individual-accounts)), and secrets in the
repository.

## Individual accounts

Every protected route needs an individual account's session; the shared role keys were removed (history:
[accounts-roadmap.md](accounts-roadmap.md)). There is no fallback: no session means 401, whatever else the request
carries.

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
| Requests read before any check | `/auth/*` bodies limited to 8 KiB; every other writing request needs a faculty or admin session with its CSRF token and an allowed Origin before its body is read | `http_limits.py` |
| A route with no access rule | Every route is listed with its rule, and each rule is tested by calling the route | `tests/test_route_policies.py` |
| Self-registration, chosen roles or roll numbers | Registration needs a single-use invitation; role and roll number come from it, never from the request | `services/invitations.py` |
| One code used twice, one roll number claimed twice | Codes consumed and roll numbers linked by compare-and-set updates, backed by unique indexes; tested with simultaneous requests | `services/invitations.py` |
| Leaked or guessed codes | 256-bit codes stored as SHA-256; expiry; revocation; optional binding to one email; wrong codes limited like wrong passwords, per address and per code (never one shared counter) | `services/invitations.py`, `api/accounts.py` |
| Faculty claiming any student's roll number | A faculty member may invite only for a roll number on the roster of, or with a sheet in, an assessment they own, and in no assessment they do not own (otherwise an owner could claim another course's student and read their results); checked again when the code is used; admins for any | `services/invitations.py` |
| Deactivated or compromised accounts | Deactivation ends every session at once, revokes the open invitations and reset codes the account issued, and does not bring sessions back on reactivation; the last active admin cannot be deactivated | `services/invitations.py` |
| `r001` and `R001` treated as two students | Roll numbers compared by `roll_key` (NFKC, trimmed, case-folded); the first form entered is kept for display | `db/models.py`, migration `0004` |
| One faculty member reading or changing another's assessment (IDOR) | Every route that takes an assessment, submission, response or subquestion id resolves it to its assessment and checks the caller's membership there; non-members get 404, as for an id that does not exist. Ids in the URL, form or body grant nothing | `api/access.py`, `tests/test_assessment_access.py` |
| Graders exceeding their role | Graders view, process, evaluate and review; publishing needs `can_publish`, which only an owner of the assessment grants (an admin may revoke it, never grant it); materials, answer-sheet uploads and members need ownership. Every membership and permission change is audited with the value before and after | `api/access.py`, `api/assessments.py` |
| Another faculty member reading or changing a course plan | Subjects are shared by code, plans are not: every plan route looks the plan up by its id **and** its owner, so graders, co-owners of the same assessments and other faculty get 404; admins and students 403. Outcomes and questions named in a request must belong to that plan and to an assessment its owner owns now | `services/course_plans.py`, `api/analytics.py`, `tests/test_course_plans_api.py` |
| Figures that outlive the right to see them | Attainment is calculated at each request from assessments the plan's owner owns at that moment, and only from published results of current sheets. It gives counts and levels, no student names or roll numbers; nor do the audit rows of a plan. Names and marks are only in the student list and its CSV report, for the plan's owner; every download is in the audit log | `services/attainment.py`, `tests/test_attainment.py` |
| A name or roll number that a spreadsheet runs as a formula (CSV injection) | In the CSV reports a text starting with `=`, `+`, `-`, `@` (also full-width), a tab or a line break gets an apostrophe in front; every text is quoted | `services/report_csv.py`, `tests/test_class_results.py` |
| Admins reading student work | Admins manage accounts and members but are not members, so they get 404 on answer sheets and marks. An admin who adds themselves as a member is in the audit log | `api/access.py`, `api/assessments.py` |
| Guessing ownership for existing data | Nothing is assigned automatically: an assessment created before accounts (with the former shared key) has no owner until an admin assigns one (audited) | `api/assessments.py` |
| A student reading another student's results | A student account sees only the student record linked to it at registration, in its results and in its progress; `X-Student-Roll` is ignored | `api/assessments.py`, `services/attainment.py` |
| Free-text assessment ids on the older routes | `/handwritten`, `/evaluation` and `/materials` need the id of a real assessment the caller belongs to; `/handwritten/evaluate` and material approval need ownership, because they write approved material that later evaluations retrieve; every question sent must belong to the checked assessment | `api/handwritten.py`, `api/materials.py`, `api/evaluation.py` |
| Evaluation traces shared between faculty | Each trace records its creator and assessment; it is shown only to its creator and the assessment's members; a trace stored without an owner, to nobody | `services/orchestrator_service.py`, `api/evaluation.py` |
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

## Remaining risks

- **No SSO or multi-factor sign-in.** Invitation and reset codes are handed over by whoever creates them, so that channel
  must be private. If a mail server is configured (`SMTP_HOST`), they are emailed too: whoever reads that mailbox can use
  them. A stolen password works until it is changed or the account is deactivated.
- **A script inside the frontend's own files could act as the signed-in user**, for example from a harmful npm package. It cannot read the
  HttpOnly cookie, but it could send requests with it. A script injected into a page is stopped by the Content Security Policy; styles are not.
- **Rate limits are per process and in memory**: a restart clears them. They cover wrong passwords and codes, and uploads,
  readings and evaluations per account. Membership changes and reading are not limited, and there is no limit for all accounts
  together. Everyone behind one address shares the address limit, so one
  person there can delay *new* sign-ins for as long as they keep trying wrong passwords.
  Uvicorn trusts `X-Forwarded-For` from 127.0.0.1, so programs on the server itself can avoid the limit; behind a proxy on
  another host, set `--forwarded-allow-ips`, or all users count as one address.
- Accepted uploads are held in memory.
- **Pillow and PaddleOCR run inside the API process**, so a bug in them would affect the whole server. PDF and DOCX parsers run
  in a child process, but with the same user rights: it limits time and memory, not file or network access. On Windows only
  the time limit applies.
- **Git history is public and permanent.** A file that is cleaned or deleted later stays readable in earlier commits and clones.
- **Uploaded answer sheets are stored unencrypted** and have no retention period.
- **An uploaded Word sheet can be downloaded by faculty as it is.** It is always sent as a download, never shown by the
  site. Without `CLAMAV_ADDRESS` nothing has scanned it: open it in Word's protected view.
- **The virus scan is off by default, and finds only what ClamAV knows.** A clean result is no guarantee. Files stored before it
  was switched on are not scanned, and neither is a stored file again when newer signatures arrive. ClamAV reports a file
  whose contents exceed its own limits (`MaxFileSize`, `MaxScanSize`, `MaxRecursion`) as clean unless its `AlertExceedsMax` is
  on. The connection to it is not encrypted: keep it on the same host or a private network.
- **Answer text and reference material are sent to Google Gemini**, and pictures of answers too if
  `VISUAL_EVALUATION_ENABLED` is switched on (off by default). The student's name and roll number, labelled numbers, e-mail
  addresses and phone numbers are taken out first, and text above the first question number is never sent
  ([ai-workflow.md](ai-workflow.md#what-the-ai-provider-is-told-about-the-student)). This reduces what is sent and guarantees nothing: a nickname, a
  badly misread name, or a signature in a picture can remain. The older routes `/evaluation/evaluate` and `/handwritten/evaluate` do not know who the student is
  and only find labelled names and numbers. Google may use what is sent on a **free** key to improve its products: use a paid
  key for students' work, and check all of this against institutional policy.
- **A faculty member can claim a roll number before any other course has it.** They put it on their own roster, invite it and
  register the account themselves; a sheet uploaded later in another course then belongs to that account, whose holder can
  read its published result. Every step is in the audit log, and the roster shows that the roll number has an account.
  `STUDENT_INVITES_BY_FACULTY=false` closes this: only admins then invite students. Whether to switch it is the owner's
  decision.
- **Faculty can find out the name behind a roll number**, and whether it has an account, by adding it to their own roster.
  The addition is in the audit log.
- Camera metadata is not removed from a photo that a PDF program compressed a second time, and the document properties of PDF
  and Word files (such as the author) stay. Sheets stored before December 2026 keep it on disk and in backups.
- `docker-compose.yml` (development only) uses a public password, and Qdrant without an API key.
- `requirements.txt` pins direct Python dependencies. The transitive ones are fixed only if you install with
  `-c backend/requirements.lock`, as the instructions and CI do.
- Known advisories are looked for every Monday and when a dependency changes (`.github/workflows/dependencies.yml`). It reports
  only what has been published, and GitHub runs the weekly check only from the default branch.
- If the database fails while an upload is being recorded, the stored file can stay behind without a record. Nobody can
  open it through SNAPTIX, and nothing deletes it.

## Local file permissions

Stored answer sheets, and databases and logs that `scripts/start.sh` or `scripts/demo.sh` create, are for the server's account
only. `.env` and older files are not. On a shared or multi-user computer, restrict them (macOS and Linux, from the repository
root):

```bash
chmod 600 .env                    # Gemini key, database password
chmod 600 snaptix_dev.db          # names, answers and marks
chmod -R go-rwx storage           # answer sheets stored before December 2026; newer ones are private already
ls -l .env snaptix_dev.db         # expected: -rw-------
```

These commands change access only, not contents. `.env`, `*.db`, `*.sqlite*`, `storage/`, `*.pem` and `*.key` are git-ignored,
but an ignored file can still be added with `git add -f`. Photos contain the place and time they were taken: remove that
(EXIF) before committing a sample.

## Before any deployment

1. Serve frontend and API over HTTPS behind a reverse proxy with rate limits and a request size limit.
2. Set `CORS_ORIGINS` to the exact frontend origin (never `*`), keep `SESSION_COOKIE_SECURE=true`, and delete any
   leftover `FACULTY_API_KEY` and `STUDENT_API_KEY` from `.env`.
3. Set a new PostgreSQL password, a Qdrant API key and a fixed Qdrant version; keep both off public networks.
4. Run the API as an unprivileged user with a memory limit, and only one Uvicorn worker.
5. Restrict access to `STORAGE_DIR`, backups and `.env` (`chmod 600 .env`).
6. Leave `API_DOCS` off, and block `/docs` and `/openapi.json` at the proxy too.

The full checklist, with backups and restores: [deployment.md](deployment.md).

## Larger changes, proposed separately

- Institutional single sign-on and multi-factor sign-in.
- A nonce-based script policy.
- A worker service without file and network access for parsing files and OCR.
- A Python lockfile with hashes.
