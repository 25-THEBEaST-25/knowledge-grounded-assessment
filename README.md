![CI](https://github.com/25-THEBEaST-25/knowledge-grounded-assessment/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.11--3.13-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688)
![Next.js](https://img.shields.io/badge/Next.js-16-black)
![License](https://img.shields.io/badge/License-MIT-green)

# SNAPTIX — AI-Assisted Academic Assessment Platform

> Handwritten answer sheets are read by OCR, checked against faculty-approved material, and evaluated
> criterion by criterion. AI proposes evidence, deterministic rules calculate marks, and faculty decide.

SNAPTIX is a Bachelor of Engineering major project. It is a working, tested prototype for academic
evaluation and demonstration. **It is not production-ready**: see [Known limitations](#known-limitations).

---

## Contents

- [Introduction](#introduction)
- [Problem statement](#problem-statement)
- [Objectives](#objectives)
- [Features](#features)
- [Technology stack](#technology-stack)
- [System architecture overview](#system-architecture-overview)
- [Assessment workflow](#assessment-workflow)
- [Installation](#installation)
- [Environment configuration](#environment-configuration)
- [Running the backend and frontend](#running-the-backend-and-frontend)
- [Testing](#testing)
- [Known limitations](#known-limitations)
- [Future scope](#future-scope)
- [Repository structure](#repository-structure)
- [Documentation](#documentation)

---

## Introduction

SNAPTIX is an AI-assisted academic assessment and learning-analytics platform. The part built so far is the
**assessment module**:

1. Faculty set up an assessment from a question paper, model answers, a rubric and reference material.
2. Students' handwritten answer sheets are scanned and uploaded.
3. The system extracts each answer with OCR and maps it to its question. Faculty confirm the extracted text.
4. Gemini then judges each rubric criterion against the approved material and quotes its evidence. It does this twice,
   separately; if the two readings differ, SNAPTIX proposes no marks for that answer.
5. A deterministic engine calculates the marks.
6. Faculty review every answer before results are published to students.

The first learning-analytics part is built too: faculty keep a course plan per subject and see the attainment of each
course outcome (CO) from published results, and of the programme outcomes (PO/PSO) by the method they choose.

## Problem statement

Manually marking handwritten answer sheets is slow, and marks can vary between evaluators and over a long
marking session. Students often receive a total with little explanation of where marks were lost.
Fully automatic AI grading is not an acceptable replacement:

- OCR on handwriting is imperfect.
- Language models can be inconsistent or manipulated.
- Responsibility for marks must stay with faculty.

SNAPTIX addresses the gap between these two: it automates the repetitive parts of evaluation while keeping
every mark explainable, traceable and faculty-approved.

## Objectives

1. Reduce the effort of evaluating handwritten descriptive answers.
2. Ground evaluation in faculty-approved material (model answers, rubrics, reference notes) instead of the
   model's general knowledge.
3. Keep marking deterministic and rubric-based: the AI supplies evidence, never marks.
4. Make every mark traceable to the answer text, the evidence, the sources used and the reviewer's decision.
5. Keep faculty in control through mandatory OCR confirmation, review and publishing.
6. Fail honestly: never fabricate OCR text, retrieval results or marks when a service is unavailable.

---

## Features

### A. Implemented

**Assessment workflow (database-backed, the main feature)**

- **Assessment setup:** create an assessment; upload question paper, model answers and rubric
  (PDF/DOCX/TXT, with OCR for scanned PDFs and images); questions and sub-questions are detected automatically.
  Rubric criteria and marks are parsed, never guessed. Faculty can edit everything before approving.
- **Reference material:** upload notes, lecture notes, reference documents and previous-year papers. Only
  faculty-approved material is used.
- **RAG retrieval:** approved material is embedded with Gemini and stored in Qdrant. Retrieval is filtered to
  the same assessment and question, and sources are cited as `[S1]`, `[S2]`, ... If Qdrant is unavailable,
  this is reported as `UNAVAILABLE`, never hidden.
- **Answer-sheet processing:** PDF/DOCX/PNG/JPEG upload with content validation, PaddleOCR extraction, and
  question-wise mapping. OCR and mapping confidence, and page and bounding-box references, are stored per answer.
- **Faculty OCR confirmation:** evaluation cannot start until faculty have reviewed (and, if needed, corrected)
  the extracted text.
- **Evaluation planning:** each answer is classified by deterministic rules, and a persisted plan records which
  evaluator runs and why.
- **Gemini evaluation (text answers):** Gemini returns a status (`SATISFIED`, `PARTIAL`, `MISSING`, `INCORRECT`,
  `UNCERTAIN`) and quoted evidence for each rubric criterion. Student text is treated as untrusted data.
- **Two readings and a consensus judge:** Gemini reads each answer twice, separately, and fixed rules compare the readings.
  If any criterion differs there are no AI marks (never 0 and never an average): faculty see both readings side by side and
  decide. Two readings by one model are not two independent examiners. Can be switched off (`SECOND_READING_ENABLED`).
- **LangGraph workflow:** the evaluation of one answer is a graph with a validated state and conditional steps for missing
  evidence, failed or differing readings and low confidence. Each run records its steps, and faculty see them. No step decides
  or publishes. See [docs/ai-workflow.md](docs/ai-workflow.md).
- **Drawings (off unless switched on):** Gemini looks at the pictures of the one answer and says what it sees for each
  criterion. Such an answer always goes to a person. See [docs/multimodal-ingestion.md](docs/multimodal-ingestion.md).
- **Choice questions (MCQ):** fixed rules compare the chosen option with the model answer, without the AI. If the option cannot be
  read with certainty, or a reason is asked for, a person marks it: it is never "wrong" because it could not be read.
- **Maths and code (off unless switched on):** the AI reads the working or the code twice, with rules of their own, and such an
  answer always goes to a person. In every answer, sums that do not add up as they were read are pointed out by fixed rules.
- **Deterministic rubric scoring:** Python calculates marks from the statuses and the approved rubric. Maxima
  are enforced, partial credit is applied only where the rubric allows it, and double-awarding is blocked.
- **Confidence policy:** OCR, mapping and evaluator confidence are combined conservatively. Low confidence and
  failures force review.
- **Faculty review:** accept, modify or reject each answer (a comment is required to change marks). Reviews are
  append-only; the AI proposal is never overwritten.
- **Publishing and student access:** results can be published only after every answer is reviewed. Students
  see only published, faculty-final marks and comments.
- **Student portal:** students see the assessments they are on the roster of, with instructions and (when the owner
  shows them) the approved questions; when the owner opens uploads, they submit their own answer sheet once and
  follow its status. All of this is off until the owner turns it on.
- **Audit trail:** every action (upload, approval, correction, confirmation, scoring, review, publish) is recorded.
- **Virus scan of uploads (off unless configured):** with `CLAMAV_ADDRESS` set, ClamAV checks every file before it is parsed or stored; a
  file without a clear answer is refused. See [docs/deployment.md](docs/deployment.md#virus-scan).
- **Failure handling:** Gemini, OCR, Qdrant and storage failures are recorded and recoverable, never faked. A failed
  AI evaluation (timeout, quota, 429/503, malformed output) gives **no marks**, cannot be accepted, and must be
  evaluated again or marked by a person before results can be published.
- **Course plans and CO attainment:** per subject, faculty enter their course outcomes, the CO-PO/PSO matrix, the CO each
  question assesses, and their college's attainment rule (a target and three cut-offs; SNAPTIX suggests no values). Each CO
  then has a level from 0 to 3 with the student counts behind it, from published results only. Without a rule, a mapped
  question or a published result the page says so instead of showing a level.
- **PO and PSO attainment and class results:** calculated from the CO levels by one of two formulas that faculty choose (none is
  preset), with every sum shown; for one course, and over a faculty member's own courses of a programme. Distribution of
  results, students of a course, courses side by side, and CSV reports. See [docs/obe-attainment.md](docs/obe-attainment.md).
- **Weights, target levels, trends and a printable report:** faculty may give each assessment a weight and enter a target level.
  SNAPTIX then shows the gap of every outcome, lists the weak ones with the figures behind them, compares the terms of a subject,
  and has a report to print or save as PDF. Nothing is suggested, and without a target nothing is called weak.
- **Individual accounts:** invite-only accounts for admins, faculty and students, with database-backed sessions.
  Each assessment has owners and graders; students see only their own published results.

**Also in the repository**

- Standalone tools from earlier milestones: `/handwritten/*` (OCR → segmentation → Gemini scoring for one
  sheet), `/materials/*` (document ingestion) and `/evaluation/*` (heuristic text evaluation). They need a
  faculty account and one of its assessments, and store nothing in the database.
- Backend tests, browser end-to-end tests (Playwright), and CI for both plus PostgreSQL migrations and frontend
  lint and build.

### B. Planned (not implemented)

- **Attainment across faculty members:** each faculty member sees only their own courses; a programme-wide view needs a role
  that is not decided. Surveys (indirect attainment) are not covered.
- **Running a student's code** against test cases, and an algebra system for mathematical working.
- Institutional single sign-on.
- Validation on a large set of genuine handwriting, and calibrated confidence thresholds.

---

## Technology stack

| Layer | Technology |
| --- | --- |
| Frontend | Next.js 16 (App Router), React 19, TypeScript 5, Tailwind CSS 4, lucide-react |
| Backend | Python 3.11–3.13, FastAPI, Pydantic 2, Uvicorn |
| Database | PostgreSQL 16 (SQLAlchemy 2, Alembic, psycopg 3); SQLite fallback for development |
| Vector store | Qdrant (`qdrant-client`) |
| AI | Google Gemini via `google-genai`: generation and `gemini-embedding-001` embeddings |
| OCR | PaddleOCR 3.7 on PaddlePaddle 3.3 |
| Documents | pypdf, python-docx, pypdfium2, Pillow |
| Infrastructure | Docker Compose (PostgreSQL + Qdrant), GitHub Actions CI |

## System architecture overview

```mermaid
flowchart LR
    UI["Next.js frontend<br/>faculty and student portals"] -- "REST + session cookie" --> API["FastAPI backend"]
    API --> PG[("PostgreSQL")]
    API --> QD[("Qdrant")]
    API --> FS[("File storage")]
    API --> OCR["PaddleOCR"]
    API --> GEM["Gemini API"]
```

The backend is organised as API routers → services → SQLAlchemy models. The key services are material
ingestion, submission processing (OCR and mapping), the LangGraph evaluation workflow, RAG, the Gemini evaluators,
the consensus judge, the deterministic assessment engine, review and audit.

See **[docs/architecture.md](docs/architecture.md)** for the full architecture, with diagrams of components,
the database, request flow and status lifecycles.

## Assessment workflow

1. Assessment creation
2. Question paper, model answer and rubric uploads
3. Reference material upload and approval (approved material is indexed into Qdrant)
4. Answer-sheet upload
5. OCR extraction and question mapping
6. Faculty OCR confirmation
7. RAG-based reference retrieval
8. Gemini evaluation (criterion evidence only, two readings compared by rules)
9. Rubric-based deterministic scoring
10. Faculty review
11. Result publishing
12. Student result access

If Gemini fails, the affected answer gets **no** AI marks and is flagged `EVALUATOR_FAILED`. It cannot be published until
faculty re-run the evaluation or mark it manually. If the two readings differ, it gets no AI marks either
(`READINGS_DIFFER`), and faculty mark it.

See **[docs/assessment-workflow.md](docs/assessment-workflow.md)** for each step, confidence handling,
evidence tracking and failure recovery.

---

## Installation

### Prerequisites

- Python 3.11–3.13 (**not 3.14 or newer** — PaddlePaddle/PaddleOCR publish no wheels for it, so the install below fails. On a machine whose `python3` is 3.14+, create the venv with `python3.12` or `python3.13` explicitly.)
- Node.js 20.9 or later (required by Next.js 16; CI uses Node 22) and npm
- Docker with Compose (recommended, for PostgreSQL and Qdrant)
- A Gemini API key

### Backend

From the repository root:

```bash
git clone https://github.com/25-THEBEaST-25/knowledge-grounded-assessment.git
cd knowledge-grounded-assessment

python3 -m venv backend/.venv                  # python3 must be 3.11-3.13; on 3.14+ use python3.12 or python3.13 here
source backend/.venv/bin/activate              # Windows: backend\.venv\Scripts\activate
pip install -r backend/requirements.txt -c backend/requirements.lock        # includes PaddleOCR (about 1 GB)
pip install -r backend/requirements-dev.txt    # pytest and httpx for tests

docker compose up -d                           # PostgreSQL on 5432, Qdrant on 6333
```

### Frontend

```bash
cd frontend
npm install
```

## Environment configuration

The backend reads **`.env` at the repository root**. Create it from the template:

```bash
cp backend/.env.example .env
```

Set at least:

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Gemini evaluation and embeddings |
| `DATABASE_URL` | Pre-filled for the Docker Compose PostgreSQL; if unset, a local SQLite file is used |
| `QDRANT_URL` | Pre-filled for Docker Compose; if unset, retrieval is reported `UNAVAILABLE` |

`backend/.env.example` documents every variable. `.env` is git-ignored; never commit real keys. Keep it readable by you
only: `chmod 600 .env` ([recommended permissions](docs/security.md#local-file-permissions)).

For the frontend, set `NEXT_PUBLIC_API_URL` in `frontend/.env.local` only if the backend is not at
`http://localhost:8000`.

## Running the backend and frontend

**One command** (from the repository root, after the installation above):

```bash
scripts/start.sh          # checks the setup, then starts the API (:8000) and the app (:3000) in the background
scripts/stop.sh           # stops both
scripts/start.sh --demo   # the same on the separate demo database (docs/DEMO.md)
```

Then open **http://localhost:3000/login**. `start.sh` first runs `python -m backend.scripts.preflight`, which checks
the virtual environment, packages, settings (by name, never their values), the database, its schema revision, the
storage folder and whether an admin exists. It **never migrates** a database: if the schema is behind, it stops and
shows the command, to run after a backup. Logs and process ids are in `.run/`.

By hand, in two terminals:

```bash
# Terminal 1: repository root
source backend/.venv/bin/activate
set -a; source .env; set +a                     # Alembic reads DATABASE_URL from the shell
alembic -c backend/alembic.ini upgrade head     # create or upgrade the schema
uvicorn backend.app.main:app --reload --port 8000

# Terminal 2
cd frontend
npm run dev
```

- API health: http://localhost:8000/health
- API documentation: http://localhost:8000/docs (only with `API_DOCS=true` in `.env`), or [docs/api.md](docs/api.md)
- Application: http://localhost:3000. Sign in at `/login`.

### First run: the first account

Nobody can register without an invitation, so create the first admin on the command line (it asks for the password
twice and never shows it), then sign in and invite faculty and students from `/admin`:

```bash
scripts/create-admin.sh you@college.edu "Your Name"    # = python -m backend.app.cli create-admin --email ... --name ...
```

It shows which database it writes to, refuses an email that already has an account, and can be repeated for a second
admin (keep at least two, so a lost password locks nobody out).

Faculty who create an assessment own it, and can add graders and invite the students whose answer sheets they hold.
Details: [backend/README.md](backend/README.md#9-accounts). A whole demonstration on a separate database:
[docs/DEMO.md](docs/DEMO.md). Backups, restores, deployment and the production checklist:
[docs/deployment.md](docs/deployment.md).

Sample materials and a synthetic printed-text answer sheet (not handwriting) for a demonstration are made by
`backend.scripts.demo_seed`, which only runs on a database named as a demo one: see [docs/DEMO.md](docs/DEMO.md).

More detail: [backend/README.md](backend/README.md) and [frontend/README.md](frontend/README.md).

## Testing

```bash
# Backend: repository root. Gemini, OCR and embeddings are faked; no keys or Docker needed.
python -m pytest -q

# Frontend
cd frontend
npm run lint
npx tsc --noEmit
npm run build

# Browser end-to-end tests (frontend/e2e). Stop your own servers first: ports 3000 and 8000 must be free.
npx playwright install chromium                           # once
SNAPTIX_PYTHON=../backend/.venv/bin/python npm run test:e2e
```

The browser tests drive the production frontend build against the real FastAPI app, on a SQLite database and storage
folder created in a temp directory for each run; your `.env`, database and storage are never used. OCR, Gemini and
embeddings are faked (`backend/tests/e2e_server.py`), so they verify the application, **not** PaddleOCR or Gemini quality.

CI (`.github/workflows/ci.yml`) runs on every push and pull request to `main`: the linter and a search for secrets, the backend tests on
Python 3.13 with SQLite and with PostgreSQL 16 and 17, the migrations (upgrade, downgrade, upgrade), frontend lint, the frontend build and the
browser tests.

`scripts/check.sh` looks at the running services, the backups, known vulnerabilities, the documents and the release, and changes nothing
([docs/HERMES_AUTOMATION.md](docs/HERMES_AUTOMATION.md)).

---

## Known limitations

- **Not production-ready.** SNAPTIX is a prototype for academic evaluation and demonstration.
- **Drawings, mathematical working and code only if switched on.** Otherwise they are routed to faculty as `NOT_IMPLEMENTED`; no marks
  are simulated for them. How well the AI judges them has not been measured. Code is read, never run.
- **Handwriting accuracy is unvalidated.** No genuine handwriting set has been evaluated. The demo sheet is
  synthetic printed text.
- **Two readings, one model.** The consensus judge finds answers on which Gemini disagrees with itself. A mistake made in
  both readings passes it, and its effect has not been measured.
- **Provisional thresholds.** Confidence thresholds are engineering defaults, not calibrated values.
- **No single sign-on.** Accounts are invite-only. The person who creates an invitation or reset code hands it over;
  it is also emailed if a mail server is configured, which has not been tried with a real one. There is no college SSO
  and no multi-factor sign-in.
- **Not security-hardened for deployment.** Known risks and recommendations are in [docs/security.md](docs/security.md).
- **Gemini is hardly tried for real.** CI uses a scripted AI. What was tried by hand, and that the default model is
  unverified, is in [docs/gemini-verification.md](docs/gemini-verification.md). Qdrant and PaddleOCR (printed text) are tried for real in GitHub Actions.
- **In-process background jobs and local file storage.** There is no durable job queue or object storage.
- **Direct attainment only.** From assessments, for one faculty member's own courses; no surveys.
- **Rubrics are not versioned.** A rubric already used for grading cannot be replaced.

What each limit means and what would remove it is in [docs/limitations.md](docs/limitations.md); technical debt is in
[docs/assessment-workflow.md](docs/assessment-workflow.md#known-limitations-and-technical-debt).

## Future scope

- **PO and PSO attainment across faculty members**, once the college has decided who may see it; class and student
  learning-gap analysis on real data.
- **Measuring the evaluators** for drawings, mathematical working and code against faculty marks; running code in a sandbox.
- Institutional single sign-on.
- Validation and threshold calibration against faculty-labelled genuine handwriting.
- Rubric versioning, a page for the audit log (today it is read through the API), a durable job queue and object storage.

---

## Repository structure

```
backend/
  app/api/            FastAPI routers (assessments, auth, materials, handwritten, evaluation)
  app/services/       Business logic (ingestion, OCR, RAG, orchestrator, evaluator, engine, review, audit)
  app/db/             SQLAlchemy models and session
  alembic/            Database migrations
  scripts/            demo_seed.py, preflight.py (startup checks), check_services.py (tries the real services)
  tests/              Backend test suite
frontend/
  app/faculty/        Faculty portal (workflow/ is the live assessment workflow, course-plans/ the course plans)
  app/student/        Student portal (workflow/ shows live published results)
  app/lib/            API clients and the session
  app/components/     Shared UI
docs/                 Architecture, workflow and demo documentation
scripts/              start.sh, stop.sh, demo.sh
docker-compose.yml    PostgreSQL + Qdrant for local development
```

## Documentation

| Document | Contents |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | Technical architecture and diagrams |
| [docs/ai-workflow.md](docs/ai-workflow.md) | The LangGraph workflow: steps, conditions, state, retries, what a person decides |
| [docs/project-report.md](docs/project-report.md) | **The academic report**: every chapter from abstract to references, with use-case, activity, data-flow, class and sequence diagrams |
| [docs/FINAL_PROJECT_COMPLETION_REPORT.md](docs/FINAL_PROJECT_COMPLETION_REPORT.md) | The latest audit: every part classified from verified to blocked, with its proof |
| [docs/completion-report.md](docs/completion-report.md) | What is finished, what is not, and what the owner has to decide |
| [docs/requirements.md](docs/requirements.md) | Functional and non-functional requirements, where each is built and what checks it |
| [docs/technology-report.md](docs/technology-report.md) | The technologies, why each was chosen, versions |
| [docs/methodology.md](docs/methodology.md) | The algorithms, from splitting a sheet to PO attainment |
| [docs/test-report.md](docs/test-report.md) | Test and security report with exact results |
| [docs/limitations.md](docs/limitations.md) | Known limitations and future enhancements |
| [docs/viva.md](docs/viva.md) | Questions an examiner may ask, with honest answers |
| [docs/user-guide.md](docs/user-guide.md) | For faculty, students and administrators: what to click and what happens then |
| [docs/database.md](docs/database.md) | ER diagrams with every table and column (generated from the code) |
| [docs/api.md](docs/api.md) | Every API request, who may send it and its fields (generated from the code) |
| [docs/testing.md](docs/testing.md) | How to run every test suite, and what no test covers |
| [docs/gemini-verification.md](docs/gemini-verification.md) | What to run before calling a Gemini model verified; the default one is not |
| [docs/obe-attainment.md](docs/obe-attainment.md) | How CO, PO and PSO attainment is calculated, with a worked example and its limits |
| [docs/OBE_VALIDATION.md](docs/OBE_VALIDATION.md) | Whether those figures are calculated correctly: formulas, assumptions, evidence |
| [docs/assessment-workflow.md](docs/assessment-workflow.md) | The 12-step workflow, failure handling, technical debt |
| [docs/proposed-system.md](docs/proposed-system.md) | Proposed system: workflow, who decides what, advantages and limitations |
| [docs/literature-survey.md](docs/literature-survey.md) | Literature survey (draft; sources to be checked by the team): related research, comparison and the gap SNAPTIX addresses |
| [docs/existing-systems.md](docs/existing-systems.md) | Existing system analysis: how answers are marked today, comparison with SNAPTIX (draft, sources to be checked) |
| [docs/multimodal-ingestion.md](docs/multimodal-ingestion.md) | What is read from PDF, Word and image files, the flags faculty see, and the limits |
| [docs/handwriting-validation.md](docs/handwriting-validation.md) | Handwriting OCR and answer-mapping benchmark: dataset format, metrics, validation plan |
| [backend/README.md](backend/README.md) | Backend setup, configuration, API, curl walkthrough, tests |
| [frontend/README.md](frontend/README.md) | Frontend setup and route overview |
| [docs/DEMO.md](docs/DEMO.md) | The 15-minute demonstration for faculty, from question paper to PO attainment, on a separate demo database; also without the AI |
| [docs/release-checklist.md](docs/release-checklist.md) | From pull requests to `main`: review, protection, merge order, upgrade, going back |
| [docs/review-guide.md](docs/review-guide.md) | For the independent reviewer: what to read, what to try to break, how to decide |
| [docs/deployment.md](docs/deployment.md) | Configuration, HTTPS, moving older data, backups and restores, production checklist |
| [docs/DATABASE_RECOVERY.md](docs/DATABASE_RECOVERY.md) | What to do when data is lost or damaged, and how often that was tried |
| [docs/performance.md](docs/performance.md) | Measured times and database queries, how to repeat it, and what it does not show |
| [docs/security.md](docs/security.md) | Security measures, accounts, remaining risks |
| [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md) | The latest security checks and their findings, by severity |
| [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) | Who could do harm, how, what stops them, what is left |
| [docs/INCIDENT_RESPONSE.md](docs/INCIDENT_RESPONSE.md) | What to do when an account, a key or data is lost |
| [docs/HERMES_AUTOMATION.md](docs/HERMES_AUTOMATION.md) | Regular checks with `scripts/check.sh`, and what an AI agent may do |
| [docs/AUTONOMOUS_COMPLETION_BASELINE.md](docs/AUTONOMOUS_COMPLETION_BASELINE.md), [log](docs/AUTONOMOUS_EXECUTION_LOG.md) | State before the completion round of 31 December 2026, and what was done in it |
| [docs/accounts-roadmap.md](docs/accounts-roadmap.md) | How individual accounts were introduced, and remaining debt |
| [docs/MONDAY_DEMO.md](docs/MONDAY_DEMO.md) | Earlier demo runbook (historical), with a talk track and answers to likely questions |
| `/roadmap` in the running app | Implemented vs. planned features |

---

## Team

- Aryan Wesavkar
- Siddhant Jadhav
- Sidhan Mahulkar
- Prathamesh Mane

Department of Computer Engineering, K.C. College of Engineering & Management Studies & Research

Bachelor of Engineering Major Project.

## License

MIT.
