# Baseline of the completion round of 31 December 2026

What was there before this round began: commit `364a66c` on `feat/completion`. It was read from the code, the last CI run and new scans, not from
earlier reports. What was done since: [AUTONOMOUS_EXECUTION_LOG.md](AUTONOMOUS_EXECUTION_LOG.md).

## What SNAPTIX is made of

| Part | Technology | Where |
| --- | --- | --- |
| API | FastAPI, SQLAlchemy, Alembic, Python 3.13; 34 tables, 101 operations | `backend/app` |
| Pages | Next.js 16.4.6, React 19, TypeScript | `frontend/app` |
| Evaluation | LangGraph 1.3.6, 15 steps, saved state; marks by rules | [ai-workflow.md](ai-workflow.md) |
| AI | Gemini, for readings and embeddings | [gemini-verification.md](gemini-verification.md) |
| Search in approved material | Qdrant 1.20.4 | `services/rag_service.py` |
| Reading sheets | PaddleOCR 3.7.0; PDF, Word, PNG, JPEG | [multimodal-ingestion.md](multimodal-ingestion.md) |
| Database | SQLite for one computer, PostgreSQL for a server | [database.md](database.md) |

More: [architecture.md](architecture.md), [technology-report.md](technology-report.md).

## State at the start

All modules of the scope were built and all nine CI jobs were green: 2,722 backend tests on SQLite, 1,217 on PostgreSQL 16, 136 in a browser, and 15 with
the real Qdrant, PaddleOCR (printed text) and ClamAV. So this round looked for what those tests could **not** show.

| Gap found | Risk | Priority |
| --- | --- | --- |
| The Content-Security-Policy did not restrict scripts | A script that gets into a page acts as the person who is signed in | 1 |
| `deploy/compose.yml` starts PostgreSQL 17, tests ran on 16 only | Migrations or row locks behave differently on the server | 1 |
| No linter for Python, no secret scan in CI, actions named by a movable tag | A defect, a key or a changed action gets in unnoticed | 2 |
| No automatic accessibility check | Barriers appear unnoticed | 2 |
| Many people at once never measured | Unknown behaviour when a class opens its results | 2 |
| Reading printed text tested, its error rate never measured | "It reads print" had no figure | 2 |
| CI jobs without time limits, no recordings of failed browser tests | Slow and blind when something fails | 3 |
| No way to start the demonstration again without deleting files by hand | Mistakes under time pressure | 3 |
| No threat model, incident plan or recovery guide of their own | A person in trouble has to search | 3 |

## What work on the code cannot close

- Accuracy on handwriting and fairness of proposals: no labelled sheets exist.
- The default model `gemini-3.6-flash`: needs a key with billing.
- An independent review, the protection of `main`, and the merge.
- A public server.

The decisions are listed in the [final report](FINAL_PROJECT_COMPLETION_REPORT.md#what-only-people-can-do).
