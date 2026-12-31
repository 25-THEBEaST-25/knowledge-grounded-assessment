# Testing

What the automated tests cover, how to run them, and what they do not show.

| Layer | Where | What is real | What is faked |
| --- | --- | --- | --- |
| Rules and API | `backend/tests` | FastAPI app, services, SQLite | Gemini, OCR, embeddings |
| Attainment figures | `test_attainment_by_hand` | the application's formulas | nothing: compared with a second calculation in exact fractions |
| A whole class by hand | `test_attainment_reference_class` | the API and the CSV files | nothing: compared with [figures worked out on paper](obe-attainment.md#8-a-whole-class-by-hand) |
| Every dashboard figure | `test_dashboard_against_database` | the API and the CSV files, for classes made at random | nothing: compared with a second calculation, straight from the tables in SQL and exact fractions |
| A killed process | `test_evaluation_graph` | LangGraph, and `SIGKILL` during an evaluation | Gemini, OCR, embeddings |
| PostgreSQL | the same tests, `-k postgres` | PostgreSQL 16 and 17, row locks | the same |
| Concurrency | `test_evaluation_concurrency_postgres`, `test_upload_concurrency` | several real connections at once | the same |
| Documents that describe the code | `test_workflow_diagram`, `test_api_reference`, `test_schema_reference`, `test_demonstration` | the documents and the code | – |
| Migrations | `test_migrations`, CI job `migrations` | upgrade, downgrade, upgrade, `alembic check` | – |
| Browser | `frontend/e2e` | production frontend build, the real API, Chromium | Gemini, OCR, embeddings |
| Barriers for people with disabilities | `frontend/e2e/accessibility.spec.ts`, axe on every page | the pages; axe finds only what a program can find, and replaces no screen reader | the same |
| Scripts and connections a page may not have | every browser test: it fails if the Content-Security-Policy stops something | the pages | the same |
| Insecure calls, secrets in the history | CI job `static`: ruff, gitleaks | the code and all commits | – |
| Services, backups, documents, release | `scripts/check.sh`, by hand or on a schedule ([guide](HERMES_AUTOMATION.md)) | what is there | – |
| Real PaddleOCR | workflow `real-services.yml`; here with `SNAPTIX_RUN_PADDLE_TESTS=1`, `-k real` | the OCR engine, on printed text | Gemini, embeddings |
| Real Qdrant server | workflow `real-services.yml`; here with `SNAPTIX_TEST_QDRANT_URL` | Qdrant 1.20.4, several approvals at once | embeddings (word counts) |
| Real ClamAV | workflow `real-services.yml`; here with `SNAPTIX_TEST_CLAMAV_ADDRESS` | ClamAV 1.4.7 with its signatures, the upload routes | everywhere else a stand-in that speaks clamd's protocol on a socket |
| Everything real, Gemini too | `backend/scripts/check_services.py`, by hand: needs your key | all three services, with made-up answers | – |
| Attacks on the real Gemini | `backend/scripts/check_attacks.py`, by hand: needs your key | Gemini, with made-up answers | – |
| Speed | `backend/scripts/benchmark.py`, by hand ([results](performance.md)); the number of queries: `test_query_counts` | the API, SQLite, a web server on the same computer | Gemini, OCR; no search index |
| Demonstration | `test_demonstration` | the class of [DEMO.md](DEMO.md) up to PO attainment | Gemini, OCR, embeddings |
| Demonstration, in the browser | `scripts/demo.sh rehearse`, by hand ([guide](DEMO.md#a-rehearsal-by-one-command)) | the pages, PaddleOCR, LangGraph, SQLite; Gemini unless `--without-ai` | nothing |
| Error rate on print | `backend/benchmarks/handwriting/printed.py`, by hand ([result](handwriting-validation.md#printed-text-measured)) | PaddleOCR, on made-up printed sheets | – |
| Handwriting accuracy | `backend/benchmarks/handwriting`, by hand ([guide](handwriting-validation.md)) | PaddleOCR on sheets you provide | – |

## Running them

From the repository root, in the backend's virtual environment:

```bash
python -m pytest -q                                      # everything on SQLite; the PostgreSQL cases are skipped

# PostgreSQL: the tests create and drop tables in this database. Give them an empty one of their own.
export SNAPTIX_TEST_POSTGRES_URL=postgresql+psycopg://user:password@localhost:5432/snaptix_test
python -m pytest -q -k postgres

cd frontend && npx tsc --noEmit && npm run lint
SNAPTIX_PYTHON=../backend/.venv/bin/python npm run test:e2e   # builds the frontend first
```

Two PostgreSQL runs at the same time need two databases. To keep your own SNAPTIX running during the browser tests, set
`E2E_API_URL` and `E2E_WEB_URL` to other ports.

## Rules

- Tests that need PostgreSQL are skipped without it, so CI also checks **how many** ran (`.github/workflows/ci.yml`). A new
  file with PostgreSQL cases goes into the list there, and the number is raised.
- A new route fails `test_route_policies` until its access is declared, and `test_api_reference` until
  `python -m backend.tests.api_reference` has written it into [api.md](api.md).
- A new route that takes a file fails `test_malware_scan` until it is listed there, and is then tried with an infected file.
- A rule that protects marks gets a test that fails when the rule is taken out. Check that once by taking it out.
- No test in CI needs a key or a paid service. `real-services.yml` runs apart from it, because it loads images and models.

## What passing tests do not show

Tried by hand with the real Gemini on 29 December 2026 (`gemini-3.5-flash-lite`, made-up printed answers, a stand-in for the LangGraph
package): the class of the demonstration got the marks of the guide on all 9 answers it judged, four drawings were told apart, and no
attack sample got credit it did not earn. That run found four defects that no scripted reply had shown (`test_live_gemini_findings.py`).
On 30 December the same class
went through the pages with everything real, LangGraph and the search index included: 7 of 7 proposals as the guide, 2 answers without a proposal because the model
was overloaded ([record](gemini-verification.md)).
The rules for mathematical working and code (`WORKING_EVALUATION_ENABLED`) were written later and have **never been tried with the real Gemini**.
The default model is **unverified**: it has judged two answers, as the guide does, and was overloaded for others ([what to run](gemini-verification.md)). Nine easy answers are no measure of fairness.

The actual results of the last full run are in the [test and security report](test-report.md).

How well Gemini judges, how well real handwriting or drawings are read, how a deployed system behaves with many users ([performance.md](performance.md) measures one computer), or how the pages work with a screen reader. None of that has been measured.
