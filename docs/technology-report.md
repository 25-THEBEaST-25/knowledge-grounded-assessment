# Architecture and technology report

What SNAPTIX is made of, why each part was chosen, and what that choice costs. For the examiner and for whoever continues the project. Details and
more diagrams are in [architecture.md](architecture.md).

- [The parts](#the-parts)
- [Why these technologies](#why-these-technologies)
- [Decisions that shape the system](#decisions-that-shape-the-system)
- [Versions](#versions)
- [Size](#size)

## The parts

[![SNAPTIX system architecture](../architecture/system-architecture.png)](../architecture/system-architecture.svg)

| Layer | What it does | Where |
| --- | --- | --- |
| Pages | Portals for faculty, students and administrators. They hold no rule that matters for safety: the API checks everything again | `frontend/app/` |
| API | Checks the session, the role and the membership, then calls a service. 101 operations, listed in [api.md](api.md) | `backend/app/api/` |
| Services | The rules: reading files, evaluating, reviewing, publishing, attainment, reports | `backend/app/services/` |
| Evaluation graph | 15 steps for one answer, run by LangGraph ([ai-workflow.md](ai-workflow.md)) | `evaluation_graph.py`, `orchestrator.py` |
| Database | 33 tables with accounts, questions, answers, proposals, decisions and the audit log ([database.md](database.md)) | `backend/app/db/`, `backend/alembic/` |
| Search index | Vectors of the approved passages. It can be built again from the database | Qdrant |
| File storage | The uploaded files, readable for the server's account only | `STORAGE_DIR` |
| Outside service | Google Gemini gets text without the student's name and number, and returns evidence | `evaluation_service.py`, `rag_service.py` |

## Why these technologies

| Technology | Why it fits | What it costs, and what else was possible |
| --- | --- | --- |
| **FastAPI**, Pydantic | Checks every input against a type; the AI and OCR libraries are Python too | Background work runs in the same process. A job queue such as Celery would survive a restart |
| **PostgreSQL**, SQLAlchemy, Alembic | Marks need transactions and row locks; the schema has a history that can be repeated | A server to look after. SQLite is there for development and the demonstration, with one writer at a time |
| **LangGraph** | The evaluation has branches, and its order protects the marks. As a graph the order can be drawn, tested and recorded | One more dependency. The same steps as plain functions would give the same marks |
| **PaddleOCR** | Runs on the own computer, so pictures of answer sheets need not leave it; gives a confidence for every line | About 2 GB of memory, slow without a graphics card, not measured on handwriting |
| **Gemini** | One provider for text, pictures and embeddings, with replies in JSON | An outside service with limits, outages and costs. A model on the own computer would keep the text there |
| **Qdrant** | Filters by assessment and question inside the search; also runs in memory for a demonstration | One more service. For an assessment of a few pages, `pgvector` in PostgreSQL would do |
| **Next.js**, React, TypeScript, Tailwind | Pages and types in one project; mature tools for browser tests | Frequent security updates of the framework |
| **Playwright** | Tests what a person sees and clicks, in a real browser | The slowest tests to run on a computer |
| **Argon2id**, server-side sessions | A session can be ended at once, which a signed token (JWT) does not allow by itself | A database read for each request |

No comparison by measurement was made between these and the alternatives. The reasons are design arguments.

## Decisions that shape the system

1. **The AI gives evidence, rules give marks, a person decides.** The reply format has no field for a mark. If the AI writes one, it is ignored.
2. **Two readings, compared by rules.** A difference on one criterion means no proposal. The cost: twice the requests, and a mistake made twice passes.
3. **Fixed rules wherever they are enough.** Choosing the type of an answer, comparing options, checking sums and calculating attainment need no AI.
4. **Missing is never 0.** A failed evaluation, an unread page and a CO without results all say what is missing.
5. **Every decision belongs to the text it was made for.** If the question, model answer or answer changes later, the decision must be repeated before publishing.
6. **The database is written after the AI has answered**, in one transaction for each answer. A slow model holds no lock; a crash leaves no half answer.
7. **One server process.** Claims on running work have no owner, so a second process would take them for leftovers. This is the first thing to change for growth.

## Versions

From `backend/requirements.lock` and `frontend/package.json` on 30 December 2026.

| Part | Version | Part | Version |
| --- | --- | --- | --- |
| Python | 3.11 to 3.13 (CI: 3.13) | [Next.js](https://nextjs.org) | 16.4.6 |
| [FastAPI](https://fastapi.tiangolo.com) | 0.141.1 | [React](https://react.dev) | 19.2.4 |
| Pydantic | 2.13.4 | TypeScript | 5 |
| [SQLAlchemy](https://www.sqlalchemy.org) | 2.0.54 | Tailwind CSS | 4 |
| Alembic | 1.20.0 | Node.js | 20.9 or later (CI: 22) |
| [LangGraph](https://langchain-ai.github.io/langgraph/) | 1.3.6 | [Playwright](https://playwright.dev) | 1.66 |
| [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR), PaddlePaddle | 3.7.0, 3.3.1 | PostgreSQL | 16 (tested); 17 in `deploy/compose.yml` (not in CI) |
| google-genai | 2.20.0 | [Qdrant](https://qdrant.tech) server, client | 1.20.4, 1.19.1 |
| pypdf, pypdfium2, python-docx, Pillow | 7.2.0, 5.16.1, 1.2.0, 13.0.0 | ClamAV (optional) | 1.4.7 |

Models: `gemini-3.6-flash` for evaluation (the default), `gemini-embedding-001` for the index. Which of them were really tried is in
[gemini-verification.md](gemini-verification.md).

## Size

Counted on 30 December 2026, blank lines and comments included: backend 17,300 lines, backend tests 25,300 lines in 127 files, frontend 8,600 lines, browser tests
4,000 lines in 29 files. Lines measure size, not quality.
