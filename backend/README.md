# SNAPTIX Backend (FastAPI)

The backend serves the database-backed assessment workflow and the earlier standalone OCR/evaluation tools.
For the design, see [docs/architecture.md](../docs/architecture.md); for the workflow, see
[docs/assessment-workflow.md](../docs/assessment-workflow.md).

> **Run every command from the repository root.** The app is imported as `backend.app...`, and
> `backend/alembic.ini` uses paths relative to the root.

---

## 1. Requirements

| Requirement | Notes |
| --- | --- |
| Python 3.11–3.13 (not 3.14+) | CI uses 3.13; Pillow 13 and NumPy 2.3 need 3.11, PaddlePaddle 3.3.1 supports up to 3.13 — on 3.14+ the install fails for lack of wheels, so build the venv with `python3.12`/`python3.13` |
| Docker with Compose | Optional: for local PostgreSQL and Qdrant |
| A Gemini API key | Required for evaluation and embeddings |

## 2. Virtual environment and dependencies

```bash
python3 -m venv backend/.venv              # python3 must be 3.11-3.13; on 3.14+ use python3.12/python3.13 here
source backend/.venv/bin/activate          # Windows: backend\.venv\Scripts\activate
pip install -r backend/requirements.txt -c backend/requirements.lock
pip install -r backend/requirements-dev.txt   # adds pytest and httpx for the test suite
```

`requirements.txt` includes PaddlePaddle and PaddleOCR (about 1 GB). If they are not installed the API still
starts, and OCR returns HTTP 503 or marks the submission `FAILED` with an explanation. PaddleOCR downloads its
models to `~/.paddlex/official_models` on first use, so the first OCR request is slow.

After pulling changes to `requirements.txt`, run the two `pip install` commands again: an existing environment keeps
its old, possibly vulnerable versions. See [docs/security.md](../docs/security.md).

## 3. Environment configuration

The API loads **`<repository root>/.env`** at startup (`backend/app/main.py`). Variables already set in the
shell take precedence. Start from the template:

```bash
cp backend/.env.example .env
```

Then set at least `GEMINI_API_KEY` and `DATABASE_URL`, and `CORS_ORIGINS` if the frontend is not at
`http://localhost:3000`. Sign-in is by individual accounts (section 9); a `.env` from before accounts may still have
`FACULTY_API_KEY` and `STUDENT_API_KEY`: delete both lines, they open nothing.

**Alembic and `backend/scripts/demo_seed.py` do not read `.env`.** Export it into your shell before running them:

```bash
set -a; source .env; set +a
```

*Alternative:* keep the file at `backend/.env` instead and always export it before starting anything
(`set -a; source backend/.env; set +a`). The API does not load `backend/.env` by itself.

Never commit `.env`; it is ignored by `.gitignore`. Run `chmod 600 .env` so that only you can read it. Only `backend/.env.example` is tracked, without keys.

### Key variables

`backend/.env.example` is the authoritative list, with comments for each setting.

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | — | Gemini generation and embeddings |
| `GEMINI_MODEL` | `gemini-3.6-flash` | Generation model; override if unavailable for your project |
| `GEMINI_TIMEOUT_MS` | `60000` | Per-request timeout |
| `GEMINI_MAX_RETRIES` | `2` | Extra attempts for transient 429/5xx/timeout errors only; clamped to 0–5 |
| `SECOND_READING_ENABLED` | `true` | Assessment workflow: Gemini reads each answer twice and rules compare the readings; if they differ there are no AI marks. Twice the calls. `false`: one reading |
| `EMBEDDING_MODEL` | `gemini-embedding-001` | Embedding model for RAG |
| `DATABASE_URL` | SQLite fallback | `postgresql+psycopg://user:pass@host:5432/db` |
| `QDRANT_URL` | unset | Unset means retrieval is reported `UNAVAILABLE` |
| `QDRANT_API_KEY` | empty | Only for secured Qdrant deployments |
| `QDRANT_COLLECTION` | `snaptix_approved_material` | Collection for approved-material vectors |
| `LOG_LEVEL` | `INFO` | Level of the application's own logs. `DEBUG` logs Gemini responses, which contain student answers: never with real data |
| `SESSION_COOKIE_SECURE` | `true` | Keep `true`: the session cookie is `Secure` and `__Host-`. `false` only for a browser that refuses Secure cookies on plain `http://localhost` |
| `STORAGE_DIR` | `./storage` | Root for uploaded files (relative to the working directory) |
| `MAX_UPLOAD_MB` | `15` | Upload size limit; any request above twice this is refused with 413 |
| `CONF_HIGH`, `CONF_REVIEW_RECOMMENDED`, `CONF_OCR_FLAG` | `0.90`, `0.75`, `0.80` | Provisional workflow confidence thresholds |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:8000` | Comma-separated frontend origins, each exactly `scheme://host[:port]`. Only these may send the session cookie (credentials); `*` and malformed entries are ignored with a warning |
| `OCR_*`, `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK` | see template | PaddleOCR engine and preprocessing |
| `REVIEW_CONFIDENCE_THRESHOLD`, `OCR_UNCERTAINTY_*`, `VISUAL_FALLBACK_ENABLED`, `MAX_EVALUATION_CONCURRENCY` | see template | Standalone `/handwritten` pipeline only |

## 4. Database: PostgreSQL or SQLite

**PostgreSQL (supported target).** `docker-compose.yml` at the repository root starts PostgreSQL 16 and Qdrant
with development-only credentials that match the `DATABASE_URL` in `backend/.env.example`:

```bash
docker compose up -d       # start PostgreSQL (5432) and Qdrant (6333)
docker compose ps          # check both are running
docker compose down        # stop; data is kept in the pgdata / qdrantdata volumes
docker compose down -v     # stop AND delete all local data
```

**SQLite (development fallback).** If `DATABASE_URL` is unset, the backend logs a warning and uses
`sqlite:///./snaptix_dev.db` in the current working directory. Foreign keys are enforced on SQLite to match
PostgreSQL. SQLite is not a supported deployment target.

## 5. Migrations (Alembic)

```bash
set -a; source .env; set +a                       # Alembic reads DATABASE_URL from the shell only
alembic -c backend/alembic.ini upgrade head       # create or upgrade the schema
alembic -c backend/alembic.ini current            # show the applied revision (expected: 0017 (head))
alembic -c backend/alembic.ini history            # 0001 schema, 0002 OCR, 0003 accounts, 0004 invitations, 0005 audit ids, 0006 empty AI marks, 0007 student access and roster, 0008 maximum marks on reviews, 0009 notices to students and shown questions, 0010 upload interruptions, 0011 task of each sheet, 0012 replacement permissions, 0013 upload interruptions from before the upgrade, 0014 course plans, 0015 programmes, terms and the PO/PSO method, 0016 indexes, 0017 assessment weights and target levels
alembic -c backend/alembic.ini downgrade base     # drop everything (destructive)
```

If `DATABASE_URL` is not exported, Alembic migrates the SQLite fallback file instead. CI runs
upgrade → downgrade → upgrade against a real PostgreSQL 16 service.

**Back up before upgrading a database that holds real data**, for example
`sqlite3 snaptix_dev.db ".backup snaptix_dev-backup.db"` with the server stopped, and keep a copy of `STORAGE_DIR`.
`0003` only adds tables, columns and one index; it changes no existing value and assigns no assessment or student to
an account. It stops without changing anything if one user account is linked to two students.
`0004` adds `students.roll_key` (the roll number without regard to case, width or spaces), filled for every existing
student while `roll_no` stays exactly as entered. It stops without changing anything if two existing roll numbers differ
only in case or spacing, such as `R001` and `r001`: decide by hand whether they are one student.
`0005` adds `audit_logs.actor_user_id` and `human_reviews.reviewer_user_id` (nullable, with a foreign key to `users`,
added without rebuilding either table). Existing rows keep NULL and their name text: no row is matched to an account.
`0006` lets `human_reviews.ai_marks` and `assessment_results.ai_total` be NULL: a failed AI evaluation proposes no
marks, which until then could only be stored as 0. No value changes; on SQLite the two tables are rebuilt in the
migration's transaction. Its downgrade refuses, changing nothing, while any of those values is NULL.
`0007` adds what students see and do: `assessments.instructions`, `questions_visible`, `student_uploads_open` (both
false for every existing assessment) and `uploads_close_at`; the roster table `assessment_students`; and
`submissions.submitted_by_user_id` (NULL for existing rows). No existing value changes.
`0008` adds `human_reviews.max_marks` (NULL for existing reviews): the maximum a review was given out of. No existing
value changes. After upgrading, run `python -m backend.app.cli check-marks` (read-only) to list results whose marks do
not fit their questions.

`0009` adds the table `student_notices` and the column `assessments.shown_questions`, filled for assessments whose approved
questions students see now. It prints how many visible assessments wait for approval: their students see the questions again
after it. No other value changes. Downgrading drops the notices.

`0010` adds `assessments.uploads_interrupted_at` (NULL) and `interrupted_by_hiding` (false). No existing value changes. It
prints how many assessments have student uploads switched on but wait for approval. `0013` then reads from the audit log since
when they wait and fills it in, so their students get the lost time back with the approval; no other value changes, and it
prints how many it could not fill: their owners must check the deadline themselves. Its downgrade changes nothing.

`0011` adds `submissions.task` (NULL): the questions and instructions each new sheet was uploaded for. Existing sheets stay
NULL. Downgrading drops these records.

`0012` adds the empty table `replacement_permissions`. Existing sheets are not linked to each other. Downgrading drops the
table; which sheet replaced which is then only in the audit log.

`0014` adds five empty tables for course plans (outcomes, their mappings and the attainment rule). No existing value changes.
Downgrading drops them, with everything faculty entered in their plans.

`0015` adds the empty table `programmes`, the term of plans and assessments (none for existing ones, so every plan covers what
it covered), and a plan's programme and PO/PSO method (NULL). No existing value changes; on SQLite `course_plans` is rebuilt in
the migration's transaction. Its downgrade refuses, changing nothing, while somebody has plans for two terms of one subject.

`0016` adds indexes on the audit log and on the rubric criteria that evidence and scores refer to. No value changes.

`0017` adds the empty table `assessment_weights` and the target levels of course plans (NULL). No figure changes until faculty enter
some. Its downgrade drops what they entered.

After upgrading, run `python -m backend.app.cli check-results` (read-only) too. It lists students with more than one published
result in an assessment, which earlier versions allowed (the owner unpublishes the ones that do not count, with a reason), and
final marks that came from accepting an evaluation that had judged nothing (a person reviews them again).

## 6. Start the backend

```bash
python -m backend.scripts.preflight                 # optional: checks settings, database and schema; changes nothing
uvicorn backend.app.main:app --reload --port 8000
```

`scripts/start.sh` runs the check and then both the API and the frontend in the background; `scripts/stop.sh` stops
them (see the root README).

| URL | Purpose |
| --- | --- |
| http://localhost:8000/health | Liveness check: `{"status": "healthy"}` |
| http://localhost:8000/docs | Swagger UI (interactive API documentation), only with `API_DOCS=true` |
| http://localhost:8000/redoc | ReDoc |
| http://localhost:8000/openapi.json | OpenAPI schema |

Swagger UI lists every endpoint and schema. The protected routes need a signed-in session and, for writes, its CSRF
token: use the app, or the curl walkthrough in section 11.

### Optional: demo data

Only on a separate demo database, never on real data: see [docs/DEMO.md](../docs/DEMO.md). `demo_seed` refuses any
database whose name does not contain `demo`. It writes sample materials and a synthetic **printed** (not handwritten)
answer sheet to `demo_assets/`, and with `--owner EMAIL` a `[DEMO]` assessment owned by that faculty account.

## 7. Gemini configuration

All Gemini calls go through `backend/app/services/evaluation_service.py` (`google-genai`).

- Any failure fails safely. Without `GEMINI_API_KEY`, on a timeout, an exhausted quota (429), an outage (503) or a
  malformed answer, the workflow records **no marks** for that answer (`EVALUATOR_FAILED`, AI marks `null`), refuses
  Accept, and needs a person: evaluate again, or Modify/Reject with a comment. The standalone endpoints return 503.
- Transient errors (429, 500, 502, 503, 504, timeouts) are retried up to `GEMINI_MAX_RETRIES` times (clamped to 0–5)
  with 1 s, 2 s, ... backoff. Permanent errors (bad key, malformed request, invalid model) are never retried. Once the
  provider has failed in an evaluation run, the run's remaining answers are not sent to it ("Not attempted").
- Each answer is read twice, so an evaluation needs two calls per answer. `SECOND_READING_ENABLED=false` returns to one. See
  [Two readings and the consensus judge](../docs/assessment-workflow.md#two-readings-and-the-consensus-judge).
- Raw provider errors and stack traces are never returned to clients.
- Embeddings for RAG use the same client with `EMBEDDING_MODEL`.

## 8. Qdrant configuration

- `QDRANT_URL=http://localhost:6333` with the Docker Compose service.
- Leave `QDRANT_URL` unset to run **without** retrieval; approval reports `UNAVAILABLE` and evaluation proceeds
  against the approved model answer and rubric only.
- `QDRANT_URL=:memory:` uses an in-process, non-persistent Qdrant (development only; lost on restart).
- Approving an assessment (re-)indexes its approved material. To re-index after starting Qdrant, approve again.

## 9. Accounts

Every protected endpoint needs an individual account's session: the cookie set by `POST /auth/login` (or
registration), and for writes its `X-CSRF-Token` header (from `/auth/me` or the login response) and, from a browser, an
`Origin` listed in `CORS_ORIGINS`. Writes without them are refused before the body is read. There is no other way in:
the shared `FACULTY_API_KEY` and `STUDENT_API_KEY` were removed, a request with only an `Authorization` header gets
401, and the server logs a warning while either variable is still set in `.env` (delete them). `/`, `/health`, the API
documentation and the sign-in, registration and reset routes are public. See
[security.md](../docs/security.md#individual-accounts).

Roles: **admin** (accounts, invitations and who works on which assessment; no answer sheets or marks), **faculty**
(their own assessments) and **student** (their own published results).

### Assessment members

A faculty account works only on assessments it is a member of:

| | Owner | Grader | Grader with `can_publish` | Admin, other faculty |
| --- | --- | --- | --- | --- |
| View assessment, answer sheets, dashboard, audit, members | yes | yes | yes | no (404) |
| Process, confirm OCR, evaluate, correct text, review | yes | yes | yes | no (404) |
| Publish a result | yes | no (403) | yes | no (404) |
| Upload material or answer sheets, edit, approve, add graders | yes | no (403) | no (403) | no (404) |

A faculty account that creates an assessment becomes its owner. An assessment from before accounts (made with the
former shared key) has no owner until an admin assigns one with `POST /assessments/{id}/members`
`{"email": "...", "role": "owner"}`. Owners add and remove graders and grant or revoke their right to publish; only
admins assign, change or remove owners, and an admin may revoke a grader's right to publish but never grant it.
Leaving out `can_publish` keeps a grader's current value. Every change is in the assessment's audit trail. Admins see the
list of assessments and their members, but no answer sheet or mark. A student account sees the published results of the
roll number linked to it at registration; nothing in the request (a roll number, a reviewer name) changes that.

The older `/handwritten`, `/evaluation` and `/materials` routes need an `assessment_id` of an assessment the account
belongs to (see below).

A course plan belongs to one faculty member and nobody else can open it: not the graders or other owners of the same
assessments, not an admin (see [Course plans and analytics](#course-plans-and-analytics)).

### The first admin, and invitations

```bash
# after `alembic ... upgrade head`; asks for the password twice, never takes it as an argument
backend/.venv312/bin/python -m backend.app.cli create-admin --email you@college.edu --name "Your Name"
# invite a faculty member (the code is printed once; hand it over privately)
backend/.venv312/bin/python -m backend.app.cli invite --by you@college.edu --role faculty --email them@college.edu
```

Nobody can register without an invitation. The role, and for a student the roll number, come from the invitation, never
from the request. Admins invite faculty and students; a faculty member may invite a student only for a roll number with a
submission in an assessment they own.
Codes are single-use, expire (72 hours by default, at most 30 days) and are stored only as SHA-256 hashes.

| Route | Needs |
| --- | --- |
| `POST /auth/login` `{"email", "password"}` | Nothing. Sets the session cookie, returns the user and a CSRF token |
| `GET /auth/me` | Session. Returns the user and the CSRF token |
| `POST /auth/logout` | Session and `X-CSRF-Token` |
| `POST /auth/password` `{"current_password", "new_password"}` | Session and `X-CSRF-Token`. Ends every session of the user, this one included, and returns a new cookie and CSRF token |
| `POST /auth/register` `{"code", "email", "name", "password"}` | An invitation code. Creates the account and logs in |
| `POST /auth/reset-password` `{"code", "new_password"}` | A reset code from an admin. Ends every session of the account |
| `POST /auth/invites` `{"role", "roll_no"?, "email"?, "assessment_id"?, "expires_in_hours"?}` | Admin or faculty session and `X-CSRF-Token`. Returns the code once |
| `GET /auth/invites`, `POST /auth/invites/{id}/revoke` | Admin (all) or faculty (their own) |
| `GET /auth/admin/users` | Admin. Audited |
| `POST /auth/admin/users/{id}/deactivate`, `/activate`, `/reset-code` | Admin and `X-CSRF-Token`. Deactivation ends the account's sessions and revokes the codes it issued |

## 10. API endpoints

### Assessment workflow

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/assessments` | Create an assessment (`subject_code`, `subject_name`, `title`) |
| GET | `/assessments` | List assessments |
| GET | `/assessments/{id}` | Items (questions, model answers, rubrics, issues) and documents |
| POST | `/assessments/{id}/documents` | Upload material: form fields `kind`, `file`. 409 for a question paper (or `pyq`) once the assessment is published, and for a rubric once a result is |
| PATCH | `/assessments/{id}/subquestions/{sqid}` | Edit text, max marks, model answer or criteria. 409 for a change to [locked content](../docs/assessment-workflow.md#published-content-is-locked) of a published assessment. A marked question needs `marks_reason` to change its maximum. Returns `changed`: an unchanged save is not an edit and keeps the approval |
| POST | `/assessments/{id}/approve` | Approve materials and index them for RAG |
| POST | `/assessments/{id}/submissions` | Upload an answer sheet: `roll_no`, `student_name`, `file`. If the questions were changed after students had seen them (`questions_changed_since_shown` on the assessment), also `answers_current_questions=true`, else 409 |
| POST | `/submissions/{id}/process` | OCR and question mapping (`?force=`, `?sync=`); 409 if being evaluated, already processing, or (with `force`) already reviewed |
| POST | `/submissions/{id}/confirm-ocr` | Faculty confirms the extracted text |
| POST | `/submissions/{id}/evaluate` | Plan, retrieve, evaluate, score (`?force=`, `?sync=`); 422 if not extracted or OCR not confirmed; 409 if already being evaluated or processed |
| GET | `/submissions/{id}` | Full review view |
| GET | `/submissions/{id}/page/{n}` | Answer-sheet page image (not for Word documents) |
| GET | `/submissions/{id}/file` | The answer sheet as it was uploaded, as a download |
| PATCH | `/responses/{rid}/text` | Correct OCR text (resets OCR confirmation) |
| POST | `/responses/{rid}/review` | `ACCEPT` / `MODIFY` / `REJECT` with `final_marks` and `comment`; `max_marks`, `ai_marks` and `texts_version` as shown to the reviewer: 409 if they are others now |
| POST | `/submissions/{id}/publish` | Publish a fully reviewed result (again after an unpublish: `result.republished`). A published result is locked: changes get 409 |
| POST | `/submissions/{id}/unpublish` | `{"reason", "message"}`: withdraw a published result for a correction (owner only); the reason is audited, the student gets the message |
| GET | `/assessments/{id}/dashboard` | Per-assessment summary |
| GET | `/assessments/{id}/audit` | Audit trail (`?limit=`, max 1000) |
| GET | `/students/me/results` | Student: published results only |
| GET | `/students/me/notices` | Student: what faculty changed in their assessments, with the reason |
| GET | `/students/me/assessments` | Student: assigned assessments (roster or a submission), upload state, own submissions in plain words |
| GET | `/students/me/assessments/{id}` | Student: instructions, and the approved questions with maximum marks when the owner shows them; 404 if not assigned |
| POST | `/students/me/assessments/{id}/submissions` | Student: upload their own sheet (`file`), once, while uploads are open; OCR then runs in the background. `questions_version`: as returned by the assignment (empty if it showed no questions); 409 if the questions have changed since. `instructions_version`: the same for the instructions (empty if there were none) |
| GET | `/assessments/{id}/students` | Roster: roll number, name, account?, sheet? (faculty members) |
| POST | `/assessments/{id}/students` | `{"students": [{"roll_no", "name"?}]}`: add to the roster (owners; up to 500) |
| DELETE | `/assessments/{id}/students/{roll_no}` | Remove from the roster (owners). `{"reason"}` is required and the student reads it; a submitted sheet stays |
| GET / PATCH | `/assessments/{id}/student-access` | `instructions`, `questions_visible`, `student_uploads_open`, `uploads_close_at` (ISO time with zone, or null), `hide_reason` (required to hide questions students see); PATCH for owners. 409 for new `instructions` once they are locked |
| GET | `/assessments/{id}/instructions` | Every version of the instructions, oldest first |
| POST | `/assessments/{id}/instructions/corrections` | Owner: `instructions`, `reason` and `replacements_until` (time or null), only once they are locked; students are told. 409 while a result is published |
| POST / DELETE | `/assessments/{id}/students/{roll_no}/replacement` | Owner: permit one new answer sheet (`reason`, `closes_at`, `requested`), or withdraw it (`reason`). 409 while the result is published |
| GET | `/assessments/{id}/members` | Members, roles and publishing rights (members and admins) |
| POST | `/assessments/{id}/members` | `{"email", "role": "owner" \| "grader", "can_publish"?}`: add or change (owner: graders, including publishing; admin: anyone, but cannot grant publishing) |
| DELETE | `/assessments/{id}/members/{user_id}` | Remove a member (owner: graders; admin: anyone) |

`kind` is one of `question_paper`, `model_answer`, `rubric`, `reference`, `notes`, `lecture_notes`, `pyq`.

### Course plans and analytics

A faculty member has one course plan per subject and term. It covers the assessments of that subject and term which they **own
at this moment**; being a grader is not enough. Only its owner can open a plan: everyone else gets 404 (admins and students 403).
Every write answers with the plan (for a question: with the list of questions) as it is afterwards.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/course-plans` | The caller's plans, and the subjects they own an assessment in that have none yet |
| POST | `/course-plans` | `{"subject_id", "academic_year"?, "semester"?}`: create. 409 if there is one already for this term |
| GET / DELETE | `/course-plans/{id}` | Outcomes, CO-PO/PSO matrix and rule; delete with everything in it |
| PATCH / DELETE | `/course-plans/{id}/rule` | The attainment rule: `target_percent`, `level1_percent`, `level2_percent`, `level3_percent`, all four together; DELETE clears it. There are no default values |
| POST | `/course-plans/{id}/outcomes` | `{"code", "description"}`: add a course outcome. 409 if the code is in use, whatever its case |
| PATCH / DELETE | `/course-plans/{id}/outcomes/{oid}` | Change it, or remove it with its mappings; its questions become unmapped |
| POST | `/course-plans/{id}/programme-outcomes` | `{"kind": "PO" \| "PSO", "code", "description"}` |
| PATCH / DELETE | `/course-plans/{id}/programme-outcomes/{oid}` | Change or remove it |
| PATCH | `/course-plans/{id}/mappings` | `{"course_outcome_id", "programme_outcome_id", "strength": 1 \| 2 \| 3 \| null}`: one cell of the matrix; null empties it |
| GET | `/course-plans/{id}/questions` | The covered assessments with their questions and the CO of each, or null |
| PATCH | `/course-plans/{id}/questions/{sqid}` | `{"course_outcome_id"}`: map a question to one CO; null unmaps it |
| GET | `/course-plans/{id}/attainment` | CO attainment, for the plan and per assessment, with the number of students behind each level. `status` is `calculated`, `rule_not_set`, `no_questions` or `no_data`; the last three have no figures (null, never 0) |
| GET | `/faculty/overview` | Over the assessments the caller is a member of: how many, sheets waiting for a person, results published, their mean percentage (null if none) |
| GET | `/students/me/progress` | Student: percentages of their own published results, per assessment and per question, oldest first |

Attainment is calculated from **published results of current answer sheets** when it is asked for, and not stored. How:
[architecture.md](../docs/architecture.md#course-outcome-attainment). The routes for terms, programmes, PO and PSO
attainment, distributions, students and reports are listed
[there](../docs/architecture.md#programme-outcome-attainment-distribution-and-reports).

### Standalone tools (earlier milestones, nothing stored in the database)

Each needs a faculty account (not admins) and an assessment the account belongs to: `assessment_id` as a form field (`/ocr`, `/evaluate`, `/materials/ingest`) or JSON field (`/segment`,
`/evaluation/evaluate`, `/materials/approve`). OCR, segmentation and `/evaluation/evaluate` need grading rights;
`/handwritten/evaluate`, `/materials/ingest` and `/materials/approve` need ownership, because they write approved
material that later evaluations of that assessment retrieve. `/materials/types` needs only a faculty account. A trace
from `/evaluation/trace` is shown only to the account that created it and to members of its assessment.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/handwritten/ocr` | Image → PaddleOCR text and per-line confidence |
| POST | `/handwritten/segment` | Text → question-wise segments |
| POST | `/handwritten/evaluate` | Image → OCR → segmentation → per-question Gemini evaluation |
| POST | `/evaluation/evaluate` | Text answer → heuristic evaluators and deterministic rubric scoring |
| GET | `/evaluation/trace/{trace_id}` | In-memory trace of a previous `/evaluation/evaluate` call |
| GET | `/materials/types` | Supported material kinds and file types |
| POST | `/materials/ingest` | Document → structured, reviewable questions |
| POST | `/materials/approve` | Approve into the in-memory knowledge repository |
| GET | `/materials/status/{assessment_id}` | Approved items by type |

## 11. Workflow walkthrough with curl

Signed in as a faculty account, with a cookie file only you can read; the password is typed, not stored or shown.
Uses the demo answer sheet from `demo_seed`. `?sync=true` runs processing and evaluation in the request instead of in
the background.

```bash
API=http://localhost:8000
JAR=$(mktemp)  # the session cookie; delete it afterwards
read -rp "Faculty email: " EMAIL; read -rsp "Password: " PASSWORD; echo
CSRF=$(python3 -c 'import json,sys; print(json.dumps({"email": sys.argv[1], "password": sys.argv[2]}))' "$EMAIL" "$PASSWORD" |
  curl -s -c "$JAR" -H 'Content-Type: application/json' --data-binary @- $API/auth/login |
  python3 -c 'import sys,json; print(json.load(sys.stdin)["csrf_token"])')
unset PASSWORD
F=(-b "$JAR" -H "X-CSRF-Token: $CSRF")

# 1-3. Create, upload materials, approve
AID=$(curl -s "${F[@]}" -H 'Content-Type: application/json' \
  -d '{"subject_code":"CN101","subject_name":"Computer Networks","title":"Quiz 1"}' \
  $API/assessments | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
printf 'Q1(a) Explain the TCP three-way handshake. [4 marks]\n' > /tmp/qp.txt
printf 'Q1(a) Client sends SYN, server replies SYN-ACK, client answers ACK.\n' > /tmp/ma.txt
printf 'Q1(a)\n- Client sends SYN (1 mark)\n- Server replies SYN-ACK (2 marks) (partial credit)\n- Client sends ACK (1 mark)\n' > /tmp/rubric.txt
curl -s "${F[@]}" -F kind=question_paper -F file=@/tmp/qp.txt $API/assessments/$AID/documents
curl -s "${F[@]}" -F kind=model_answer   -F file=@/tmp/ma.txt $API/assessments/$AID/documents
curl -s "${F[@]}" -F kind=rubric         -F file=@/tmp/rubric.txt $API/assessments/$AID/documents
curl -s "${F[@]}" -X POST $API/assessments/$AID/approve

# 4-6. Upload an answer sheet, run OCR, confirm the extracted text
SID=$(curl -s "${F[@]}" -F roll_no=R001 -F student_name="Student One" -F file=@demo_assets/demo_answer_sheet.png \
  $API/assessments/$AID/submissions | python3 -c 'import sys,json; print(json.load(sys.stdin)["submission_id"])')
curl -s "${F[@]}" -X POST "$API/submissions/$SID/process?sync=true"
curl -s "${F[@]}" -X POST $API/submissions/$SID/confirm-ocr

# 7-9. Retrieve, evaluate and score
curl -s "${F[@]}" -X POST "$API/submissions/$SID/evaluate?sync=true"

# 10-11. Review each response, then publish
curl -s "${F[@]}" $API/submissions/$SID | python3 -m json.tool
RID=$(curl -s "${F[@]}" $API/submissions/$SID | python3 -c 'import sys,json; print(json.load(sys.stdin)["responses"][0]["id"])')
curl -s "${F[@]}" -H 'Content-Type: application/json' \
  -d '{"action":"MODIFY","final_marks":3,"comment":"Checked against the sheet."}' $API/responses/$RID/review
curl -s "${F[@]}" -X POST $API/submissions/$SID/publish

# 12. Student view: sign in the same way as the student account linked to R001, then
curl -s -b "$STUDENT_JAR" $API/students/me/results

rm -f "$JAR"
```

## 12. Tests

```bash
python -m pytest -q                                          # whole suite (pytest.ini points at backend/tests)
python -m pytest backend/tests/test_assessment_workflow.py -q
```

- Gemini, PaddleOCR and embeddings are faked, and database tests use a temporary SQLite file, so no keys,
  Docker or network are needed.
- `backend/tests/conftest.py` sets `SNAPTIX_SKIP_DOTENV=1`, so your `.env` is never loaded by tests.
- `test_handwriting_benchmark_paddle.py` runs the real PaddleOCR engine and is skipped unless
  `SNAPTIX_RUN_PADDLE_TESTS=1` is set in an environment with `paddleocr` installed.
- The handwriting validation benchmark (`python -m backend.benchmarks.handwriting`) is documented in
  [docs/handwriting-validation.md](../docs/handwriting-validation.md).
- CI (`.github/workflows/ci.yml`) runs the suite on Python 3.13 without PaddlePaddle/PaddleOCR, runs the
  migrations against PostgreSQL 16, and runs frontend lint and build.

## 13. Operational notes

- `OCR_ENABLE_MKLDNN` defaults to `false`: PaddlePaddle 3.3.1 raises
  `ConvertPirAttribute2RuntimeAttribute not support` on the default PP-OCRv6 models when oneDNN is enabled.
- OCR preprocessing (`OCR_UPSCALE`, `OCR_TARGET_LONG_SIDE`, `OCR_AUTOCONTRAST`, `OCR_DENOISE`) applies only to the
  copy of the image given to the OCR engine; see `ocr_service.preprocess_for_ocr`. `OCR_DENOISE` defaults off because
  it has not been validated on real handwriting.
- OCR results are cached by image-content hash (`OCR_CACHE_ENABLED`, `OCR_CACHE_MAX_ENTRIES`), with no student or
  session identity in the key.
- `MAX_EVALUATION_CONCURRENCY` (standalone `/handwritten/evaluate` only) bounds in-flight Gemini calls. Measured, not
  assumed: a real 3-question evaluation was only about 7% faster at concurrency 3 than sequentially, because the
  Gemini API appeared to serialise concurrent requests from one key. See `pipeline_service._max_evaluation_concurrency`.
- The standalone `/handwritten/evaluate` pipeline flags uncertain OCR evidence (`OCR_UNCERTAINTY_*`) and, when
  `VISUAL_FALLBACK_ENABLED=true` and `VISUAL_EVALUATION_ENABLED=true` (off by default), sends the cropped answer region to
  Gemini. The second setting alone decides for the whole application whether pictures of answers leave the computer.
- `/materials/*` uses the in-memory knowledge repository (`knowledge_repository.InMemoryKnowledgeRepository`),
  which is lost on restart. The assessment workflow uses PostgreSQL and Qdrant instead.
