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
stored file names, generic responses for unhandled errors, CORS (no credentials), and secrets in the repository.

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
- Text containing a NUL character in a title, roll number or file name is answered with HTTP 500 on PostgreSQL (generic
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
