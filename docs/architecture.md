# SNAPTIX — Technical Architecture

This document describes the architecture of SNAPTIX **as implemented in this repository**. Every
component, table, endpoint and status named below exists in the code; where something is planned
rather than built, it is labelled **planned** and kept in [§15](#15-future-architectural-extensions).

Related documents:

- [README.md](../README.md) — project overview, setup and scope.
- [architecture/](../architecture/README.md) — the diagram of the whole system: source, SVG, PNG for a report.
- [docs/assessment-workflow.md](assessment-workflow.md) — the 12-step assessment workflow in operational detail.
- [backend/README.md](../backend/README.md) — backend setup, configuration and testing.

---

## Contents

1. [High-level architecture](#1-high-level-architecture)
2. [Frontend architecture](#2-frontend-architecture)
3. [FastAPI backend architecture](#3-fastapi-backend-architecture)
4. [Database layer and important entities](#4-database-layer-and-important-entities)
5. [Assessment lifecycle](#5-assessment-lifecycle)
6. [OCR and document processing](#6-ocr-and-document-processing)
7. [RAG and Qdrant retrieval](#7-rag-and-qdrant-retrieval)
8. [Gemini integration](#8-gemini-integration)
9. [Evaluation and scoring services](#9-evaluation-and-scoring-services)
10. [Authentication and authorization](#10-authentication-and-authorization)
11. [Storage architecture](#11-storage-architecture)
12. [API request flow](#12-api-request-flow)
13. [Error handling](#13-error-handling)
14. [Current limitations](#14-current-limitations)
15. [Future architectural extensions](#15-future-architectural-extensions)

---

## 1. High-level architecture

SNAPTIX is a two-tier web application: a Next.js frontend and a FastAPI backend. The backend owns
all persistent state (PostgreSQL), file bytes (local storage adapter) and vectors (Qdrant), and it
is the only component that talks to external AI services (Gemini) and the OCR engine (PaddleOCR). If a mail server is
configured, it also sends invitation and reset codes.

The guiding design rule is **"AI proposes evidence, rules calculate marks, faculty decide"**:

- Gemini never assigns marks in the assessment workflow. It returns a status per rubric criterion.
- A deterministic Python engine converts those statuses into marks using the faculty-approved rubric.
- No mark reaches a student until a faculty member has reviewed every answer and published the result.

### The whole system

[![SNAPTIX system architecture: pages, routers, services, evaluation steps, stores and the five decisions of a person](../architecture/system-architecture.png)](../architecture/system-architecture.svg)

Source: [system-architecture.mmd](../architecture/system-architecture.mmd). An arrow means "calls", "passes its result to" or
"stores in". An arrow that starts at a frame stands for the services in it that use PostgreSQL. Yellow boxes are pages where a
person must decide; nothing passes these points by itself:

| Decision | Who | What waits for it |
| --- | --- | --- |
| 1. Approve questions, model answers, rubrics and references | Owner | Indexing in Qdrant and accepting answer sheets |
| 2. Correct the text that was read and confirm it (on the review page, or confirm on the assessment page) | Owner or grader | Evaluation |
| 3. Accept, modify or reject the marks of every answer | Owner or grader | Publishing |
| 4. Publish the result | Owner, or a grader allowed to publish | The student seeing marks; course-outcome attainment |
| 5. Enter outcomes, question mapping and attainment rule | Owner of the course plan | Any attainment level |

"Cannot be judged" covers an answer that was not found, a missing approved rubric or model answer, a type whose evaluator is
switched off (calculations, code, drawings) and a failed reading. The figure leaves out helper modules
([§3.2](#32-workflow-services)), the optional mail server and `read_models`.

### Overview

```mermaid
flowchart LR
    subgraph Browser
        FP["Faculty pages<br/>/faculty/workflow, /faculty/course-plans"]
        SP["Student pages<br/>/student, /student/workflow"]
        AP["Account pages<br/>/login, /account, /admin"]
    end

    subgraph Backend["FastAPI backend (backend/app)"]
        API["API routers<br/>assessments, students, analytics, accounts,<br/>materials, handwritten, evaluation"]
        AUTH["access.py, accounts.py<br/>account sessions, memberships"]
        SVC["Services<br/>materials, submission, student_portal,<br/>orchestrator, rag, text_evaluator,<br/>consensus_judge, assessment_engine,<br/>review, course_plans, attainment, audit"]
        OCR["ocr_service<br/>PaddleOCR, lazy-loaded"]
        STO["storage.py<br/>local file adapter"]
    end

    PG[("PostgreSQL<br/>or SQLite in dev")]
    QD[("Qdrant<br/>approved-material vectors")]
    FS[("STORAGE_DIR<br/>uploaded files")]
    GEM["Google Gemini API<br/>generation + embeddings"]

    FP -- "HTTPS JSON / multipart<br/>session cookie + CSRF token" --> API
    SP -- "session cookie + CSRF token" --> API
    AP -- "session cookie + CSRF token" --> API
    API --> AUTH
    API --> SVC
    SVC --> OCR
    SVC --> STO
    STO --> FS
    SVC -- "SQLAlchemy" --> PG
    SVC -- "qdrant-client" --> QD
    SVC -- "google-genai" --> GEM
```

### Two evaluation paths

The repository contains two evaluation paths. Only the first is the supported assessment workflow. Both need an account;
accounts are under `/auth/*`.

| Path | Entry points | Persistence | Status |
| --- | --- | --- | --- |
| **Assessment workflow** | `/assessments/*`, `/submissions/*`, `/responses/*`, `/students/me/*`, `/course-plans/*`, `/faculty/overview` | PostgreSQL + Qdrant + `STORAGE_DIR` | Supported; the 12-step workflow |
| **Standalone tools** (earlier milestones) | `/handwritten/*`, `/evaluation/*`, `/materials/*` | In process memory only; approving material also writes an audit row | Retained; faculty account needed |

The standalone tools pre-date the database-backed workflow. They are documented in
[§9.3](#93-standalone-evaluation-endpoints) so that nothing in the codebase is unexplained, but
they are **not** part of the 12-step workflow.

---

## 2. Frontend architecture

**Stack:** Next.js 16.4.6 (App Router), React 19.2.4, TypeScript 5, Tailwind CSS 4, `lucide-react`
icons. There are no other runtime dependencies (see `frontend/package.json`).

### 2.1 Route map

| Route | Purpose | Data source |
| --- | --- | --- |
| `/` | Sign in, or go to the signed-in account's portal | **Live backend** |
| `/roadmap` | Implemented vs. planned features | Static |
| `/login`, `/register`, `/reset-password`, `/account`, `/admin` | Sign-in, registration from an invitation, password reset, the account, administration | **Live backend** |
| `/faculty/workflow` | Faculty home: overview cards, the account's assessments, create one | **Live backend** |
| `/faculty/workflow/[id]` | Upload materials, review/edit items, approve, manage students and graders, upload answer sheets, confirm OCR and evaluate | **Live backend** |
| `/faculty/workflow/[id]/review/[sid]` | Per-question review: page image, extracted text and OCR correction, OCR confirmation banner, criteria, evidence, sources, confidence, accept/modify/reject, publish | **Live backend** |
| `/faculty/course-plans` | The account's course plans; create one for a subject in which it owns an assessment | **Live backend** |
| `/faculty/course-plans/[id]` | CO attainment with its counts, for the plan and per assessment; PO and PSO attainment by the method faculty choose, with every sum; term and programme; course outcomes, the CO of each question, the attainment rule, assessment weights and target levels (never prefilled), POs/PSOs and the matrix; weak outcomes; trend over terms; distribution of results, students, CSV reports | **Live backend** |
| `/faculty/course-plans/[id]/report` | The same figures on one page to print or save as a PDF; the student list only when ticked, and then recorded | **Live backend** |
| `/faculty/analytics` | The account's own course plans together: PO and PSO attainment of a programme, courses side by side, filters by term; add and change programmes | **Live backend** |
| `/student/workflow` | The signed-in student's published results | **Live backend** |
| `/student/assessments/[id]` | One assigned assessment: instructions, shown questions, upload of the student's own answer sheet | **Live backend** |
| `/faculty/evaluate` | Standalone handwritten-evaluation tool | Standalone endpoint |
| `/faculty` | Redirects to `/faculty/workflow` | — |
| `/student` | The signed-in student's dashboard: assigned assessments, notices, published results and progress | **Live backend** |
| `/dashboard` | Redirects to `/` | — |

### 2.2 Library layer (`frontend/app/lib`)

| Module | Responsibility |
| --- | --- |
| `session.ts` | Sign-in and the `/auth` calls. Sends every request with `credentials: "include"` and, on writes, the session's CSRF token, kept in memory only. |
| `workflowApi.ts` | Typed client for the live workflow API, through `session.ts`. |
| `coursePlans.ts` | Typed client for course plans and CO attainment. Shows what the server calculated; calculates nothing again. |
| `analytics.ts` | Typed client for programmes and the comparison of courses. |
| `api.ts` | Client for the standalone `POST /handwritten/evaluate`. |
| `workspace.ts` | Which assessment the standalone tool works on, kept in `sessionStorage` for this browser tab. |
| `reviewReasons.ts`, `studentUploads.ts` | Plain words for review flags and for the state of student uploads. |

Shared UI lives in `frontend/app/components` (`AppShell`, `AppSidebar`, `SessionBar`,
`StudentsCard`, `TeamCard`, `ReadingsTable`, `HandwrittenEvaluation` and others, and the `ui/` kit).

The backend base URL comes from `NEXT_PUBLIC_API_URL` (default `http://localhost:8000`).

---

## 3. FastAPI backend architecture

The backend is a single FastAPI application, `backend.app.main:app`. It is imported as a package
from the **repository root** (`backend.app...`), so commands run from the root.

On import, `main.py` loads `<repository root>/.env` with `override=False` (shell variables win). The
test suite sets `SNAPTIX_SKIP_DOTENV=1` so a developer's real keys are never used by tests.

### 3.1 Layers

```
backend/app/
  main.py            The app: .env loading, middleware, router registration, release of interrupted runs at startup,
                     / , /health and /health/ready
  http_limits.py     Middleware: body size limit, session check before the body is read, security headers
  origins.py         The allowed origins (CORS_ORIGINS)
  cli.py             Command line, e.g. create-admin
  api/               HTTP layer: request parsing, auth dependencies, error -> status mapping
    assessments.py   Assessment workflow (assessments, submissions, responses, members, roster, student results)
    students.py      A student's assigned assessments, notices and own upload (/students/me)
    accounts.py      Individual accounts under /auth: login, invitations, registration, admin
    analytics.py     Course plans, attainment, distribution, reports, faculty overview, a student's progress
    programmes.py    Programmes and their PO and PSO attainment
    access.py        Who is calling (the account's session) and what they may do with one assessment
    login_throttle.py  Limits on wrong passwords and codes
    materials.py     Standalone material ingestion   (/materials)
    handwritten.py   Standalone OCR/segment/evaluate (/handwritten)
    evaluation.py    Standalone text evaluation      (/evaluation)
  services/          Business logic; no FastAPI imports in the workflow services
  db/                SQLAlchemy models and session management
  schemas/           Pydantic request/response models for the standalone endpoints
backend/alembic/     Migrations 0001 (initial schema), 0002 (OCR review confirmation), 0003 (accounts), 0004 (invitations),
                     0005 (account ids on audit rows and reviews), 0006 (no AI marks when an evaluation failed), 0007 (student access and roster),
                     0008 (the maximum marks a review was given out of), 0009 (notices to students, shown questions),
                     0010 (interrupted uploads), 0011 (task of each sheet),
                     0012 (replacement permissions), 0013 (interruptions from before 0010),
                     0014 (course plans), 0015 (programmes, terms, PO/PSO method),
                     0016 (indexes), 0017 (assessment weights, target levels)
backend/scripts/     demo_seed.py: demo materials, only on a demo database and storage folder;
                     preflight.py: startup checks (scripts/start.sh), changes nothing;
                     check_services.py: tries the real PaddleOCR, Gemini and Qdrant with made-up answers;
                     backup.py: backup and restore of the database and the files
backend/benchmarks/  Handwriting benchmark (docs/handwriting-validation.md)
deploy/              Containers for one server: Caddy, frontend, backend, PostgreSQL, Qdrant
scripts/             start.sh / stop.sh (both servers, background), demo.sh, demo_env.sh
backend/tests/       Backend tests (fakes for Gemini, OCR, embeddings; SQLite, some also on PostgreSQL)
frontend/e2e/        Playwright browser tests (same fakes, via backend/tests/e2e_server.py)
```

### 3.2 Workflow services

| Service | Responsibility |
| --- | --- |
| `materials_service` | Create assessments; ingest question paper, model answer, rubric and reference documents; parse rubrics; faculty edits; approval and RAG indexing |
| `ingestion_service` | Text extraction from PDF (pypdf), DOCX (python-docx), TXT, and images via OCR; marks extraction |
| `submission_service` | Answer-sheet upload validation, OCR and segmentation into `student_responses`, OCR text correction, OCR confirmation, evaluation driver |
| `ocr_service` | PaddleOCR wrapper: lazy engine load, preprocessing, reading-order sorting, result cache |
| `answer_mapping` | Joins the answers of a sheet across its pages, with OCR and mapping confidence |
| `segmentation_service` | Deterministic question-marker detection (`Q1`, `Q.1`, `Question 1`, `1(a)`, OCR misreads) |
| `pipeline_service` | Per-question OCR evidence (confidence, bounding box); also the standalone handwritten pipeline |
| `pdf_utils` | Render PDF pages to PNG (pypdfium2); their text layers |
| `docx_utils` | Text, tables and pictures of a DOCX in reading order |
| `answer_sheet`, `page_quality` | Read a sheet page by page, with what went wrong on each ([details](multimodal-ingestion.md)) |
| `visual_evaluator` | Evidence from the pictures of one answer; off unless `VISUAL_EVALUATION_ENABLED` is on |
| `document_sandbox`, `document_worker` | Run the PDF and DOCX parsers in a child process with time and memory limits |
| `evaluation_graph` | The order of the evaluation steps as a LangGraph graph, and the validated state between them |
| `choice_evaluator` | Choice questions: fixed rules compare the chosen option with the model answer; no AI |
| `arithmetic` | Sums in an answer that do not add up as they were read: a hint for the person, never marks |
| `orchestrator` | The steps of the graph: classify each response, persist an evaluation plan and tasks, run the evaluator (two readings, or fixed rules for a choice), hand the evidence they agree on to the engine |
| `rag_service` | Chunking, Gemini embeddings, Qdrant indexing and scoped retrieval |
| `text_evaluator` | Build the Gemini prompt; validate the JSON evidence it returns |
| `consensus_judge` | Fixed rules that compare the two readings; any difference means no AI proposal |
| `evaluation_service` | Shared Gemini client: timeout, bounded retry, safe error mapping, JSON extraction |
| `assessment_engine` | Deterministic marks from evidence statuses and the approved rubric |
| `policy` | Confidence bands and review thresholds (`CONF_*`) |
| `review_service` | Append-only faculty reviews, submission roll-up, publishing |
| `course_plans` | Course plans: outcomes, the CO-PO/PSO matrix, the attainment rule, assessment weights, target levels, question mapping; which assessments a plan covers |
| `attainment` | CO attainment, the faculty overview and a student's progress, calculated from published results when asked for |
| `programme_attainment` | PO and PSO attainment from the CO levels, for one plan and for a programme |
| `weak_outcomes`, `trend` | Outcomes below their target level with what the results show; one subject over the terms |
| `plan_report` | What the printable report of a plan shows, read at one moment |
| `programmes`, `terms` | A faculty member's degree programmes; the academic year and semester of plans and assessments |
| `class_results`, `report_csv` | Distribution of published results, the students of a plan, courses side by side; the CSV reports |
| `read_models` | JSON views over the relational trace for the review UI |
| `student_portal` | The roster, what students see of an assessment, and a student's own upload |
| `content_lock`, `instructions` | Shown or published questions cannot change under a student; versions and corrections of the instructions |
| `replacements`, `upload_pause`, `student_notices` | Permission for a second answer sheet; time given back when uploads were interrupted; what students are told |
| `sessions`, `passwords`, `invitations`, `mailer` | Accounts: login sessions, Argon2id, invitation and reset codes, optional email |
| `visible_text` | Whether a text shows anything to a reader (an empty model answer does not count) |
| `audit` | Append-only audit rows and per-assessment audit queries |
| `storage` | Local file storage under `STORAGE_DIR`, with path-traversal protection |

`orchestrator_service`, `evaluators/`, `rubric_scoring_service`, `retrieval_service` and `knowledge_repository` belong to the
[standalone endpoints](#93-standalone-evaluation-endpoints).

```mermaid
flowchart TB
    subgraph API["api/assessments.py"]
        R1["POST /assessments/{id}/documents"]
        R2["POST /assessments/{id}/approve"]
        R3["POST /assessments/{id}/submissions<br/>POST /submissions/{id}/process"]
        R4["POST /submissions/{id}/confirm-ocr<br/>POST /submissions/{id}/evaluate"]
        R5["POST /responses/{id}/review<br/>POST /submissions/{id}/publish"]
        R6["GET /students/me/results"]
    end
    R7["api/students.py<br/>POST /students/me/assessments/{id}/submissions"]
    R8["api/analytics.py<br/>/course-plans, /faculty/...,<br/>/students/me/progress<br/>api/programmes.py"]

    MAT["materials_service"]
    ING["ingestion_service"]
    SUB["submission_service"]
    OCR["ocr_service"]
    MAP["answer_mapping"]
    SEG["segmentation_service"]
    POR["student_portal"]
    CP["course_plans"]
    ATT["attainment"]
    RM["read_models"]
    ORC["orchestrator"]
    RAG["rag_service"]
    TXE["text_evaluator"]
    EVS["evaluation_service<br/>Gemini client"]
    JUD["consensus_judge"]
    ENG["assessment_engine"]
    POL["policy"]
    REV["review_service"]
    AUD["audit"]
    STO["storage"]

    R1 --> MAT
    MAT --> ING
    MAT --> STO
    R2 --> MAT
    MAT --> RAG
    R3 --> SUB
    SUB --> STO
    SUB --> OCR
    SUB --> MAP
    MAP --> SEG
    MAT --> SEG
    ING --> OCR
    R4 --> SUB
    SUB --> ORC
    ORC --> RAG
    ORC --> TXE
    TXE --> EVS
    RAG --> EVS
    ORC --> JUD
    ORC --> ENG
    ORC --> POL
    ORC --> REV
    R5 --> REV
    R6 --> REV
    R6 --> RM
    RM --> REV
    R7 --> POR
    POR --> SUB
    R7 --> SUB
    R8 --> CP
    R8 --> ATT
    ATT --> CP
    ATT --> REV
    SUB --> REV
    CP --> AUD
    MAT --> AUD
    SUB --> AUD
    ORC --> AUD
    REV --> AUD
```

---

## 4. Database layer and important entities

`backend/app/db/session.py` builds the engine from `DATABASE_URL`. PostgreSQL
(`postgresql+psycopg://...`) is the target. If `DATABASE_URL` is unset, it falls back to
`sqlite:///./snaptix_dev.db` (relative to the working directory) with a warning; this is for
development only. Foreign keys are enforced on SQLite via `PRAGMA foreign_keys=ON` so behaviour
matches PostgreSQL. The schema is managed by Alembic (`backend/alembic/versions/0001` to `0017`).

All tables share a UUID primary key and a `created_at` timestamp. The tables, with every column in [database.md](database.md):

| Group | Tables |
| --- | --- |
| People and subjects | `users`, `students`, `subjects` |
| Accounts | `sessions`, `invites`, `password_resets` (used by `/auth/*`); `assessment_members` (owners and graders, checked by `api/access.py`) |
| Students of an assessment | `assessment_students` (the roster), `replacement_permissions`, `student_notices` |
| Assessment setup | `assessments`, `documents`, `questions`, `subquestions`, `model_answers`, `rubrics`, `rubric_criteria` |
| Submissions | `submissions`, `student_responses` |
| Evaluation trace | `evaluation_plans`, `evaluation_tasks`, `evaluation_results`, `evidence`, `criterion_scores` |
| Review and results | `human_reviews`, `assessment_results` |
| Outcomes (OBE) | `programmes`, `course_plans`, `course_outcomes`, `programme_outcomes`, `outcome_mappings`, `question_outcomes`, `assessment_weights` |
| Audit | `audit_logs` |

```mermaid
erDiagram
    SUBJECTS ||--o{ ASSESSMENTS : has
    ASSESSMENTS ||--o{ DOCUMENTS : has
    ASSESSMENTS ||--o{ QUESTIONS : has
    QUESTIONS ||--o{ SUBQUESTIONS : has
    SUBQUESTIONS ||--o| MODEL_ANSWERS : has
    SUBQUESTIONS ||--o| RUBRICS : has
    RUBRICS ||--o{ RUBRIC_CRITERIA : has
    STUDENTS ||--o{ SUBMISSIONS : makes
    ASSESSMENTS ||--o{ SUBMISSIONS : receives
    SUBMISSIONS ||--o{ STUDENT_RESPONSES : contains
    SUBQUESTIONS ||--o{ STUDENT_RESPONSES : answers
    STUDENT_RESPONSES ||--o{ EVALUATION_PLANS : planned_by
    EVALUATION_PLANS ||--o{ EVALUATION_TASKS : runs
    EVALUATION_TASKS ||--o{ EVALUATION_RESULTS : produces
    EVALUATION_RESULTS ||--o{ EVIDENCE : contains
    RUBRIC_CRITERIA ||--o{ EVIDENCE : judged_by
    STUDENT_RESPONSES ||--o{ CRITERION_SCORES : scored_as
    RUBRIC_CRITERIA ||--o{ CRITERION_SCORES : scores
    EVIDENCE |o--o{ CRITERION_SCORES : justifies
    STUDENT_RESPONSES ||--o{ HUMAN_REVIEWS : reviewed_in
    SUBMISSIONS ||--o| ASSESSMENT_RESULTS : totals
    USERS |o--o| STUDENTS : signs_in_as
    USERS ||--o{ ASSESSMENT_MEMBERS : works_as
    ASSESSMENTS ||--o{ ASSESSMENT_MEMBERS : has
    ASSESSMENTS ||--o{ ASSESSMENT_STUDENTS : assigned_to
    STUDENTS ||--o{ ASSESSMENT_STUDENTS : on_roster
    USERS ||--o{ COURSE_PLANS : owns
    SUBJECTS ||--o{ COURSE_PLANS : planned_in
    USERS ||--o{ PROGRAMMES : enters
    PROGRAMMES |o--o{ COURSE_PLANS : groups
    COURSE_PLANS ||--o{ COURSE_OUTCOMES : has
    COURSE_PLANS ||--o{ PROGRAMME_OUTCOMES : has
    COURSE_OUTCOMES ||--o{ OUTCOME_MAPPINGS : supports
    PROGRAMME_OUTCOMES ||--o{ OUTCOME_MAPPINGS : supported_by
    COURSE_PLANS ||--o{ QUESTION_OUTCOMES : maps
    COURSE_PLANS ||--o{ ASSESSMENT_WEIGHTS : weighs
    ASSESSMENTS ||--o{ ASSESSMENT_WEIGHTS : counts_with
    SUBQUESTIONS ||--o{ QUESTION_OUTCOMES : assesses
    COURSE_OUTCOMES ||--o{ QUESTION_OUTCOMES : assessed_by
```

The diagram leaves out the account tables (`sessions`, `invites`, `password_resets`), `student_notices`,
`replacement_permissions` and `audit_logs`.

### Results and analytics

There is no separate reports table and no analytics table:

- **Reports** are `assessment_results`: one row per answer sheet with its totals and whether it is published.
- **Analytics** start from the course plan tables below. CO, PO and PSO attainment is **calculated when somebody asks
  for it and never stored**, so it cannot go stale when a result is published, unpublished or replaced. The schema has no column for it.

A **course plan** belongs to one faculty member, one subject and one term (or none). Subjects are shared by code between faculty who must not
see or change each other's work, so two of them teaching `CN` have a plan each.

| Table | Holds |
| --- | --- |
| `programmes` | A degree programme as one faculty member entered it: institution, department, name |
| `course_plans` | The subject, the owner, the term (`academic_year`, `semester`), the programme, `po_method` (empty until faculty choose), and the attainment rule: `target_percent`, `level1_percent`, `level2_percent`, `level3_percent`. All four are empty until faculty enter them; SNAPTIX suggests no values. `co_target_level` and `po_target_level`: the attainment outcomes should reach, empty unless entered |
| `course_outcomes` | The plan's COs: code and description |
| `programme_outcomes` | The plan's POs and PSOs (`kind`): code and description |
| `outcome_mappings` | How strongly a CO supports a PO or PSO: 1, 2 or 3 |
| `question_outcomes` | The one CO a question assesses in a plan |
| `assessment_weights` | How much an assessment counts in the CO levels of a plan; no rows unless faculty enter weights |

`code_key` beside each outcome's `code` is the code without regard to case, width or surrounding spaces, as `roll_key` is for
roll numbers. The model sets it whenever `code` is set.

**When material is uploaded again**, `materials_service` changes the existing subquestion rows and never replaces them, so a
question keeps its mapping when its text, maximum, model answer or rubric changes, and a question the new paper leaves out
stays with its mapping. If a subquestion row is ever deleted, the database deletes its mappings with it; a new question under
the same number starts unmapped.

### Course-outcome attainment

`services/attainment.py` answers `GET /course-plans/{id}/attainment`. A plan **covers** the assessments of its subject and its
term that its owner owns at that moment (no term matches no term), so the end of an ownership takes the assessment out at once. For each CO:

1. **Which marks:** published results of each student's current answer sheet, with the final marks and maxima as they were
   published. A replaced sheet never counts, nor the earlier of two sheets that an old version let faculty publish.
2. **Per student:** final marks divided by maximum, summed over the questions mapped to the CO. The student reaches the target
   if this is at least `target_percent`. A very old result can hold an answer whose marks nobody decided. The student is then
   left out of this CO, neither given 0 nor measured without the question, and counted in `undecided`, which the page shows.
3. **Share:** students who reached it, divided by the students left with at least one such question.
4. **Level:** the highest cut-off (`level1_percent`, `level2_percent`, `level3_percent`) the share reaches, else 0.

A value exactly at the target or a cut-off reaches it, also when floating point puts a sum of tenths or thirds just below; it
is compared before it is rounded. The same is done for the whole plan, where a student's marks from all covered assessments
count together, and for each assessment alone. If faculty entered **assessment weights**, the level of the whole plan is instead the weighted
mean of its levels in the assessments, an exact fraction until it is shown, without a share of students; while a weight is missing
there is none (`weights_incomplete`). Every level comes with its counts. Without a rule, a mapped question or a
published result there is a status saying so and no figure, never level 0. Unmapped questions are listed, not guessed.

The number of queries is the same for any size of class (`review_service.published_results`).

### Programme-outcome attainment, distribution and reports

Formulas, a worked example and the limits are in [obe-attainment.md](obe-attainment.md). All routes are for faculty accounts:

| Route | Answers |
| --- | --- |
| `PATCH /course-plans/{id}/term`, `/programme`, `/method` | Sets the term, the programme (one of the owner's), the PO/PSO method; `null` clears |
| `PATCH`, `DELETE /course-plans/{id}/weights` | Sets the weights of the assessments named (`null` removes one); removes all |
| `PATCH /course-plans/{id}/targets` | Sets the target levels of COs and of POs and PSOs; `null` clears |
| `PATCH /assessments/{id}/term` | Sets the term of an assessment (owner) |
| `GET /course-plans/{id}/programme-attainment` | Each PO and PSO with its value, its COs, levels, strengths and products, and the COs left out |
| `GET /course-plans/{id}/weak-outcomes` | Outcomes below their target level, largest gap first, with their lowest questions or their COs |
| `GET /course-plans/{id}/trend` | The caller's plans of the subject in term order: each CO, PO and PSO, and what differs between the terms |
| `GET /course-plans/{id}/report` | Everything on the printable report. With `students=true` it names them, and this is recorded in the audit log |
| `GET`, `POST /programmes`; `PATCH`, `DELETE /programmes/{id}` | The caller's programmes. One with course plans cannot be deleted (409) |
| `GET /programmes/{id}/attainment` | For each PO and PSO code the mean over the caller's plans; `academic_year` and `semester` filter |
| `GET /course-plans/{id}/distribution`, `GET /assessments/{id}/distribution` | Published results in ten bands, mean, median, lowest, highest, and the mean of each question. The second is for graders too |
| `GET /course-plans/{id}/students` | Each student with a published result, and the COs they reached; sorted and paged; the plan's owner only |
| `GET /course-plans/{id}/export/{report}` | CSV: `co-attainment`, `po-attainment` or `student-performance`. Recorded in the audit log |
| `GET /faculty/course-comparison` | The caller's plans side by side; filtered and paged |

The comparison, the programme and the trend read each plan in turn, so their number of queries grows with the plans shown, not with the
size of the classes. The comparison calculates only the plans of its page.

### Integrity rules enforced by the schema

| Rule | Mechanism |
| --- | --- |
| A criterion can be scored at most once per response (no double-awarding) | `UNIQUE (response_id, criterion_id)` on `criterion_scores` |
| One response per subquestion per submission | `UNIQUE (submission_id, subquestion_id)` |
| Duplicate uploads are idempotent | `UNIQUE (assessment_id, kind, sha256)` on `documents`; `UNIQUE (assessment_id, student_id, file_sha256)` on `submissions` |
| A graded rubric cannot be deleted from under its scores | `ON DELETE RESTRICT` from `evidence` and `criterion_scores` to `rubric_criteria`; the service returns HTTP 409 instead of failing |
| One course plan per faculty member, subject and term | `UNIQUE (subject_id, owner_user_id, term_key)` on `course_plans`. `term_key` is the year and semester without regard to case and spaces, and empty for no term: NULLs would all be different |
| A plan is only in a programme of its own owner, and a programme with plans cannot be deleted | Foreign key `(programme_id, owner_user_id)` to `programmes (id, owner_user_id)`, `ON DELETE RESTRICT` |
| The attainment rule is entered whole or not at all, and in order | `CHECK` on `course_plans`: all four empty, or 0 < target <= 100 and 0 < level 1 < level 2 < level 3 <= 100 |
| A target level is empty, or above 0 and at most 3; a weight is above 0 and at most 100, once for each assessment in a plan | `CHECK` on `course_plans` and on `assessment_weights`; `UNIQUE (plan_id, assessment_id)` |
| An outcome code is used once in a plan, whatever its case | `UNIQUE (plan_id, code_key)` on `course_outcomes` and on `programme_outcomes` (POs and PSOs together) |
| Programme outcomes are PO or PSO; a mapping has strength 1, 2 or 3 and exists once | `CHECK` on `kind` and on `strength`; `UNIQUE (course_outcome_id, programme_outcome_id)` |
| A question has at most one CO in a plan, and it is one of that plan's | `UNIQUE (subquestion_id, plan_id)`; foreign key `(course_outcome_id, plan_id)` to `course_outcomes (id, plan_id)` |
| No mapping outlives its question, outcome or plan, and no weight its assessment or plan | `ON DELETE CASCADE` on all of them |
| An account or subject with a course plan cannot be deleted | `ON DELETE RESTRICT` from `course_plans` |
| AI results are never overwritten by review | `human_reviews` is append-only; the latest review defines the final marks |
| Changes of material, answers, marks, results and rights are attributable | `audit_logs` row written in the same transaction (the short-lived claims `PROCESSING` and `EVALUATING` are not logged) |

The schema does not enforce that both sides of an `outcome_mappings` row belong to the same plan, nor that a mapped
question or a weighted assessment is one of the plan's subject and term which its owner owns: `services/course_plans.py` checks all three. It takes
the plan's row before every change, so simultaneous edits of one plan run one after the other.

`audit_logs` has no `assessment_id` column. `GET /assessments/{id}/audit` scopes rows by resolving the
assessment's current entities; see the technical-debt notes in
[assessment-workflow.md](assessment-workflow.md#known-limitations-and-technical-debt).

---

## 5. Assessment lifecycle

### 5.1 Assessment status

| Status | Set by | Meaning |
| --- | --- | --- |
| `DRAFT` | Creation; any upload or edit that changes something (not the same file again, nor an unchanged save) | Materials need (re-)approval |
| `MATERIALS_APPROVED` | `approve_assessment` | Answer sheets may be uploaded |

`OPEN` and `CLOSED` are declared in the model comment but not used by any code path.

### 5.2 Submission status

```mermaid
stateDiagram-v2
    [*] --> UPLOADED: answer sheet uploaded
    UPLOADED --> PROCESSING: process
    PROCESSING --> NEEDS_REVIEW: OCR and mapping done
    PROCESSING --> FAILED: OCR unavailable, unreadable or missing file, approval withdrawn, unexpected error or restart recovery
    FAILED --> PROCESSING: retry
    NEEDS_REVIEW --> PROCESSING: process with force (refused once any answer is reviewed), or to read missing answers
    NEEDS_REVIEW --> EVALUATING: faculty confirms OCR, then evaluate
    EVALUATING --> NEEDS_REVIEW: run ends (every answer done, failed or blocked) or restart recovery
    EVALUATING --> FINAL: run ends and every answer is already reviewed
    FINAL --> EVALUATING: evaluate again, if the OCR is still confirmed
    NEEDS_REVIEW --> FINAL: every answer reviewed
    FINAL --> NEEDS_REVIEW: a question's maximum changed, its reviews no longer count
    FINAL --> PROCESSING: to read missing answers
    FINAL --> [*]: publish sets published flag
```

`EVALUATING` is a claim held for the whole run. `POST /submissions/{id}/evaluate` takes it before scheduling
the background task with a compare-and-set `UPDATE ... WHERE status NOT IN (...) AND ocr_review_confirmed`. A text
correction does the matching compare-and-set (`UPDATE ... SET ocr_review_confirmed = false WHERE status <>
'EVALUATING'`) on the same row. Either the run or the correction commits first, and the other is refused, with a
422 "confirm the OCR" or a 409 "being evaluated". A second evaluation request gets 409, so a duplicate run is never
scheduled. The run releases the claim in a `finally` block, and the server releases claims left by a crashed process
at startup. As a second safeguard, each answer's text is re-read with `SELECT ... FOR UPDATE` just before its scores
are stored. If it changed, that answer's result is rolled back. The run's release is itself a compare-and-set
(`WHERE status = 'EVALUATING'`), so it never overwrites a status it no longer holds.

`PROCESSING` is a claim of the same kind. `POST /submissions/{id}/process` takes it with `UPDATE ... SET
status = 'PROCESSING', ocr_review_confirmed = false WHERE status = <the status it just read>` and commits it before
anything is scheduled. An evaluation claimed in between makes the update match nothing. A request that finds the
submission `EVALUATING` or `PROCESSING` gets 409, forced or not, and no background task is scheduled. Unforced
requests for an extracted submission are a no-op (`202`, `skipped`), unless an approved question has no answer row yet: then
only the missing answers are added. Reviews are checked after the update, while
the row is held. Recording a review takes the same row first (`UPDATE ... WHERE status <> 'PROCESSING'`). So either
the review commits first and the reprocess is refused with 409, or the claim commits first and the review is refused
with 409. Text corrections and OCR confirmation are compare-and-sets that exclude `PROCESSING` too, so neither can
land on answers about to be replaced. Processing runs in one transaction and ends the claim with `NEEDS_REVIEW` or
`FAILED`. An unexpected exception is rolled back and the claim is set to `FAILED`. At startup, a submission left
`PROCESSING` by a crashed process is set to `FAILED` ("interrupted"); because processing commits only at the end,
the previous answers are intact. Both recoveries assume a single Uvicorn worker:
claims carry no owner, so with several workers recovery would release another worker's live claim (see
[assessment-workflow.md](assessment-workflow.md#known-limitations-and-technical-debt)). A reading whose OCR
fails ends as `FAILED` before anything is written, so it changes no stored answer either.

Processing reads the whole sheet first, holding no lock beyond the committed claim. It then stores the answers in one
step that takes the submission row and after it the assessment row (`review_service.hold_assessment`), always in that
order. Editing and approving materials write the assessment row too, so the approvals cannot change while answers are
stored or a result is published. What a further reading may replace is described in
[assessment-workflow.md](assessment-workflow.md#ocr-extraction-and-confidence-handling).

`EXTRACTED` and `EVALUATED` are declared in the model comment but never assigned. Publishing does
not change the submission status; it sets `assessment_results.published = true`.

### 5.3 End-to-end workflow

```mermaid
flowchart TD
    A["Step 1: Create assessment"] --> B["Step 2: Upload question paper,<br/>model answers, rubric"]
    B --> C["Step 3: Upload reference material<br/>and approve all materials"]
    C -->|"RAG indexing into Qdrant"| D["Step 4: Upload answer sheet"]
    D --> E["Step 5: OCR extraction and<br/>question mapping"]
    E --> F{"Step 6: Faculty OCR review"}
    F -->|"correct text"| F
    F -->|"confirm"| G["Step 7: Orchestrator plan +<br/>RAG retrieval"]
    G --> H["Step 8: Gemini TEXT evaluator<br/>reads twice, returns criterion evidence"]
    H --> Q{"Consensus judge:<br/>do both readings agree?"}
    Q -->|"no: no AI marks,<br/>READINGS_DIFFER flag"| J
    Q -->|"yes"| I["Step 9: Deterministic rubric scoring<br/>+ confidence policy"]
    I --> J{"Step 10: Faculty review<br/>accept / modify / reject"}
    J --> K["Step 11: Publish result"]
    K --> L["Step 12: Student views<br/>published marks"]
    H -.->|"Gemini fails"| X["Task FAILED, no AI marks,<br/>EVALUATOR_FAILED flag"]
    X -.-> J
```

The operational detail for each step is in [assessment-workflow.md](assessment-workflow.md).

---

## 6. OCR and document processing

### 6.1 Faculty documents

`materials_service.add_document` accepts these kinds: `question_paper`, `model_answer`, `rubric`,
`reference`, `notes`, `lecture_notes`, `pyq`.

1. **Validation:** a supported extension, non-empty, under `MAX_UPLOAD_MB` (default 15), not a duplicate (SHA-256 per
   assessment and kind).
2. **Text extraction** (`ingestion_service`): PDF text layer via pypdf, DOCX via python-docx, TXT as-is,
   and PNG/JPEG via OCR. PDF pages without a text layer are rendered with pypdfium2 and passed to OCR, and so are the pictures of a DOCX. The PDF and DOCX
   parsers run in a child process with time and memory limits (`document_sandbox`).
3. **Structuring:**
   - `question_paper` / `pyq` / `model_answer`: `segmentation_service.segment_answers` splits the text by
     question markers into subquestions (`Q1a`, `Q1b`, ...). Marks are extracted from markers such as `[4 marks]`.
   - `rubric`: `parse_rubric_text` reads one criterion per line with its marks, for example
     `- Server replies SYN-ACK (2 marks) (partial credit)`. Lines without marks are ignored, never guessed.
   - `reference` / `notes` / `lecture_notes`: stored whole, chunked for RAG at approval.
4. An upload resets the assessment to `DRAFT` and marks affected items unapproved. Uploading the same file again changes
   nothing. Once students were shown the questions or a result is published, material that would change them is refused
   with 409 (`content_lock`).

### 6.2 Student answer sheets

`submission_service` accepts PDF, DOCX, PNG and JPEG. It checks the extension **and** the file's magic
bytes, the size limit, and that the assessment is `MATERIALS_APPROVED`.

Processing (`process_submission`):

1. Read the stored file. A missing file or invalid path marks the submission `FAILED` with a
   recovery message, before any existing data is deleted.
2. Render each PDF page to an image (a single image is one page). A Word document gives typed text, which skips step 3, and
   pictures. One page that cannot be read is flagged and the others are kept ([details](multimodal-ingestion.md)).
3. **OCR** each page with `ocr_service.extract_text` (PaddleOCR 3.x):
   - The engine is imported lazily; if PaddleOCR is not installed, an `OCRUnavailableError` is raised.
   - The EXIF orientation tag (set by phone cameras) is applied to the decoded pixels, so OCR reads the page
     upright; the stored file is not changed (`ocr_service.decode_image`).
   - Preprocessing applies only to the copy sent to OCR: upscaling (`OCR_UPSCALE`, `OCR_TARGET_LONG_SIDE`),
     autocontrast (`OCR_AUTOCONTRAST`) and optional denoise (`OCR_DENOISE`, off by default).
   - Lines are sorted into reading order; per-line confidence is retained.
   - Results are cached by image hash (`OCR_CACHE_ENABLED`, `OCR_CACHE_MAX_ENTRIES`).
4. **Segmentation** maps text to the approved subquestion IDs, producing a mapping confidence per segment.
5. **Evidence:** `pipeline_service.build_answer_evidence` computes per-answer OCR confidence and the answer's bounding box.
6. One `student_responses` row is written per approved subquestion (a further reading keeps corrected and reviewed answers), with text, OCR confidence (mean across
   pages), mapping confidence (minimum), page and bbox regions, and review reasons:
   - Flags of the whole sheet, such as `PAGE_BLURRED:2` or `DOCX_HIDDEN_TEXT` ([list](multimodal-ingestion.md#flags)).
   - `ANSWER_NOT_FOUND` — no text was mapped to this subquestion.
   - `LOW_OCR_CONFIDENCE` — below `CONF_OCR_FLAG` (default 0.80).
   - `UNCERTAIN_QUESTION_MAPPING` — below `CONF_REVIEW_RECOMMENDED` (default 0.75). When any approved
     subquestion is not found on the sheet, every detected answer's mapping confidence is capped at 0.5,
     because a lost marker leaves that answer's text inside another one (`answer_mapping.AnswerSheetMapper`,
     shared with the handwriting benchmark).
7. The submission moves to `NEEDS_REVIEW`. Evaluation does **not** start until faculty confirm the OCR.

---

## 7. RAG and Qdrant retrieval

Implemented in `backend/app/services/rag_service.py`.

**Indexing (at approval):** `collect_chunks` gathers only approved material for one assessment:

- Each approved subquestion's text (`doc_type=question`, `scope=<subquestion id>`).
- Its approved model answer, chunked (`model_answer`, scoped to the subquestion).
- Its approved rubric criteria (`rubric`, scoped to the subquestion).
- Approved `reference`, `notes`, `lecture_notes` and `pyq` documents (`scope="*"`, assessment-wide).

Chunks are about 900 characters with a 120-character overlap. They are embedded with Gemini
(`EMBEDDING_MODEL`, default `gemini-embedding-001`) and upserted into the Qdrant collection
`QDRANT_COLLECTION` (default `snaptix_approved_material`, cosine distance). Re-indexing stores the
new points in batches and only then deletes the assessment's other points: a failure on the way leaves the earlier ones, and
indexing twice changes nothing. If `EMBEDDING_MODEL` was changed to one with vectors of another length, indexing is refused with
the reason. Before an evaluation uses passages, those of a document that is not approved in the database are left out. Point payloads carry `assessment_id`,
`subject_id`, `document_id`, `doc_type`, `scope`, `approved`, `version`, `source` and `text`.

**Retrieval (per TEXT task):** the query is the subquestion text followed by the student answer, together cut at 2,000
characters. The Qdrant filter requires the same `assessment_id`, `approved = true`, and a scope of
either this subquestion or `*`. Up to four chunks are returned and labelled `S1`–`S4`.

**Statuses**, stored on `evaluation_results.retrieval_status` and on `documents.index_status`:

| Status | Meaning |
| --- | --- |
| `INDEXED` | Approved material embedded and stored (indexing) |
| `EMPTY` | Nothing approved to index (indexing) |
| `USED` | Chunks retrieved and passed to the evaluator (retrieval) |
| `NO_MATCH` | The collection does not exist yet, or nothing in it matched (retrieval) |
| `UNAVAILABLE` | `QDRANT_URL` unset, Qdrant unreachable or its request failed, or embeddings failed |
| `NOT_INDEXED`, `NOT_ATTEMPTED` | The columns' defaults: a document not approved yet; no retrieval recorded |

RAG is never simulated. When retrieval is `UNAVAILABLE`, evaluation still runs against the approved
model answer and rubric with `(no retrieved context)`, and the review page shows the status.

> **Note:** `materials_service.approve_assessment` also registers approved material in
> `knowledge_repository.InMemoryKnowledgeRepository`. That repository is process-local, non-persistent,
> and used only by the standalone `/evaluation`, `/materials` and `/handwritten/evaluate` endpoints. The workflow's retrieval
> uses Qdrant only.

---

## 8. Gemini integration

All Gemini access uses the one client of `backend/app/services/evaluation_service.py` (`google-genai` SDK): text generation
through its `_call_gemini`, embeddings from `rag_service`. The retry below is for generation; a failed embedding call makes
retrieval `UNAVAILABLE` at once.

| Concern | Implementation |
| --- | --- |
| Client | Created from `GEMINI_API_KEY`; a missing key raises `GeminiUnavailableError("... not configured")` |
| Model | `GEMINI_MODEL` (default `gemini-3.6-flash`); embeddings use `EMBEDDING_MODEL` |
| Timeout | `GEMINI_TIMEOUT_MS` (default 60,000 ms) per request |
| Retry | Up to `GEMINI_MAX_RETRIES` (default 2, clamped to 0–5) extra attempts with 1 s, 2 s, ... backoff, only for 429, 500, 502, 503, 504, timeouts and network errors. Permanent errors (bad key, malformed request, invalid model) are never retried. |
| Errors | Provider failures become `GeminiUnavailableError` with a safe message; raw provider errors and stack traces are not returned to clients |
| Output | `_extract_json` pulls the JSON object out of the response text. If the answer tries to instruct the AI, the whole response must be the JSON |

**Use in the workflow** (`text_evaluator.build_prompt`): the prompt contains the question, the
approved model answer, the rubric criteria (code, description, expected concepts), the retrieved
context labelled `[S1]`…, and the student answer. Each is wrapped in its own tags and declared untrusted data, never
instructions. The rules themselves are sent separately, as the system instruction.
When the OCR confidence is below 1.0, the prompt says recognition errors are not conceptual
mistakes, but missing content must not be invented.

Gemini must return `{"criteria": [{"code", "status", "evidence", "rationale", "confidence", "source_refs"}]}`, where
`status` is one of `SATISFIED`, `PARTIAL`, `MISSING`, `INCORRECT` or `UNCERTAIN`. The output is validated
with Pydantic. Unknown criterion codes are dropped, `source_refs` not present in the retrieved context
are removed, and evidence is truncated to 600 characters, the rationale (the model's own words) to 400. `evidence` must quote
the student's answer: if the words are not in it, the answer is flagged `QUOTE_NOT_IN_ANSWER`; if they come from the model answer or
the rubric instead, the reading is refused. The shape of the reply is also given to Gemini as a schema (`text_evaluator.reply_schema`). An answer that leaves out any rubric criterion
is rejected as malformed, rather than scoring the missing criteria as 0.

---

## 9. Evaluation and scoring services

### 9.1 Orchestrator (`orchestrator.py`)

For each response, `evaluate_response` runs the workflow of `evaluation_graph.py` ([ai-workflow.md](ai-workflow.md)), which:

1. Returns early (`ALREADY_EVALUATED`) if the current plan is `DONE`, unless `force=true` or the question or model answer
   changed since. While the question waits for approval it does nothing, and an earlier proposal stays.
2. Checks hard preconditions: approved rubric with criteria, approved model answer, and a detected
   answer. Any failure creates a `FAILED` plan without marks, and flags the response
   (`RUBRIC_MISSING`, `MODEL_ANSWER_NOT_APPROVED`, `MODEL_ANSWER_EMPTY`, `ANSWER_NOT_FOUND`), which forces review.
3. **Plans** the evaluation. `classify_response` uses **deterministic regular expressions, not an LLM**,
   to label the response `TEXT`, `MATH`, `CODE`, `VISUAL`, `MCQ` or `MIXED`. It persists an
   `evaluation_plans` row and one `evaluation_tasks` row per needed evaluator. Earlier plans are marked
   `superseded`.
4. Runs the `PENDING` task. A choice question whose options, model answer and rubric are clear is compared by fixed rules
   (`choice_evaluator`, task `MCQ`): no AI, no second reading. Otherwise the **TEXT** evaluator is always there. With
   `WORKING_EVALUATION_ENABLED` it also reads MATH and CODE, with rules of their own, and flags them `JUDGED_FROM_WORKING`. The **VISUAL** one takes its place for drawings if it is
   switched on and the pictures of the answer are certain ([multimodal-ingestion.md](multimodal-ingestion.md)). Other tasks are recorded as `NOT_IMPLEMENTED` and add the `EVALUATOR_NOT_IMPLEMENTED` flag; no marks are
   simulated. For `MIXED` responses the TEXT task always runs for the conceptual part.
   The TEXT evaluator is called **twice**, separately, with one and the same input; the second call does not see
   the first result. If either call fails, the task fails and nothing of it is stored.
5. Persists each reading as an `evaluation_results` row (raw output, retrieval status, retrieved chunk references) with one
   `evidence` row per criterion, both under the one TEXT task.
6. Asks the **consensus judge** (`consensus_judge.differing_criteria`, plain rules, no model) which criteria do not have the
   same status in both readings, and records them on the task. If there are any, no criterion score is stored, so there is no AI
   proposal anywhere (`ai_marks` and the AI total are `null`), and the answer is flagged `READINGS_DIFFER`.
7. Calls `_finalize`: deterministic scoring, confidence assessment and the submission roll-up.

In the words of the design, the question agent is step 3, the retrieval agent is `rag_service`, the semantic agent is the
Gemini text evaluator and the consensus judge is step 6. They are steps of one LangGraph workflow
([ai-workflow.md](ai-workflow.md)), not autonomous agents. Only the semantic agent judges the answer; the retrieval agent uses a model too, but only for the embeddings that find
passages. **Two readings by one model are not two independent examiners**: they show
where the model does not agree with itself, not whether it is right. `SECOND_READING_ENABLED=false` returns to one reading
without a judge. The rules and their limits are in
[assessment-workflow.md](assessment-workflow.md#two-readings-and-the-consensus-judge).

### 9.2 Deterministic scoring and confidence

`assessment_engine.score_response` is pure Python:

| Evidence status | Marks |
| --- | --- |
| `SATISFIED` | Full criterion marks |
| `PARTIAL` | Half marks **only** if the criterion has `partial_credit`; otherwise 0 with `PARTIAL_NOT_ALLOWED_BY_RUBRIC` |
| `MISSING`, `INCORRECT` | 0 |
| `UNCERTAIN` or unrecognised | 0 with `UNCERTAIN_EVIDENCE` |
| No evidence for a criterion | 0 with `MISSING_EVIDENCE` |

Conflicting evidence for one criterion takes the most conservative award (`CONFLICTING_EVIDENCE`).
Evidence for unknown criteria is ignored. The total is capped at the subquestion maximum when the
rubric total exceeds it (`RUBRIC_TOTAL_EXCEEDS_QUESTION_MAX`); a smaller rubric total is flagged
`RUBRIC_TOTAL_BELOW_QUESTION_MAX`.

`policy.assess_confidence` computes `overall = min(ocr, mapping, evaluator)`, then assigns a band:

| Band | Condition (defaults are provisional) |
| --- | --- |
| `HIGH_CANDIDATE` | overall ≥ `CONF_HIGH` (0.90) |
| `REVIEW_RECOMMENDED` | overall ≥ `CONF_REVIEW_RECOMMENDED` (0.75) |
| `REVIEW_MANDATORY` | below that |

Any flag also makes review mandatory (`student_responses.needs_review`), whatever the band. Even `HIGH_CANDIDATE` results are proposals; publication always requires a faculty review of every answer.

### 9.3 Standalone evaluation endpoints

These pre-date the workflow and store no answers or marks in the database. They need a faculty account and, except
`GET /materials/types`, an assessment it belongs to; `/handwritten/evaluate`, `/materials/ingest` and `/materials/approve` need its
owner.

| Endpoint | Behaviour |
| --- | --- |
| `POST /handwritten/ocr`, `/segment`, `/evaluate` | Image → PaddleOCR → segmentation → `evaluation_service.evaluate_answer`, one Gemini call per question. Gemini returns scores directly, clamped server-side to the rubric maximum; `orchestrator_service` adds the breakdown by criterion and a trace. Supports the gated visual fallback (`VISUAL_FALLBACK_ENABLED`, only while `VISUAL_EVALUATION_ENABLED` is on) and bounded concurrency (`MAX_EVALUATION_CONCURRENCY`). Used by `/faculty/evaluate`. |
| `POST /evaluation/evaluate`, `GET /evaluation/trace/{id}` | `orchestrator_service` routes to `ConceptEvaluator`, `AccuracyMathEvaluator`, `CodeEvaluator` and `DiagramVisualEvaluator`, then `rubric_scoring_service`. These evaluators use **keyword and heuristic matching**; the endpoint does not pass them a Gemini caller. Traces are held in process memory. |
| `GET /materials/types`, `POST /materials/ingest`, `/approve`, `GET /materials/status/{id}` | Stateless document → question extraction, with approval into the in-memory knowledge repository (and an audit row). |

---

## 10. Authentication and authorization

Individual accounts only (`api/accounts.py`, `api/access.py`, `services/sessions.py`, `services/passwords.py`,
`services/invitations.py`). The shared role keys of earlier versions were removed; a request carrying only an
`Authorization` header gets HTTP 401.

| Role | May |
| --- | --- |
| Admin | Manage accounts, invitations and the owners and graders of every assessment. Not a member of any assessment, so no answer sheet or mark |
| Faculty | Work on the assessments it is a member of: as owner (everything, including graders and publishing rights) or grader (read sheets, confirm OCR, evaluate, review; publish only if allowed). Keep a course plan for a subject in which it owns an assessment |
| Student | For the student record linked to the account at registration: see the assessments assigned to it and what their owners show, upload its own answer sheet while uploads are open, read its notices, published results and progress |

- Accounts exist only by invitation (or `cli create-admin`); passwords are hashed with Argon2id.
- Sessions are database rows: 2 hours idle, 12 hours at most; the cookie is HttpOnly, `SameSite=Lax`, and `Secure`
  with the `__Host-` prefix unless `SESSION_COOKIE_SECURE=false` (local development). Deactivating an account ends its sessions at once.
- Writes need the session's CSRF token and an allowed `Origin`, checked before the request body is read
  (`http_limits.AuthBeforeBodyMiddleware`). Under `/auth/` the routes check this themselves, and the body limit is 8 KiB.
- Login and code attempts are limited per address and per account (`api/login_throttle.py`, in memory per process).
- A course plan is its owner's alone: everyone else gets 404, graders and other owners of the same assessments included.
- Per-assessment checks: a non-member gets 404, a member without the permission 403. Ids sent by the client grant
  nothing.
- Audit rows and reviews record the account id and the name at the time.
- Students only ever see results where `published = true`, and only final (faculty-reviewed) marks.

The frontend sends requests with `credentials: "include"` and the session's CSRF token (`frontend/app/lib/session.ts`).
CORS allows credentials only for the exact origins in `CORS_ORIGINS` (`origins.py`). See
[security.md](security.md#individual-accounts).

Request size limits, response headers, limits on hostile files, remaining risks and deployment recommendations are in
[security.md](security.md).

---

## 11. Storage architecture

| Data | Location |
| --- | --- |
| Relational data and audit trail | PostgreSQL (`DATABASE_URL`), or SQLite fallback in development |
| Uploaded documents and answer sheets | Local filesystem under `STORAGE_DIR` (default `./storage`) |
| Vectors for approved material | Qdrant collection `QDRANT_COLLECTION` |
| OCR results cache | In-process memory, keyed by image hash |
| Standalone knowledge repository and evaluation traces | In-process memory (lost on restart) |
| Sessions | `sessions` table (token hashes only); the browser keeps the HttpOnly cookie |
| Assessment chosen for the standalone tool | `sessionStorage` of the browser tab; nothing else is kept in the browser |

`storage.py` writes files to `<namespace>/<sha256[:16]>_<sanitised filename>`, for example
`submissions/<assessment_id>/...` and `assessments/<assessment_id>/...`. Only the relative path is
stored in the database. Every read resolves the path and rejects anything outside the storage root
(path-traversal protection). A file lost from disk can be restored by re-uploading identical bytes
(same SHA-256); the restore is written atomically.

For development, `docker-compose.yml` provides PostgreSQL 16 and Qdrant with named volumes (`pgdata`, `qdrantdata`), and the
backend and frontend run directly on the host. For a server, `deploy/compose.yml` runs everything in containers: Caddy
(HTTPS), the frontend, the backend, PostgreSQL 17 and Qdrant. It has not been tested on a real server yet; see
[deployment.md](deployment.md).

---

## 12. API request flow

A typical faculty request, for example confirming OCR and starting evaluation:

```mermaid
sequenceDiagram
    autonumber
    participant UI as Faculty UI
    participant API as FastAPI router
    participant Auth as access.staff
    participant Sub as submission_service
    participant Orc as orchestrator
    participant RAG as rag_service and Qdrant
    participant LLM as text_evaluator and Gemini
    participant Eng as assessment_engine
    participant DB as PostgreSQL

    UI->>API: POST /submissions/{id}/confirm-ocr
    API->>Auth: session cookie, CSRF token, membership (GRADE)
    Auth-->>API: Caller(account)
    API->>Sub: confirm_ocr_review
    Sub->>DB: ocr_review_confirmed = true, audit row
    API-->>UI: 200 confirmed
    UI->>API: POST /submissions/{id}/evaluate
    API->>Auth: session cookie, CSRF token, membership (GRADE)
    API->>Sub: claim_evaluation
    Sub->>DB: status EVALUATING, only if the OCR is confirmed
    API-->>UI: 202 ACCEPTED
    Note over API,Sub: the rest runs as a FastAPI background task
    API->>Sub: run_claimed_evaluation
    loop each student response, committed separately
        Sub->>Orc: evaluate_response
        Orc->>DB: evaluation plan and tasks
        Orc->>RAG: retrieve scoped approved chunks
        RAG-->>Orc: USED, NO_MATCH or UNAVAILABLE
        loop two separate readings
            Orc->>LLM: question, model answer, criteria, context, answer
            LLM-->>Orc: criterion statuses and evidence
        end
        Note over Orc: consensus judge compares the readings (rules)
        alt every criterion has the same status
            Orc->>Eng: score_response
            Eng-->>Orc: marks and flags
        else any difference
            Note over Orc: no AI marks, a person decides
        end
        Orc->>DB: both readings, evidence, any criterion scores, audit
    end
    Sub->>DB: recompute result, status NEEDS_REVIEW
    UI->>API: GET /submissions/{id} (polling)
    API-->>UI: responses, marks, evidence, confidence
```

Request handling conventions in `api/assessments.py`:

- One SQLAlchemy session per request (`get_db`). Services leave the commit to the router, except the evaluation run in
  `submission_service`, which has its own sessions. Checking a session commits its last use, and a route that starts
  background work commits the claim first.
- Long-running steps (`/process`, `/evaluate`) return `202` and run as FastAPI `BackgroundTasks` with
  their own sessions. Both accept `?sync=true` for tests and scripts. `/evaluate` checks that the submission is
  extracted and its OCR confirmed **before** scheduling, so a refusal is returned as HTTP 422, or 409 if a run is under way
  or a question waits for approval. `/process` checks for existing faculty reviews **before** scheduling a re-extraction and refuses with HTTP 409.
- Evaluation commits **per response**, so one failure never discards the others.

---

## 13. Error handling

| Failure | Behaviour |
| --- | --- |
| Service validation (`MaterialError`, `SubmissionError`, `ReviewError`) | HTTP 422 with the message |
| Evaluation requested before extraction or OCR confirmation | HTTP 422, checked **before** the background task is scheduled |
| Course plan: rule out of order, empty code or description (`PlanError`); code or plan that already exists (`PlanConflict`) | HTTP 422; HTTP 409 |
| Changing questions that students were shown, or a published result; evaluating while a question waits for approval; publishing with missing answers or outdated marks | HTTP 409 with the reason; nothing changes |
| Replacing a rubric already used for grading (`RubricInUseError`) | HTTP 409; grades and reviews are preserved |
| Unknown or malformed IDs | HTTP 404 |
| No session, an ended session, or a deactivated account | HTTP 401; a session of the wrong role, or a write without its CSRF token, HTTP 403 |
| Too many wrong passwords or codes; too many password checks at once | HTTP 429; HTTP 503. Both with `Retry-After` |
| Request body above twice `MAX_UPLOAD_MB` | HTTP 413, before the body is parsed or the session is checked |
| PDF or DOCX that exceeds the parser's time or memory limit | Upload: HTTP 422 (400 for `/materials/ingest`). Answer sheet: submission `FAILED`. Both say the document is too complex |
| OCR engine not installed, invalid image | Submission `FAILED` with a message; **Retry** reprocesses |
| Stored answer sheet missing or path invalid | Submission `FAILED` with recovery guidance; re-uploading the identical file restores it |
| Unexpected exception in background processing | Logged; the claim is released by setting the submission to `FAILED` ("retry") |
| Process requested while the submission is `EVALUATING` or already `PROCESSING` | HTTP 409, checked atomically **before** anything is scheduled; nothing changes |
| Reference document unreadable at approval | HTTP 422; nothing is approved and nothing is indexed |
| Gemini unavailable, timed out, rate-limited, or invalid or incomplete output | Evaluation task `FAILED`; **no marks** (AI marks `null`, no criterion scores), flagged `EVALUATOR_FAILED`; Accept refused; a person evaluates again or decides with Modify/Reject; the rest of the run skips a failed provider (see [assessment-workflow.md](assessment-workflow.md#gemini-failure-and-why-faculty-must-intervene)) |
| The two AI readings of an answer differ | Not an error: the task is `DONE`, **no marks**, flagged `READINGS_DIFFER`; Accept refused; a person decides with Modify/Reject |
| Qdrant or embeddings unavailable | Retrieval `UNAVAILABLE`; evaluation continues without context and says so |
| Standalone endpoints: Gemini unavailable | HTTP 503 with a safe message; other errors HTTP 500 with a generic message |

---

## 14. Current limitations

These are the architectural limits of the current implementation. The full technical-debt list is
in [assessment-workflow.md](assessment-workflow.md#known-limitations-and-technical-debt).

- **Drawings, mathematical working and code are judged only if switched on**; otherwise they are labelled `NOT_IMPLEMENTED` and
  faculty mark them. Code is never run, and nothing is solved: the arithmetic check covers plain sums only. A choice question is marked by
  fixed rules only if it has one key and one criterion.
- **Two readings, one model.** The consensus judge compares two readings by the same Gemini model; a mistake made in both
  passes it. Nothing about its effect has been measured.
- **The answer image is sent to Gemini only for drawings**, and only with `VISUAL_EVALUATION_ENABLED`. Text is evaluated from
  what OCR read and a person confirmed.
- **No single sign-on or multi-factor sign-in.** Accounts are invite-only. Codes are handed over by hand unless a mail
  server is configured (`services/mailer.py`).
- **Handwriting accuracy is unvalidated** on genuine handwriting; the demo sheet is synthetic printed text.
- **Confidence thresholds are provisional** and uncalibrated.
- **Background tasks are in-process** (FastAPI `BackgroundTasks`): no durable queue, so a server restart
  ends the runs under way: their sheets are released at the next start and must be processed or evaluated again by a person.
- **Local file storage only**; there is no object-storage adapter.
- **Rubrics are not versioned**; a rubric used for grading cannot be replaced (409).
- **Direct attainment of one faculty member's courses only**: no surveys, and no programme across several faculty members
  ([§15.1](#151-attainment-across-faculty-members-not-decided)).
- **No automated tests against live Gemini.** A real Qdrant server and the real PaddleOCR engine (printed text only) are tried by
  a workflow of their own, `real-services.yml`; all other tests use stand-ins for the three. They run on
  SQLite, and in CI many also on PostgreSQL; the CI `migrations` job runs the migrations against real PostgreSQL.

---

## 15. Future architectural extensions

> Everything in this section is **planned** or waits for a decision. None of it is implemented.

### 15.1 Attainment across faculty members (not decided)

PO and PSO attainment covers the course plans of one faculty member, because nobody sees another's plan. A figure for a whole
programme needs a role that may read all its plans, such as a programme coordinator, and a decision on who gives it. Whether
indirect measures such as surveys count, and with what weight, is the college's policy and not decided either.

### 15.2 More evaluators (planned)

Running a student's code against test cases needs a sandbox, and checking algebra needs an algebra system. Both would give
evidence in the form that `text_evaluator` returns, beside the readings. Choice questions with several right options need a rule for
partial marks, which is the college's to decide.

### 15.3 Other planned improvements

- Institutional SSO and multi-factor sign-in.
- `assessment_id` on `audit_logs`, rubric versioning, and a durable job queue.
- Validation of OCR and confidence thresholds against faculty-labelled genuine handwriting.
