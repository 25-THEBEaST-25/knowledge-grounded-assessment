# Final project completion report

31 December 2026. A fresh audit after the [completion round](AUTONOMOUS_EXECUTION_LOG.md), made by Claude Code for the team. It is the project's own check, **not an independent review**.

| Suitable for | |
| --- | --- |
| Demonstration | **Yes**, with made-up data |
| Academic submission | **Yes, after the team has checked** the literature survey and completed the formal pages of the college |
| A pilot with real students | **No.** [What is missing](#what-only-people-can-do) |
| Production | **No.** It has never run on a public server |

- [Everything, classified](#everything-classified)
- [Tests](#tests)
- [What was changed in this round](#what-was-changed-in-this-round)
- [Services that could not be checked completely](#services-that-could-not-be-checked-completely)
- [Security that remains open](#security-that-remains-open)
- [What only people can do](#what-only-people-can-do)

## Everything, classified

**A** implemented and verified. **B** implemented, not completely verified. **C** partially implemented. **D** not implemented. **E** blocked by something outside or by a decision.

| # | Part | Class | Proof, or what is missing |
| --- | --- | --- | --- |
| 1 | Accounts, roles, sessions, invitations, reset codes | A | `test_accounts`, `test_invitations`, `access.spec.ts` |
| 2 | Rights on every route | A | `test_route_policies` calls each one |
| 3 | Assessments, question paper, rubric, model answers | A | `journey.spec.ts`, backend tests |
| 4 | Material: approval, versions | A | FR4 to FR7 in [requirements.md](requirements.md) |
| 5 | Answer sheets as PDF, Word, PNG, JPEG | A | `test_multimodal_answers`, `word-sheet.spec.ts` |
| 6 | Reading printed text, and the right question for it | A | Real PaddleOCR in CI, and [measured](handwriting-validation.md#printed-text-measured) |
| 7 | Reading handwriting | B | It runs. Its accuracy is unknown: no labelled sheets |
| 8 | A way to measure handwriting (CER, WER, assignment) | A | The [benchmark](handwriting-validation.md), used on print |
| 9 | Evaluation as a LangGraph with saved state | A | `test_evaluation_graph`, also with a killed process |
| 10 | Two readings, compared by rules; marks by rules, never by the AI | A | `test_second_reading`, `test_max_marks_integrity` |
| 11 | Evaluation of text by Gemini | B | One full run with `gemini-3.5-flash-lite` on 30 December: 7 of 7 proposals as the guide. Few and easy answers |
| 12 | The default model `gemini-3.6-flash` | E | Needs a key with billing ([steps](gemini-verification.md#steps)) |
| 13 | Search in approved material | B | A real Qdrant server with stand-in embeddings, and real embeddings with Qdrant in memory. Never both together |
| 14 | Choice questions | A | By rules, without the AI |
| 15 | Drawings, calculations, code | B | Built, off. Hardly tried with a real model; a person marks them |
| 16 | Review, change, reason, history | A | `review.spec.ts`, `evidence.spec.ts` |
| 17 | Publishing and unpublishing | A | FR20 to FR24 |
| 18 | The student's pages | A | `portal.spec.ts` |
| 19 | CO, PO and PSO attainment, weights, targets, trend | A | [OBE_VALIDATION.md](OBE_VALIDATION.md) |
| 20 | Dashboards and CSV reports | A | Every figure compared with a second calculation |
| 21 | Whether the method is the college's | E | The person responsible for OBE has to compare |
| 22 | Indirect attainment, figures across faculty members | D | Need a decision first |
| 23 | Papers with a choice ("answer any two") | D | Decided: not supported. Do not use them |
| 24 | Database and migrations, SQLite and PostgreSQL | A | CI on SQLite, PostgreSQL 16 and 17 |
| 25 | Backup and restore | A | A [drill](DATABASE_RECOVERY.md#how-often-this-was-tried) on SQLite, tests on PostgreSQL |
| 26 | Protection of the application | A | [SECURITY_AUDIT.md](SECURITY_AUDIT.md) |
| 27 | Second factor, sign-in with the college account | D | Needs an identity provider |
| 28 | Encrypted files, an end date for data | D | The server's disk, and a rule of the college |
| 29 | Use without barriers | B | axe on every page, and tests with the keyboard only. No screen reader, no users |
| 30 | Speed on one computer | A | [performance.md](performance.md) |
| 31 | Speed on a server | E | There is no server |
| 32 | CI | A | [Tests](#tests) |
| 33 | Files for a server (`deploy/`) | B | Tried on one computer in December, not on a server |
| 34 | A public deployment | E | Not done. Needs a server and a permission |
| 35 | The demonstration, also without the AI | A | Rehearsed by a program ([below](#tests)). A person still has to rehearse the talk |
| 36 | Regular checks (`scripts/check.sh`) | A | `test_project_check` |
| 37 | Hermes running them | E | [Instructions](HERMES_AUTOMATION.md) only. Its owner has to switch it on |
| 38 | Documents and reports | A | Links, diagrams and generated parts are checked |
| 39 | The content of the literature survey | E | The team has to read the sources |
| 40 | Fairness: agreement with faculty | E | Needs answers marked by two people |
| 41 | Independent review, protection of `main`, merge | E | Only people can do this |

**23 A, 6 B, 0 C, 4 D, 8 E.** So 23 of 41 parts (56 %) are built and verified, and 29 of 41 (71 %) are built. Leaving out the 8 parts that only people or money can
finish, it is 29 of 33 (88 %). This counts parts of very different size, and is not a measure of quality.

## Tests

Commit `b13c77444528cdbefe74a17b02a528faaf8fafbd`, the tip of `feat/completion`, 31 December 2026, tested again in full by GitHub. After the completion round at `24e68a3`, pull requests #86, #87 and #89 added tests, a fresh-checkout guard and a migration tool, and #88 changed only documents; the figures below are from `b13c774`. At `24e68a3` the backend on SQLite was 2,744 passed and 1,259 skipped.

| Suite | Passed | Failed | Skipped | Services | Where |
| --- | --- | --- | --- | --- | --- |
| Backend on SQLite | 2,751 | 0 | 1,268 | AI, OCR and embeddings scripted | GitHub Actions, and the development computer |
| Backend, PostgreSQL 16 cases | 1,217 (47 + 1,170) | 0 | 3 | real PostgreSQL, the rest scripted | GitHub Actions |
| Backend, PostgreSQL 17 cases | 1,217 (47 + 1,170) | 0 | 3 | real PostgreSQL, the rest scripted | GitHub Actions |
| Migrations on PostgreSQL 17: up, down, up, `alembic check` | all | 0 | 0 | real PostgreSQL | GitHub Actions |
| Browser (Chromium, production build) | 141 | 0 | 0 | AI, OCR and embeddings scripted | GitHub Actions, and the development computer |
| Real Qdrant 1.20.4 | 6 | 0 | 0 | real Qdrant, embeddings are word counts | GitHub Actions |
| Real PaddleOCR 3.7.0, printed text | 8 | 0 | 2 | real OCR | GitHub Actions |
| Real ClamAV 1.4.7 | 1 | 0 | 0 | real scanner | GitHub Actions |
| TypeScript, ESLint, `next build`, ruff, gitleaks | no error | – | – | – | GitHub Actions |
| Known vulnerabilities (`pip-audit`, `npm audit`) | none but one, accepted | – | – | public databases | GitHub Actions |

All twelve jobs passed at the first attempt. Why some are skipped, the runs and the environment: [test-report.md](test-report.md#results).

Also on 31 December: the whole demonstration in a browser without the AI (passed), a restore drill (passed), and the class worked out on paper calculated by a separate program (equal).
**With the real Gemini nothing was run in this round.**

## What was changed in this round

- **Security:** pages run only scripts of their own. GitHub actions are named by commit. CI looks for secrets and insecure calls.
- **Sheets:** a page on its side is named, and no longer lost without a word. The error rate on print is measured.
- **Barriers:** axe checks every page; four defects were corrected.
- **Database:** tests also on PostgreSQL 17, which `deploy/` starts. A restore drill with a comparison of what users see.
- **Running it:** `scripts/check.sh` looks at everything and changes nothing. `scripts/demo.sh reset` begins the demonstration again and keeps the old one.
- **Speed:** measured with up to 100 people at once.
- **CI:** time limits, recordings of failed browser tests, no two runs of one branch at once.
- **Documents:** the ones this report links to, and corrections where others were out of date.

Details and commits: [AUTONOMOUS_EXECUTION_LOG.md](AUTONOMOUS_EXECUTION_LOG.md).

## Services that could not be checked completely

| Service | State |
| --- | --- |
| Gemini | **Not called in this round.** The last full run was on 30 December with `gemini-3.5-flash-lite` |
| `gemini-3.6-flash`, the default | Two answers judged, two overloaded, on 30 December. Not verified |
| Qdrant server with Gemini's embeddings | Each was tried without the other |
| A mail server | Never tried. Invitations work without one |
| A public server, HTTPS for the public | Never tried |

## Security that remains open

No critical or high finding. Before real students use it: encrypted disk and backups; a second factor or the college's sign-in; a contract and consent for the AI service; a protected `main`; limits in the
proxy; a decision on who invites students. The list with severities: [SECURITY_AUDIT.md](SECURITY_AUDIT.md#findings).

## What only people can do

In this order:

| | What | Who | For |
| --- | --- | --- | --- |
| 1 | Protect `main` on GitHub ([how](release-checklist.md#2-protect-main-repository-owner-once)) | Repository owner | Merge |
| 2 | Review the [exact commit](review-guide.md), by somebody who did not write it | Team | Merge |
| 3 | Merge #85 into the release branch, then #84 into `main`, with merge commits ([order](release-checklist.md#5-merge)) | Repository owner | Merge |
| 4 | Read the sources of the [literature survey](literature-survey.md) and compare what is said about them | Team | Submission |
| 5 | The college's formal pages (certificate, declaration, names) and its rule about help by an AI | Team, project guide | Submission |
| 6 | Rehearse the talk with two browsers and a clock ([guide](DEMO.md)) | Presenters | Demonstration |
| 7 | A Gemini key with billing, then the [six steps](gemini-verification.md#steps) | Repository owner | Pilot |
| 8 | Handwritten sheets with consent, marked by two faculty members | Team, project guide | Pilot |
| 9 | Compare the attainment method with the college's | Person responsible for OBE | Pilot |
| 10 | May faculty invite students (`STUDENT_INVITES_BY_FACULTY`)? Does AI marking of drawings, calculations and code stay off? | Project guide | Pilot |
| 11 | A server, its [checklist](deployment.md#production-readiness-checklist), the names in the [incident plan](INCIDENT_RESPONSE.md), a contract for the AI service | College | Pilot |
| 12 | Switch on the regular checks, with or without [Hermes](HERMES_AUTOMATION.md) | Whoever runs it | Pilot |
